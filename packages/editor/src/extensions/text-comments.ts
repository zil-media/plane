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

const MARK = "textComment";

type TRange = { from: number; to: number };

/** How each comment's passage looks: the class names by comment id ("" leaves the text plain). */
type TCommentStyles = Record<string, string>;

type TPluginState = {
  styles: TCommentStyles;
  /** the passages being written again, and where they end: what is typed there is still the passage */
  rewriting: Record<string, number>;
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

const plain = (text: string) => text.replace(/\s+/g, " ").trim();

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

/** The passage's stretches in the text as it is now (none when it doesn't read there any more). */
function find(doc: ProseMirrorNode, { quote, block, nth = 0, section }: TPassage): TRange[] {
  const blocks: { node: ProseMirrorNode; pos: number; id: string | null; section: string | null }[] = [];
  let title: string | null = null;
  doc.forEach((top, start) => {
    if (top.type.name === "heading" && top.attrs.level <= 2) title = top.attrs.id ?? null;
    if (top.isTextblock) blocks.push({ node: top, pos: start, id: top.attrs.id ?? null, section: title });
    else
      top.descendants((node, offset) => {
        if (!node.isTextblock) return true;
        blocks.push({ node, pos: start + 1 + offset, id: node.attrs.id ?? null, section: title });
        return false;
      });
  });
  const wanted = plain(quote);
  if (!wanted) return [];
  // the client selects over the portal's own label too ("En pantalla: …")
  const bare = wanted.replace(/^[^:]{3,20}:\s+/, "");
  const start = blocks.findIndex((item) => block && item.id === block);
  const own = blocks.filter((item) => section && item.section === section);
  // from its own block on, then its section, then anywhere
  const places = [start >= 0 ? blocks.slice(start) : [], own, blocks];
  for (const [index, place] of places.entries()) {
    if (place.length === 0) continue;
    const { text, at } = lineOf(place);
    for (const words of bare === wanted ? [wanted] : [wanted, bare]) {
      let found = text.indexOf(words);
      for (let turn = 0; index === 0 && turn < nth && found >= 0; turn += 1) {
        const next = text.indexOf(words, found + 1);
        if (next < 0) break;
        found = next;
      }
      if (found < 0) continue;
      const ranges: TRange[] = [];
      for (const spot of at.slice(found, found + words.length)) {
        const last = ranges.at(-1);
        if (!spot) continue;
        if (last && spot.from <= last.to) last.to = Math.max(last.to, spot.to);
        else ranges.push({ ...spot });
      }
      return ranges;
    }
  }
  return [];
}

export type TTextComments = {
  /** The editor extension: hand it to the editor through its `extensions`. */
  extension: Mark;
  /** Ties the selected text to a comment; false when nothing is selected. */
  add: (id: string) => boolean;
  /** Ties a comment to where its passage reads (the mark was not in the text). Not an edit: nobody hears of it. */
  tie: (id: string, passage: TPassage) => boolean;
  /** Lets go of a comment's text. */
  remove: (id: string) => void;
  /** The text a comment sits on, as it reads now (null once it was deleted). */
  textOf: (id: string) => string | null;
  /** The first element of a comment's passage on screen. */
  elementOf: (id: string) => HTMLElement | null;
  /** Puts the cursor at the start of a comment's passage. */
  focus: (id: string) => void;
  /** Puts the cursor at the start of the text, past its first title. */
  focusText: () => void;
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
        new Plugin<TPluginState>({
          key: pluginKey,
          view: () => ({
            update: ({ state }, before) => {
              if (
                state.doc !== before.doc ||
                !state.selection.eq(before.selection) ||
                state.storedMarks !== before.storedMarks
              )
                onUpdate();
            },
          }),
          state: {
            init: () => ({ styles: {}, rewriting: {} }),
            apply: (tr, value) => {
              const meta: Partial<TPluginState> | undefined = tr.getMeta(pluginKey);
              let { rewriting } = value;
              // the cursor went somewhere else: what is typed next is not the passage
              if (tr.selectionSet && !tr.docChanged) rewriting = {};
              else if (tr.docChanged)
                rewriting = Object.fromEntries(
                  Object.entries(rewriting).map(([id, pos]) => [id, tr.mapping.map(pos, -1)])
                );
              return { styles: value.styles, rewriting, ...meta };
            },
          },
          // A passage that is typed over, or deleted and written again, is still that passage: the comment
          // shows how it ended. What is typed after one nobody touched is not.
          appendTransaction: (transactions, before, now) => {
            if (!transactions.some((tr) => tr.docChanged)) return null;
            const was = pluginKey.getState(before)?.rewriting ?? {};
            const passages = new Map<string, { from: number; to: number; writing: boolean }>();
            for (const [id, list] of rangesOf(before.doc))
              passages.set(id, { from: list[0].from, to: list[list.length - 1].to, writing: id in was });
            for (const [id, pos] of Object.entries(was))
              if (!passages.has(id)) passages.set(id, { from: pos, to: pos, writing: true });
            if (passages.size === 0) return null;
            const touched = new Set<string>();
            for (const map of transactions.flatMap((tr: Transaction) => tr.mapping.maps))
              for (const [id, passage] of passages) {
                let written = false;
                map.forEach((start, end) => {
                  if (end > start ? start < passage.to && end > passage.from : passage.writing && start === passage.to)
                    written = true;
                });
                if (written) {
                  touched.add(id);
                  passage.writing = true;
                }
                passage.from = map.map(passage.from, -1);
                passage.to = map.map(passage.to, written ? 1 : -1);
              }
            if (touched.size === 0) return null;
            const tr = now.tr;
            const rewriting = { ...pluginKey.getState(now)?.rewriting };
            const size = now.doc.content.size;
            for (const id of touched) {
              const passage = passages.get(id);
              if (!passage) continue;
              const from = Math.min(passage.from, size);
              const to = Math.min(passage.to, size);
              // a new paragraph after it is not the passage any more
              const written = to > from && now.doc.resolve(from).sameParent(now.doc.resolve(to));
              if (written) tr.addMark(from, to, now.schema.marks[MARK].create({ commentId: id }));
              if (written || to === from) rewriting[id] = to;
              else delete rewriting[id];
            }
            return tr.setMeta(pluginKey, { rewriting });
          },
          props: {
            // a copy of a commented passage is only text; one that was cut takes its comment along
            transformPasted: (slice, view) => {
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
      now.view.dispatch(now.state.tr.addMark(from, to, mark).setMeta("addToHistory", false));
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
        let nth = 0;
        for (let spot = text.indexOf(first); spot >= 0 && first; spot = text.indexOf(first, spot + 1)) {
          if ((at[spot]?.from ?? 0) >= from) break;
          nth += 1;
        }
        passage.nth = nth;
      }
      return { ...passage, top: now.view.coordsAtPos(from).top };
    },
    insertBlocks: (html, where) => {
      const now = live();
      if (!now) return;
      const { doc, selection } = now.state;
      let index = where === "end" ? doc.childCount - 1 : Math.min(selection.$from.index(0), doc.childCount - 1);
      const lastLevel = where === "block" ? 6 : 2;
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
      // after everything the title over the cursor holds: nothing below it changes its meaning
      while (index + 1 < doc.childCount && !startsNext(index + 1)) index += 1;
      let from = 0;
      for (let at = 0; at < index; at += 1) from += doc.child(at).nodeSize;
      const block = doc.child(index);
      const to = from + block.nodeSize;
      // an empty paragraph there is replaced, not left above
      const empty = block.type.name === "paragraph" && block.content.size === 0;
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
