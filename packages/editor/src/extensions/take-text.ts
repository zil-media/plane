/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { MarkType, Node as ProseMirrorNode } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";
import { Transform } from "@tiptap/pm/transform";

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

type TPair = [number, number];

/** Which of `size` things are which of `other`, in order, for the most that can be told (`worth`: 0, they aren't). */
function align(size: number, other: number, worth: (one: number, two: number) => number): TPair[] {
  const left = Array.from({ length: size + 1 }, () => new Array<number>(other + 1).fill(0));
  for (let i = size - 1; i >= 0; i -= 1)
    for (let j = other - 1; j >= 0; j -= 1) {
      const both = worth(i, j);
      left[i][j] = Math.max(left[i + 1][j], left[i][j + 1], both > 0 ? left[i + 1][j + 1] + both : 0);
    }
  const pairs: TPair[] = [];
  for (let i = 0, j = 0; i < size && j < other; ) {
    const both = worth(i, j);
    if (both > 0 && left[i][j] === left[i + 1][j + 1] + both) pairs.push([i++, j++]);
    else if (left[i + 1][j] >= left[i][j + 1]) i += 1;
    else j += 1;
  }
  return pairs;
}

const wordsOf = (text: string) => text.match(/[\p{L}\p{N}]+|[^\p{L}\p{N}]/gu) ?? [];

/** Of the ways to tell what was added or taken out, the one that starts first: " azul" before " chica" and not
 * "azul " in the middle of it, and a whole paragraph and not the end of one and the start of the next. */
function leftmost(pairs: TPair[], before: string[], after: string[]): TPair[] {
  const out = [...pairs];
  for (let gap = 1; gap <= out.length; gap += 1)
    for (let at = gap; at > 0; at -= 1) {
      const [i, j] = out[at - 1];
      const [nextI, nextJ] = out[at] ?? [before.length, after.length];
      if (nextJ - j === 1 && nextI - i > 1 && before[i] === before[nextI - 1]) out[at - 1] = [nextI - 1, j];
      else if (nextI - i === 1 && nextJ - j > 1 && after[j] === after[nextJ - 1]) out[at - 1] = [i, nextJ - 1];
      else break;
    }
  return out;
}

