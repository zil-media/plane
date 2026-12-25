/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { getTextBetween, getTextSerializersFromSchema, Mark, mergeAttributes } from "@tiptap/core";
import type { Editor } from "@tiptap/core";
import { Fragment, Slice } from "@tiptap/pm/model";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { closingSection } from "../helpers/script-document";

const MARK = "textComment";

type TRange = { from: number; to: number };

/** How each comment's passage looks: the class names by comment id ("" leaves the text plain). */
type TCommentStyles = Record<string, string>;

type TPluginState = {
  styles: TCommentStyles;
  /** the stretches being written again: what is typed at their end is still the passage */
  rewriting: ({ id: string } & TRange)[];
};

const pluginKey = new PluginKey<TPluginState>("textComments");

/** Where a commented passage is, for when its mark isn't in the text. */
export type TPassage = {
  quote: string;
  /** the block of the text it starts in, and which one of the times it reads there */
  block?: string;
  nth?: number;
  /** the section it is in: the id of its title */
  section?: string;
};

/** The stretches of text each comment sits on, in reading order. */
function rangesOf(doc: ProseMirrorNode) {
  const ranges = new Map<string, TRange[]>();
  doc.descendants((node, pos) => {
    if (!node.isInline) return;
    for (const mark of node.marks) {
      if (mark.type.name !== MARK) continue;
      const list = ranges.get(mark.attrs.commentId) ?? [];
      const last = list.at(-1);
      // bold or a link in the middle splits the text node, not the passage
      if (last && last.to === pos) last.to = pos + node.nodeSize;
      else list.push({ from: pos, to: pos + node.nodeSize });
      ranges.set(mark.attrs.commentId, list);
    }
  });
  return ranges;
}

const textIn = (doc: ProseMirrorNode, range: TRange) =>
  getTextBetween(doc, range, {
    blockSeparator: "\n",
    textSerializers: getTextSerializersFromSchema(doc.type.schema),
  });

/** How many characters two texts share at the start and, of the rest, at the end (never half an emoji). */
export function commonEnds(before: string, after: string): [number, number] {
  const most = Math.min(before.length, after.length);
  let start = 0;
  while (start < most && before[start] === after[start]) start++;
  if (/[\uD800-\uDBFF]/.test(before[start - 1] ?? "")) start--;
  let end = 0;
  while (end < most - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  if (/[\uDC00-\uDFFF]/.test(before[before.length - end] ?? "")) end--;
  return [start, end];
}

const plain = (text: string) => text.replace(/\s+/g, " ").trim();

/** What a client selected, without the label the portal writes before the text ("En pantalla: …"). */
export const passageText = (quote: string) =>
  plain(quote).replace(/^(en pantalla|texto en pantalla|imagen|lo que se ve|on screen|image|visual)\s*:\s*/i, "");

/** Whether what is pasted is a part, or several: a title with what goes under it. */
const isPart = ({ content }: Slice) => {
  const first = content.firstChild;
  return content.childCount > 1 && first?.type.name === "heading" && first.attrs.level <= 2;
};

/** Where a part fits near a position: before the title it is at the start of, or after the part it is in. */
function betweenParts(doc: ProseMirrorNode, pos: number) {
  const $pos = doc.resolve(pos);
  const isTitle = (node: ProseMirrorNode) => node.type.name === "heading" && node.attrs.level <= 2;
  let at = $pos.index(0);
  if (isTitle(doc.child(at)) && pos === $pos.start(1)) return $pos.before(1);
  while (at + 1 < doc.childCount && !isTitle(doc.child(at + 1))) at += 1;
  let end = 0;
  for (let index = 0; index <= at; index += 1) end += doc.child(index).nodeSize;
  return end;
}

/** The words of a passage, without what the client's page adds: labels, the address of a link. */
const bare = (text: string, labels: boolean) =>
  (
    text
      .replace(/\((?:https?:\/\/|mailto:|tel:)[^\s)]*\)/gi, "")
      .split("\n")
      .map((line) => (labels ? line : passageText(`${line.replace(LABEL_ALONE, "")}`)))
      .join(" ")
      .match(/[\p{L}\p{N}]+|\p{Extended_Pictographic}/gu) ?? []
  ).join(" ");
