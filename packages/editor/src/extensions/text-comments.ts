/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Mark, mergeAttributes } from "@tiptap/core";
import type { Editor } from "@tiptap/core";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

const MARK = "textComment";

type TRange = { from: number; to: number };

/** How each comment's passage looks: the class names by comment id ("" leaves the text plain). */
type TCommentStyles = Record<string, string>;

const stylesKey = new PluginKey<TCommentStyles>("textCommentStyles");

/** The stretches of text each comment sits on, in reading order. */
function rangesOf(doc: ProseMirrorNode) {
  const ranges = new Map<string, TRange[]>();
  doc.descendants((node, pos) => {
    if (!node.isText) return;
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

export type TTextComments = {
  /** The editor extension: hand it to the editor through its `extensions`. */
  extension: Mark;
  /** Ties the selected text to a comment; false when nothing is selected. */
  add: (id: string) => boolean;
  /** Lets go of a comment's text. */
  remove: (id: string) => void;
  /** The text a comment sits on, as it reads now (null once it was deleted). */
  textOf: (id: string) => string | null;
  /** The first element of a comment's passage on screen. */
  elementOf: (id: string) => HTMLElement | null;
  /** Puts the cursor at the start of a comment's passage. */
  focus: (id: string) => void;
  /** The class names of each comment's passage. */
  setStyles: (styles: TCommentStyles) => void;
  /** The selected text and where it starts on screen (null when nothing is selected). */
  selection: () => { text: string; top: number } | null;
  /** Adds blocks where the cursor is: after its block, after its section (up to the next title), or last. */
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
    // what is typed over a passage is still that passage: the comment shows how it ended
    inclusive: true,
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
        new Plugin<TCommentStyles>({
          key: stylesKey,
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
            init: () => ({}),
            apply: (tr, value) => tr.getMeta(stylesKey) ?? value,
          },
          // a passage deleted to be written again keeps its comment: what is typed there next takes it
          appendTransaction: (transactions, before, now) => {
            if (!transactions.some((tr) => tr.docChanged) || !now.selection.empty) return null;
            const left = rangesOf(now.doc);
            const marks = [...rangesOf(before.doc)]
              .filter(([id, [first]]) => {
                if (left.has(id)) return false;
                const at = transactions.reduce((pos, tr) => tr.mapping.map(pos), first.from);
                return at === now.selection.from;
              })
              .map(([commentId]) => now.schema.marks[MARK].create({ commentId }));
            if (marks.length === 0) return null;
            return marks.reduce((tr, mark) => tr.addStoredMark(mark), now.tr);
          },
          props: {
            decorations(state) {
              const styles = stylesKey.getState(state) ?? {};
              const decorations: Decoration[] = [];
              for (const [id, ranges] of rangesOf(state.doc)) {
                if (!styles[id]) continue;
                for (const { from, to } of ranges) decorations.push(Decoration.inline(from, to, { class: styles[id] }));
              }
              return DecorationSet.create(state.doc, decorations);
            },
            handleClick(view, pos) {
              const styles = stylesKey.getState(view.state) ?? {};
              const picked = view.state.doc
                .resolve(pos)
                .marks()
                .find((mark) => mark.type.name === MARK && styles[mark.attrs.commentId]);
              onPick(picked?.attrs.commentId ?? null);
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
      return now.chain().setMark(MARK, { commentId: id }).run();
    },
    remove: (id) => {
      const now = live();
      if (!now) return;
      const { tr, schema, doc } = now.state;
      for (const { from, to } of rangesOf(doc).get(id) ?? [])
        tr.removeMark(from, to, schema.marks[MARK].create({ commentId: id }));
      now.view.dispatch(tr);
    },
    textOf: (id) => {
      const now = live();
      const ranges = now ? rangesOf(now.state.doc).get(id) : undefined;
      if (!now || !ranges) return null;
      return ranges.map(({ from, to }) => now.state.doc.textBetween(from, to, "\n")).join(" ");
    },
    elementOf: (id) => live()?.view.dom.querySelector<HTMLElement>(`[data-comment-id="${CSS.escape(id)}"]`) ?? null,
    focus: (id) => {
      const now = live();
      const first = now ? rangesOf(now.state.doc).get(id)?.[0] : undefined;
      if (now && first) now.chain().setTextSelection(first.from).focus(undefined, { scrollIntoView: false }).run();
    },
    setStyles: (styles) => {
      const now = live();
      if (now) now.view.dispatch(now.state.tr.setMeta(stylesKey, styles).setMeta("addToHistory", false));
    },
    selection: () => {
      const now = live();
      if (!now || now.state.selection.empty) return null;
      const { from, to } = now.state.selection;
      const text = now.state.doc.textBetween(from, to, "\n").trim();
      return text ? { text, top: now.view.coordsAtPos(from).top } : null;
    },
    insertBlocks: (html, where) => {
      const now = live();
      if (!now) return;
      const { doc, selection } = now.state;
      let index = where === "end" ? doc.childCount - 1 : Math.min(selection.$from.index(0), doc.childCount - 1);
      const startsSection = (at: number) => {
        const node = doc.child(at);
        return node.type.name === "heading" && node.attrs.level <= 2;
      };
      if (where === "section") while (index + 1 < doc.childCount && !startsSection(index + 1)) index += 1;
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