/** The words that are the same in both texts. */
function alignWords(before: string[], after: string[]): TPair[] {
  const most = Math.min(before.length, after.length);
  let start = 0;
  while (start < most && before[start] === after[start]) start += 1;
  let end = 0;
  while (end < most - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end += 1;
  const middle = align(before.length - start - end, after.length - start - end, (i, j) =>
    before[start + i] === after[start + j] ? before[start + i].length : 0
  );
  const pairs = [
    ...Array.from({ length: start }, (_, at): TPair => [at, at]),
    ...middle.map(([i, j]): TPair => [start + i, start + j]),
    ...Array.from({ length: end }, (_, at): TPair => [before.length - end + at, after.length - end + at]),
  ];
  return leftmost(pairs, before, after);
}

/** What there is between the pairs, from the last stretch to the first: [from, to] of each side. */
function gapsOf(pairs: TPair[], size: number, other: number): [TPair, TPair][] {
  const gaps: [TPair, TPair][] = [];
  const ends: TPair[] = [[-1, -1], ...pairs, [size, other]];
  for (let at = ends.length - 1; at > 0; at -= 1)
    gaps.push([
      [ends[at - 1][0] + 1, ends[at][0]],
      [ends[at - 1][1] + 1, ends[at][1]],
    ]);
  return gaps;
}

/** The pieces of a block's text: its words and signs, and what isn't text (a line break). */
function piecesOf(block: ProseMirrorNode) {
  const pieces: string[] = [];
  const ends: number[] = [0];
  block.forEach((child) => {
    const own = child.isText ? wordsOf(child.text ?? "") : [`\ufffc${JSON.stringify(child)}`];
    for (const piece of own) {
      pieces.push(piece);
      ends.push((ends.at(-1) ?? 0) + (child.isText ? piece.length : child.nodeSize));
    }
  });
  return { pieces, ends };
}

/** Writes in our block the words that are different in theirs. */
function rewrite(tr: Transaction, from: number, ours: ProseMirrorNode, theirs: ProseMirrorNode) {
  const [mine, other] = [piecesOf(ours), piecesOf(theirs)];
  for (const [[start, end], [startThere, endThere]] of gapsOf(
    alignWords(mine.pieces, other.pieces),
    mine.pieces.length,
    other.pieces.length
  )) {
    if (start === end && startThere === endThere) continue;
    tr.replaceWith(
      from + mine.ends[start],
      from + mine.ends[end],
      theirs.content.cut(other.ends[startThere], other.ends[endThere])
    );
  }
}

/** Gives our block, which says the same as theirs, its format; `apart` is no format. */
function format(tr: Transaction, from: number, theirs: ProseMirrorNode, apart: MarkType) {
  theirs.forEach((child, offset) => {
    const [start, end] = [from + offset, from + offset + child.nodeSize];
    tr.doc.nodesBetween(start, end, (node, pos) => {
      if (!node.isInline) return;
      const [left, right] = [Math.max(start, pos), Math.min(end, pos + node.nodeSize)];
      for (const mark of node.marks)
        if (mark.type !== apart && !mark.isInSet(child.marks)) tr.removeMark(left, right, mark);
      for (const mark of child.marks) if (!mark.isInSet(node.marks)) tr.addMark(left, right, mark);
    });
  });
}

/** How surely two blocks are the same one: what they say counts more than their id, which stays with the first half
 * of one made two. */
function likeness(one: ProseMirrorNode, other: ProseMirrorNode) {
  const text = one.isTextblock && other.isTextblock && !one.type.spec.code && !other.type.spec.code;
  if (one.type !== other.type && !text) return 0;
  const id = !!one.attrs.id && one.attrs.id === other.attrs.id;
  const [mine, theirs] = [one.textContent, other.textContent];
  if (mine === theirs) return (mine ? 5 : 1) + (id ? 1 : 0);
  if (!one.isTextblock) return 2;
  const [start, end] = commonEnds(mine, theirs);
  if (start + end >= Math.max(mine.length, theirs.length) / 2) return id ? 4 : 3;
  return id ? 2 : 0;
}

const childrenOf = (node: ProseMirrorNode) => {
  const nodes: ProseMirrorNode[] = [];
  const starts: number[] = [0];
  node.forEach((child, offset) => {
    nodes.push(child);
    starts.push(offset + child.nodeSize);
  });
  return { nodes, starts };
};

/** Makes what is in our node what is in theirs. From the last block to the first: what comes before the one being
 * written stays where it was. */
function merge(tr: Transaction, from: number, ours: ProseMirrorNode, theirs: ProseMirrorNode, apart: MarkType) {
  const [mine, other] = [childrenOf(ours), childrenOf(theirs)];
  const pairs = align(mine.nodes.length, other.nodes.length, (i, j) => likeness(mine.nodes[i], other.nodes[j]));
  gapsOf(pairs, mine.nodes.length, other.nodes.length).forEach(([[start, end], [startThere, endThere]], at) => {
    const pair = pairs[pairs.length - at];
    if (pair) {
      const [node, next, pos] = [mine.nodes[pair[0]], other.nodes[pair[1]], from + mine.starts[pair[0]]];
      if (node.isTextblock) {
        rewrite(tr, pos + 1, node, next);
        format(tr, pos + 1, next, apart);
      } else if (!node.isLeaf) merge(tr, pos + 1, node, next, apart);
      // one that has no id yet keeps the one it was given here
      const attrs = { ...next.attrs, ...("id" in next.attrs && { id: next.attrs.id ?? node.attrs.id }) };
      if (node.type !== next.type || JSON.stringify(attrs) !== JSON.stringify(node.attrs))
        tr.setNodeMarkup(pos, next.type, attrs, next.marks);
    }
    if (start < end || startThere < endThere)
      tr.replaceWith(from + mine.starts[start], from + mine.starts[end], other.nodes.slice(startThere, endThere));
  });
}

/** Everything a text says, letter by letter, and where each one is. */
function lettersOf(doc: ProseMirrorNode) {
  let text = "";
  const at: number[] = [];
  doc.descendants((node, pos) => {
    if (node.isText) for (let i = 0; i < (node.text ?? "").length; i += 1) at.push(pos + i);
    else if (node.isLeaf || node.isTextblock) at.push(pos);
    text += node.isText ? node.text : node.isLeaf ? "\ufffc" : node.isTextblock ? "\n" : "";
  });
  return { text, at };
}

/** Where a place of one text is in the other: next to the same letter, the one before it or (`next`, the start of what
 * is selected) the one after. Where that word was written over, at the end of what is there now, or at its start; and
 * where it was taken out, after what was before it. */
function follower(before: ProseMirrorNode, after: ProseMirrorNode) {
  const [mine, theirs] = [lettersOf(before), lettersOf(after)];
  const [words, others] = [wordsOf(mine.text), wordsOf(theirs.text)];
  const startsOf = (list: string[]) => {
    let start = 0;
    return list.map((word) => (start += word.length) - word.length);
  };
  const [starts, startsThere] = [startsOf(words), startsOf(others)];
  const same = new Map(alignWords(words, others));
  // the start of a block is inside it
  const beside = (letter: number, next: boolean) => theirs.at[letter] + (next && theirs.text[letter] !== "\n" ? 0 : 1);
  return (pos: number, next = false) => {
    const following = mine.at.findIndex((place) => place >= pos);
    const letter = following < 0 ? mine.at.length - 1 : next ? following : following - 1;
    const word = starts.findLastIndex((start) => start <= letter);
    const there = same.get(word);
    if (there !== undefined) return beside(startsThere[there] + letter - starts[word], next);
    let [last, then] = [word, word];
    while (last >= 0 && !same.has(last)) last -= 1;
    while (then < words.length && !same.has(then)) then += 1;
    const [start, end] = [(same.get(last) ?? -1) + 1, same.get(then) ?? others.length];
    if (start < end) return beside(next ? startsThere[start] : startsThere[end - 1] + others[end - 1].length - 1, next);
    return start > 0 ? beside(startsThere[start - 1] + others[start - 1].length - 1, false) : 1;
  };
}

/** What a text says and how it looks, whatever its blocks are called. */
const contentOf = (doc: ProseMirrorNode) => JSON.stringify(doc, (key, value) => (key === "id" ? undefined : value));

/**
 * Turns the document into `theirs` touching only what is different, so that whoever is writing on it goes on after
 * the same letter and can still undo what they wrote. `apart` are the marks that aren't written in a text (its
 * comments): neither looked at nor touched.
 */
export function takeText(tr: Transaction, theirs: ProseMirrorNode, apart: MarkType): Transaction {
  const bare = (doc: ProseMirrorNode) => new Transform(doc).removeMark(0, doc.content.size, apart).doc;
  const { selection } = tr;
  const [ours, wanted] = [bare(tr.doc), bare(theirs)];
  merge(tr, 0, ours, wanted, apart);
  if (contentOf(bare(tr.doc)) !== contentOf(wanted)) tr.replaceWith(0, tr.doc.content.size, wanted.content);
  if (selection instanceof TextSelection) {
    const follow = follower(ours, tr.doc);
    const to = follow(selection.to);
    const from = selection.empty ? to : Math.min(follow(selection.from, true), to);
    const forward = selection.anchor <= selection.head;
    tr.setSelection(TextSelection.create(tr.doc, forward ? from : to, forward ? to : from));
  }
  return tr;
}