const LABEL_ALONE = /^\s*(en pantalla|texto en pantalla|imagen|lo que se ve|visual|voz)\s*:?\s*$/i;
/** A quote is kept up to a length: past this, the start says whether it is the same passage. */
const COMPARED = 4000;

/** Whether a passage reads as when it was marked (`quote`), however each page lays it out. */
export const samePassage = (now: string, quote: string) => {
  const [one, other] = [now.slice(0, COMPARED), quote.slice(0, COMPARED)];
  if (plain(one) === plain(other)) return true;
  // the punctuation is part of what they asked about: it only gives way where there are labels or links
  if (!/\n|\((?:https?:|mailto:|tel:)/i.test(`${now}${quote}`) && passageText(quote) === plain(quote)) return false;
  return bare(one, true) === bare(other, true) || bare(one, false) === bare(other, false);
};

/** Some blocks' text as one line, with the position of each of its characters. */
function lineOf(blocks: { node: ProseMirrorNode; pos: number }[]) {
  const serializers = getTextSerializersFromSchema(blocks[0]?.node.type.schema);
  let text = "";
  const at: (TRange | null)[] = [];
  const push = (piece: string, from: number, size: number, leaf: boolean) => {
    for (let index = 0; index < piece.length; index += 1) {
      const space = /\s/.test(piece[index]);
      // a run of spaces reads as one, as in what the browser says is selected
      if (space && (text === "" || text.endsWith(" "))) continue;
      text += space ? " " : piece[index];
      at.push(leaf ? { from, to: from + size } : { from: from + index, to: from + index + 1 });
    }
  };
  for (const { node, pos } of blocks) {
    node.descendants((child, offset, parent, index) => {
      const from = pos + 1 + offset;
      if (child.isText) push(child.text ?? "", from, child.nodeSize, false);
      else if (child.isLeaf)
        push(
          serializers[child.type.name]?.({
            node: child,
            pos: from,
            parent: parent ?? node,
            index,
            range: { from, to: from + child.nodeSize },
          }) ?? "",
          from,
          child.nodeSize,
          true
        );
    });
    if (text && !text.endsWith(" ")) {
      text += " ";
      at.push(null);
    }
  }
  return { text, at };
}

const LETTER = /[\p{L}\p{N}]/u;
const WORD = /[\p{L}\p{N}]+/gu;

/** Where `words` read in a line, whole words first: "va" is not the end of "cueva". */
function placesOf(text: string, words: string) {
  const whole: number[] = [];
  const any: number[] = [];
  for (let at = text.indexOf(words); at >= 0; at = text.indexOf(words, at + 1)) {
    any.push(at);
    const joined = (inside: string, outside: string | undefined) =>
      LETTER.test(inside) && !!outside && LETTER.test(outside);
    if (!joined(words[0], text[at - 1]) && !joined(words[words.length - 1], text[at + words.length])) whole.push(at);
  }
  return { whole, any };
}

/** The passage's stretches in the text as it is now (none when it doesn't read there any more). */
function find(doc: ProseMirrorNode, { quote, block, nth = 0, section }: TPassage): TRange[] {
  type TBlock = { node: ProseMirrorNode; pos: number; id: string | null; section: string | null; title: boolean };
  const blocks: TBlock[] = [];
  let over: string | null = null;
  doc.forEach((top, start) => {
    const title = top.type.name === "heading";
    if (title && top.attrs.level <= 2) {
      // a comment on the post's copy names that section, not the id of its title
      over = section && closingSection(top.textContent) === section ? section : (top.attrs.id ?? null);
    }
    if (top.isTextblock) blocks.push({ node: top, pos: start, id: top.attrs.id ?? null, section: over, title });
    else
      top.descendants((node, offset) => {
        if (!node.isTextblock) return true;
        blocks.push({ node, pos: start + 1 + offset, id: node.attrs.id ?? null, section: over, title: false });
        return false;
      });
  });
  const words = [...new Set([plain(quote), passageText(quote)])].filter(Boolean);
  const rangesAt = (at: (TRange | null)[], from: number, size: number) => {
    const ranges: TRange[] = [];
    for (const spot of at.slice(from, from + size)) {
      const last = ranges.at(-1);
      if (!spot) continue;
      if (last && spot.from <= last.to) last.to = Math.max(last.to, spot.to);
      else ranges.push({ ...spot });
    }
    return ranges;
  };
  const start = blocks.findIndex((item) => !!block && item.id === block);
  if (start >= 0) {
    // from its own block on: a passage can go over to the next ones, but it starts in this one
    const { text, at } = lineOf(blocks.slice(start));
    const end = lineOf([blocks[start]]).text.length;
    for (const wanted of words) {
      const places = placesOf(text, wanted).any.filter((place) => place < end);
      const place = places[nth] ?? places[0];
      if (place !== undefined) return rangesAt(at, place, wanted.length);
    }
    return [];
  }
  const own = blocks.filter((item) => !!section && item.section === section);
  // the text before the titles: a title can say the same words
  for (const place of own.length > 0 ? [own.filter((item) => !item.title), own] : [blocks]) {
    if (place.length === 0) continue;
    const { text, at } = lineOf(place);
    for (const wanted of words) {
      const { whole, any } = placesOf(text, wanted);
      // with nothing to say where it was, only words that read once are surely the ones
      const found =
        own.length > 0
          ? ((nth > 0 ? any[nth] : undefined) ?? whole[0] ?? any[0])
          : whole.length === 1
            ? whole[0]
            : undefined;
      if (found !== undefined) return rangesAt(at, found, wanted.length);
    }
  }
  // the client reads titles as labels ("Música: …") and links with their address: the same words, one after another
  if (own.length === 0) return [];
  const { text, at } = lineOf(own);
  const said = Array.from(text.matchAll(WORD), (match) => ({ word: match[0], from: match.index }));
  const inOrder = (piece: string, from: number) => {
    const wanted = piece.replace(/\((?:https?:\/\/|mailto:|tel:)[^\s)]*\)/gi, "").match(WORD) ?? [];
    for (let place = from; wanted.length > 0 && place + wanted.length <= said.length; place += 1)
      if (wanted.every((word, index) => said[place + index].word === word)) {
        const last = said[place + wanted.length - 1];
        return { next: place + wanted.length, from: said[place].from, to: last.from + last.word.length };
      }
    return null;
  };
  const whole = inOrder(quote, 0) ?? inOrder(passageText(quote), 0);
  if (whole) return rangesAt(at, whole.from, whole.to - whole.from);
  // a whole part: each line under the name it has here, which is not always the label they saw
  const ranges: TRange[] = [];
  let next = 0;
  for (const line of quote.split("\n").filter((item) => item.trim())) {
    const place = inOrder(line, next) ?? inOrder(passageText(line), next);
    if (!place) return [];
    ranges.push(...rangesAt(at, place.from, place.to - place.from));
    ({ next } = place);
  }
  return ranges;
}

/** Where the cursor is: in its block, and from the start if that block is no more. */
export type TTextCaret = { block: string | null; offset: number; pos: number };

export type TTextComments = {
  /** The editor extension: hand it to the editor through its `extensions`. */
  extension: Mark;
  /** Ties the selected text to a comment; false when nothing is selected. */
  add: (id: string) => boolean;
  /** Ties a comment to where its passage reads (the mark was not in the text). Not an edit: nobody hears of it. */
  tie: (id: string, passage: TPassage) => boolean;
  /** Lets go of a comment's text. */
  remove: (id: string) => void;
  /** Writes `text` in place of a comment's passage, which goes on being its passage; false when there is none
   * or it goes over more than one block. */
  replace: (id: string, text: string) => boolean;
  /** The text a comment sits on, as it reads now (null once it was deleted). */
  textOf: (id: string) => string | null;
  /** The first element of a comment's passage on screen. */
  elementOf: (id: string) => HTMLElement | null;
  /** Puts the cursor at the start of a comment's passage. */
  focus: (id: string) => void;
  /** Puts the cursor at the start of the text, past its first title. */
  focusText: () => void;
  /** Where the cursor is (null while the person is somewhere else), to put it back once the text opens again. */
  caret: () => TTextCaret | null;
  placeCaret: (caret: TTextCaret) => void;
  /** The class names of each comment's passage. */
  setStyles: (styles: TCommentStyles) => void;
  /** The selected passage and where it starts on screen (null when nothing is selected). */
  selection: () => (TPassage & { top: number }) | null;
  /** Adds blocks where the cursor is: before the next title of any kind, before the next section, or last. */
  insertBlocks: (html: string, where: "block" | "section" | "end") => void;
};

/**
 * Comments tied to passages of the text, as in a doc: the passage carries a mark with the comment's
 * id, so it follows the text while it is edited. What the comments say lives outside the document.
 */
export function createTextComments({
  onPick,
  onUpdate,
}: {
  /** a click on a comment's passage (null: on any other text) */
  onPick: (id: string | null) => void;
  /** the text, the selection or the format about to be typed changed */
  onUpdate: () => void;
}): TTextComments {
  let editor: Editor | null = null;
  let composing = () => false;
  /** what was cut last, to know its blocks when they are pasted */
  let cutBlocks: { type: string; text: string; id: string }[] = [];

  const extension = Mark.create({
    name: MARK,
    // typing right after a passage is not part of it (writing it again is: see appendTransaction)
    inclusive: false,
    // two comments can share text
    excludes: "",
    addAttributes() {
      return {
        commentId: {
          default: null,
          parseHTML: (element) => element.getAttribute("data-comment-id"),
          renderHTML: (attributes) => ({ "data-comment-id": attributes.commentId }),
        },
      };
    },
    parseHTML() {
      // before the color and style marks, which take any span
      return [{ tag: "span[data-comment-id]", priority: 60 }];
    },
    renderHTML({ HTMLAttributes }) {
      return ["span", mergeAttributes(HTMLAttributes), 0];
    },
    onCreate() {
      editor = this.editor;
    },
    onDestroy() {
      if (editor === this.editor) editor = null;
    },
    addProseMirrorPlugins() {
      return [
        // A block that was cut is the same one where it is pasted: the client's part keeps its comments. (What
        // is cut leaves an empty block behind with its id, and what is pasted comes with a new one.)
        new Plugin({
          appendTransaction: (transactions, before, { doc, tr }) => {
            if (cutBlocks.length === 0 || !transactions.some((item) => item.getMeta("paste"))) return null;
            const had = new Set<string>();
            before.doc.descendants((node) => void (node.attrs.id && had.add(node.attrs.id)));
            const blocks: { node: ProseMirrorNode; pos: number }[] = [];
            doc.descendants((node, pos) => void (node.isTextblock && blocks.push({ node, pos })));
            for (const { type, text, id } of cutBlocks) {
              const left = blocks.find(({ node }) => node.attrs.id === id);
              const pasted = blocks.find(
                ({ node }) => node.type.name === type && node.textContent === text && !had.has(node.attrs.id)
              );
              if (!pasted || left === pasted || left?.node.content.size) continue;
              // two that say the same are two
              blocks.splice(blocks.indexOf(pasted), 1);
              tr.setNodeAttribute(pasted.pos, "id", id);
              if (left) tr.setNodeAttribute(left.pos, "id", pasted.node.attrs.id);
            }
            cutBlocks = [];
            return tr.docChanged ? tr : null;
          },
        }),
        new Plugin<TPluginState>({
          key: pluginKey,
          view: (view) => {
            composing = () => view.composing;
            return {
              update: ({ state }, before) => {
                if (
                  state.doc !== before.doc ||
                  !state.selection.eq(before.selection) ||
                  state.storedMarks !== before.storedMarks
                )
                  onUpdate();
              },
            };
          },
          state: {
            init: () => ({ styles: {}, rewriting: [] }),
            apply: (tr, value) => {
              const meta: Partial<TPluginState> | undefined = tr.getMeta(pluginKey);
              let { rewriting } = value;
              // the cursor went somewhere else, or the text went back: what is typed next is not the passage
              if ((tr.selectionSet && !tr.docChanged) || tr.getMeta("history$")) rewriting = [];
              else if (tr.docChanged)
                rewriting = rewriting.map(({ id, from, to }) => ({
                  id,
                  from: tr.mapping.map(from, -1),
                  to: tr.mapping.map(to, -1),
                }));
              return { styles: value.styles, rewriting, ...meta };
            },
          },
          // A passage that is typed over, or deleted and written again, is still that passage: the comment
          // shows how it ended. What is typed after one nobody touched is not.
          appendTransaction: (transactions, before, now) => {
            if (!transactions.some((tr) => tr.docChanged)) return null;
            // going back over the text brings its marks back too
            if (transactions.some((tr) => tr.getMeta("history$"))) return null;
            const was = pluginKey.getState(before)?.rewriting ?? [];
            const passages: ({ id: string; writing: boolean } & TRange)[] = [];
            for (const [id, ranges] of rangesOf(before.doc))
              for (const { from, to } of ranges)
                passages.push({ id, from, to, writing: was.some((item) => item.id === id && item.to === to) });
            for (const item of was)
              if (!passages.some(({ id, to }) => id === item.id && to === item.to))
                passages.push({ ...item, writing: true });
            if (passages.length === 0) return null;
            const touched = new Set<(typeof passages)[number]>();
            for (const map of transactions.flatMap((tr: Transaction) => tr.mapping.maps))
              for (const passage of passages) {
                let written = false;
                map.forEach((start, end) => {
                  if (end > start ? start < passage.to && end > passage.from : passage.writing && start === passage.to)
                    written = true;
                });
                if (written) {
                  touched.add(passage);
                  passage.writing = true;
                }
                passage.from = map.map(passage.from, -1);
                passage.to = map.map(passage.to, written ? 1 : -1);
              }
            if (touched.size === 0) return null;
            const tr = now.tr;
            const here = rangesOf(now.doc);
            const had = rangesOf(before.doc);
            const rewriting: TPluginState["rewriting"] = [];
            for (const { id, from, to } of touched) {
              const ranges = here.get(id) ?? [];
              // it was moved (dragged, or cut and pasted): it is there with its mark
              if (ranges.some((range) => range.to <= from || range.from >= to) && (from === to || !had.has(id)))
                continue;
              if (!had.has(id) && ranges.some((range) => range.from > from)) continue;
              // a new paragraph after it is not the passage any more
              if (to > from && !now.doc.resolve(from).sameParent(now.doc.resolve(to))) continue;
              const mark = now.schema.marks[MARK].create({ commentId: id });
              // an accent being composed breaks if its text is touched: it is marked once it is there
              if (to > from && !composing()) tr.addMark(from, to, mark);
              rewriting.push({ id, from, to });
            }
            tr.setMeta(pluginKey, { rewriting });
            // what comes next is typed with the mark already on
            if (now.selection.empty && !composing())
              for (const { id, to } of rewriting)
                if (to === now.selection.from) tr.addStoredMark(now.schema.marks[MARK].create({ commentId: id }));
            return tr;
          },
          props: {
            // a whole part goes in as it is, between two others: joined to the text of one, two parts would be one
            handlePaste: (view, _event, slice) => {
              if (!isPart(slice)) return false;
              const { tr } = view.state;
              if (!view.state.selection.empty) tr.deleteSelection();
              const { $from } = tr.selection;
              // on an empty line, that is its place
              if ($from.depth === 0 || $from.parent.content.size === 0) {
                if (view.state.selection.empty) return false;
                // over a whole line: it goes, and the part doesn't take what was under it
                const at = $from.depth === 0 ? $from.pos : betweenParts(tr.doc, $from.pos);
                tr.insert(at, slice.content);
                if ($from.depth > 0) tr.delete($from.before(1), $from.after(1));
              } else tr.insert(betweenParts(tr.doc, $from.pos), slice.content);
              view.dispatch(tr.setMeta("paste", true).setMeta("uiEvent", "paste").scrollIntoView());
              return true;
            },
            handleDrop: (view, event, slice, moved) => {
              const spot = isPart(slice) ? view.posAtCoords({ left: event.clientX, top: event.clientY }) : null;
              if (!spot || view.state.doc.resolve(spot.pos).depth === 0) return false;
              const { from, to } = view.state.selection;
              // onto itself: it stays
              if (moved && spot.pos >= from && spot.pos <= to) return true;
              const { tr } = view.state;
              const target = betweenParts(tr.doc, spot.pos);
              if (moved) tr.deleteRange(from, to);
              view.dispatch(tr.insert(tr.mapping.map(target), slice.content).setMeta("uiEvent", "drop"));
              event.preventDefault();
              return true;
            },
            handleDOMEvents: {
              cut: (view) => {
                cutBlocks = [];
                view.state.selection.content().content.descendants((node) => {
                  if (node.isTextblock && node.attrs.id && node.content.size > 0)
                    cutBlocks.push({ type: node.type.name, text: node.textContent, id: node.attrs.id });
                });
                return false;
              },
              compositionend: (view) => {
                window.setTimeout(() => {
                  if (view.isDestroyed || view.composing) return;
                  const { tr, schema } = view.state;
                  for (const { id, from, to } of pluginKey.getState(view.state)?.rewriting ?? [])
                    if (to > from) tr.addMark(from, to, schema.marks[MARK].create({ commentId: id }));
                  if (tr.docChanged) view.dispatch(tr);
                }, 60);
                return false;
              },
            },
            // a copy of a commented passage is only text; one that was cut takes its comment along
            transformPasted: (slice, view) => {
              // dragged to another place: the original goes
              if ((view.dragging as { move?: boolean } | null)?.move) return slice;
              const here = rangesOf(view.state.doc);
              const strip = (fragment: Fragment): Fragment => {
                const nodes: ProseMirrorNode[] = [];
                fragment.forEach((node) => {
                  const marks = node.marks.filter((mark) => mark.type.name !== MARK || !here.has(mark.attrs.commentId));
                  nodes.push((node.isLeaf ? node : node.copy(strip(node.content))).mark(marks));
                });
                return Fragment.fromArray(nodes);
              };
              return new Slice(strip(slice.content), slice.openStart, slice.openEnd);
            },
            decorations(state) {
              const styles = pluginKey.getState(state)?.styles ?? {};
              const decorations: Decoration[] = [];
              for (const [id, ranges] of rangesOf(state.doc)) {
                if (!styles[id]) continue;
                for (const { from, to } of ranges) decorations.push(Decoration.inline(from, to, { class: styles[id] }));
              }
              return DecorationSet.create(state.doc, decorations);
            },
            handleClick(view, pos) {
              const styles = pluginKey.getState(view.state)?.styles ?? {};
              const picked = [...rangesOf(view.state.doc)].find(
                ([id, ranges]) => styles[id] && ranges.some(({ from, to }) => pos >= from && pos <= to)
              );
              onPick(picked?.[0] ?? null);
              return false;
            },
          },
        }),
      ];
    },
  });

  const live = () => (editor && !editor.isDestroyed ? editor : null);

  return {
    extension,
    add: (id) => {
      const now = live();
      if (!now || now.state.selection.empty) return false;
      const { from, to } = now.state.selection;
      const mark = now.schema.marks[MARK].create({ commentId: id });
      // undoing goes back over what was written, never over what was commented
      const tr = now.state.tr.addMark(from, to, mark).setMeta("addToHistory", false);
      // code takes no marks
      if (!rangesOf(tr.doc).has(id)) return false;
      now.view.dispatch(tr);
      return true;
    },
    tie: (id, passage) => {
      const now = live();
      const ranges = now ? find(now.state.doc, passage) : [];
      if (!now || ranges.length === 0) return false;
      const mark = now.schema.marks[MARK].create({ commentId: id });
      const { tr } = now.state;
      for (const { from, to } of ranges) tr.addMark(from, to, mark);
      now.view.dispatch(tr.setMeta("addToHistory", false).setMeta("preventUpdate", true));
      return true;
    },
    remove: (id) => {
      const now = live();
      if (!now) return;
      const { tr, schema, doc } = now.state;
      for (const { from, to } of rangesOf(doc).get(id) ?? [])
        tr.removeMark(from, to, schema.marks[MARK].create({ commentId: id }));
      now.view.dispatch(tr.setMeta("addToHistory", false));
    },
    replace: (id, text) => {
      const now = live();
      const ranges = now ? rangesOf(now.state.doc).get(id) : undefined;
      if (!now || !ranges?.length || !text) return false;
      const { tr, doc, schema } = now.state;
      const [from, to] = [ranges[0].from, ranges[ranges.length - 1].to];
      if (!doc.resolve(from).sameParent(doc.resolve(to))) return false;
      // only what changes: the words that stay keep how they look (a bold one in the middle)
      const [start, end] = commonEnds(doc.textBetween(from, to, undefined, "\ufffc"), text);
      const [at, until] = [from + start, to - end];
      const written = text.slice(start, text.length - end);
      if (written) tr.replaceWith(at, until, schema.text(written, doc.nodeAt(at < to ? at : at - 1)?.marks));
      else if (at < until) tr.delete(at, until);
      now.view.dispatch(tr);
      return true;
    },
    textOf: (id) => {
      const now = live();
      const ranges = now ? rangesOf(now.state.doc).get(id) : undefined;
      if (!now || !ranges) return null;
      return ranges.map((range) => textIn(now.state.doc, range)).join("\n");
    },
    elementOf: (id) => live()?.view.dom.querySelector<HTMLElement>(`[data-comment-id="${CSS.escape(id)}"]`) ?? null,
    focus: (id) => {
      const now = live();
      const first = now ? rangesOf(now.state.doc).get(id)?.[0] : undefined;
      if (now && first) now.chain().setTextSelection(first.from).focus(undefined, { scrollIntoView: false }).run();
    },
    focusText: () => {
      const now = live();
      if (!now) return;
      let start: number | null = null;
      now.state.doc.descendants((node, pos) => {
        if (start === null && node.isTextblock && node.type.name !== "heading") start = pos + 1;
        return start === null;
      });
      now
        .chain()
        .setTextSelection(start ?? 1)
        .focus()
        .run();
    },
    caret: () => {
      const now = live();
      if (!now?.view.hasFocus()) return null;
      const { $from } = now.state.selection;
      return { block: $from.parent.attrs.id ?? null, offset: $from.parentOffset, pos: $from.pos };
    },
    placeCaret: ({ block, offset, pos }) => {
      const now = live();
      if (!now) return;
      const { doc } = now.state;
      let place = Math.min(pos, doc.content.size);
      if (block)
        doc.descendants((node, start) => {
          if (node.isTextblock && node.attrs.id === block) place = start + 1 + Math.min(offset, node.content.size);
        });
      now
        .chain()
        .setTextSelection(TextSelection.near(doc.resolve(place)).from)
        .focus(undefined, { scrollIntoView: false })
        .run();
    },
    setStyles: (styles) => {
      const now = live();
      if (now) now.view.dispatch(now.state.tr.setMeta(pluginKey, { styles }).setMeta("addToHistory", false));
    },
    selection: () => {
      const now = live();
      if (!now || now.state.selection.empty) return null;
      const { doc, selection } = now.state;
      const { from, to } = selection;
      const quote = textIn(doc, { from, to }).trim();
      if (!quote) return null;
      let block: { node: ProseMirrorNode; pos: number } | null = null;
      doc.nodesBetween(from, to, (node, pos) => {
        if (!block && node.isTextblock) block = { node, pos };
        return !block;
      });
      const passage: TPassage = { quote };
      if (block) {
        const { node, pos } = block as { node: ProseMirrorNode; pos: number };
        passage.block = node.attrs.id ?? undefined;
        // how many times the same words read before it in its block
        const { text, at } = lineOf([{ node, pos }]);
        const first = plain(quote.split("\n")[0]);
        passage.nth = placesOf(text, first).any.filter((place) => (at[place]?.from ?? 0) < from).length;
      }
      return { ...passage, top: now.view.coordsAtPos(from).top };
    },
    insertBlocks: (html, where) => {
      const now = live();
      if (!now) return;
      const { doc, selection } = now.state;
      let index = where === "end" ? doc.childCount - 1 : Math.min(selection.$from.index(0), doc.childCount - 1);
      let lastLevel = where === "block" ? 6 : 2;
      const startsNext = (at: number) => {
        const node = doc.child(at);
        return node.type.name === "heading" && node.attrs.level <= lastLevel;
      };
      if (where === "end") {
        // one already there is where to go on writing, not a second one
        const title = new DOMParser().parseFromString(html, "text/html").body.firstElementChild?.textContent ?? "";
        let there = -1;
        doc.forEach((node, _pos, at) => {
          if (node.type.name === "heading" && node.attrs.level <= 2 && plain(node.textContent) === title) there = at;
        });
        if (there >= 0) {
          let end = there;
          while (end + 1 < doc.childCount && !startsNext(end + 1)) end += 1;
          let pos = 0;
          for (let at = 0; at <= end; at += 1) pos += doc.child(at).nodeSize;
          now
            .chain()
            .focus()
            .setTextSelection(TextSelection.near(doc.resolve(pos), -1).from)
            .scrollIntoView()
            .run();
          return;
        }
      }
      const isTitle = (at: number) => {
        const node = doc.child(at);
        return node.type.name === "heading" && node.attrs.level <= 2;
      };
      if (where !== "end") {
        const before = (at: number) => {
          let title = at;
          while (title >= 0 && !isTitle(title)) title -= 1;
          return title;
        };
        // from the closing sections (questions, copy…) it goes to the end of the script itself
        let over = before(index);
        if (over >= 0 && closingSection(doc.child(over).textContent)) {
          while (over >= 0 && isTitle(over) && closingSection(doc.child(over).textContent)) {
            const title = before(over - 1);
            // text with no title over it is the script too
            over = title < 0 && over > 0 && !isTitle(over - 1) ? over - 1 : title;
          }
          index = over;
          lastLevel = 2;
        }
      }
      // after everything the title over the cursor holds: nothing below it changes its meaning
      while (index >= 0 && index + 1 < doc.childCount && !startsNext(index + 1)) index += 1;
      let from = 0;
      for (let at = 0; at < index; at += 1) from += doc.child(at).nodeSize;
      const block = index < 0 ? null : doc.child(index);
      const to = block ? from + block.nodeSize : 0;
      // an empty paragraph there is replaced, not left above
      const empty = block?.type.name === "paragraph" && block.content.size === 0;
      const start = empty ? from : to;
      now.commands.insertContentAt({ from: start, to }, html);
      // the cursor goes to the first thing left to write in what was added
      let cursor: number | null = null;
      now.state.doc.nodesBetween(start, now.state.doc.content.size, (node, pos) => {
        if (cursor === null && pos >= start && node.isTextblock && node.content.size === 0) cursor = pos + 1;
      });
      now
        .chain()
        .setTextSelection(cursor ?? start + 1)
        .focus()
        .run();
    },
  };
}
