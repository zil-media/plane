/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Fragment } from "@tiptap/pm/model";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Selection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";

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

/** Blocks of one text in a row, and where the first one starts in it. */
type TBlocks = { nodes: ProseMirrorNode[]; from: number };

const childrenOf = (node: ProseMirrorNode, from: number): TBlocks => {
  const nodes: ProseMirrorNode[] = [];
  node.forEach((child) => nodes.push(child));
  return { nodes, from };
};
const sizeOf = (nodes: ProseMirrorNode[]) => nodes.reduce((size, node) => size + node.nodeSize, 0);
const part = ({ nodes, from }: TBlocks, start: number, end: number): TBlocks => ({
  nodes: nodes.slice(start, end),
  from: from + sizeOf(nodes.slice(0, start)),
});

/** How surely two blocks are the same one: its id, or what it says; a list is that list, whatever changed in it; and
 * one that shares most of its letters is that one corrected. */
function likeness(one: ProseMirrorNode, other: ProseMirrorNode) {
  if (one.type !== other.type) return 0;
  const [mine, theirs] = [one.textContent, other.textContent];
  if ((!!one.attrs.id && one.attrs.id === other.attrs.id) || mine === theirs) return 4;
  if (!one.isTextblock) return 2;
  const [start, end] = commonEnds(mine, theirs);
  return start + end >= Math.max(mine.length, theirs.length) / 2 ? 1 : 0;
}

/** The blocks that are the same one in both texts, in order. */
function pairsOf(ours: ProseMirrorNode[], theirs: ProseMirrorNode[]): [number, number][] {
  const alike = ours.map((one) => theirs.map((other) => likeness(one, other)));
  // how much there is to pair from each place on
  const left = Array.from({ length: ours.length + 1 }, () => new Array<number>(theirs.length + 1).fill(0));
  for (let i = ours.length - 1; i >= 0; i -= 1)
    for (let j = theirs.length - 1; j >= 0; j -= 1)
      left[i][j] = Math.max(left[i + 1][j], left[i][j + 1], alike[i][j] > 0 ? left[i + 1][j + 1] + alike[i][j] : 0);
  const pairs: [number, number][] = [];
  for (let i = 0, j = 0; i < ours.length && j < theirs.length; )
    if (alike[i][j] > 0 && left[i][j] === left[i + 1][j + 1] + alike[i][j]) pairs.push([i++, j++]);
    else if (left[i + 1][j] >= left[i][j + 1]) i += 1;
    else j += 1;
  // one paragraph made two, or two made one: they are read together, with what comes after the first
  return pairs.filter(([i, j], at) => {
    const [nextI, nextJ] = pairs[at + 1] ?? [ours.length, theirs.length];
    const [mine, others] = [ours[i].textContent, theirs[j].textContent];
    const [alone, added] = [nextI - i - 1, nextJ - j - 1];
    const split = added > alone && mine.length > others.length && mine.startsWith(others);
    const joined = alone > added && others.length > mine.length && others.startsWith(mine);
    return !ours[i].isTextblock || !(split || joined);
  });
}

/** Writes over our stretch only what is different in theirs, from the first letter that changes to the last one. */
function rewrite(tr: Transaction, theirs: ProseMirrorNode, ours: TBlocks, other: TBlocks) {
  const [one, two] = [Fragment.from(ours.nodes), Fragment.from(other.nodes)];
  const start = one.findDiffStart(two, ours.from);
  if (start === null) return;
  const startThere = start - ours.from + other.from;
  const end = one.findDiffEnd(two, ours.from + one.size, other.from + two.size) ?? { a: start, b: startThere };
  // what repeats ("ana" → "anana") can count for the start and for the end
  const twice = Math.max(0, start - end.a, startThere - end.b);
  tr.replace(start, end.a + twice, theirs.slice(startThere, end.b + twice));
}

/** From the last block to the first: what is before the one being written stays where it was. */
function merge(tr: Transaction, theirs: ProseMirrorNode, ours: TBlocks, other: TBlocks) {
  const take = (i: number, j: number) => {
    const [mine, block] = [part(ours, i, i + 1), part(other, j, j + 1)];
    const [node, next] = [mine.nodes[0], block.nodes[0]];
    if (node.isTextblock)
      rewrite(tr, theirs, { ...childrenOf(node, mine.from + 1) }, { ...childrenOf(next, block.from + 1) });
    else if (!node.isLeaf) merge(tr, theirs, childrenOf(node, mine.from + 1), childrenOf(next, block.from + 1));
    // one that has no id yet keeps the one it was given here
    const attrs = { ...next.attrs, ...("id" in next.attrs && { id: next.attrs.id ?? node.attrs.id }) };
    if (JSON.stringify(attrs) !== JSON.stringify(node.attrs)) tr.setNodeMarkup(mine.from, null, attrs, next.marks);
  };
  const pairs = [...pairsOf(ours.nodes, other.nodes), [ours.nodes.length, other.nodes.length]];
  for (let at = pairs.length - 1; at >= 0; at -= 1) {
    const [i, j] = pairs[at];
    if (i < ours.nodes.length) take(i, j);
    // between this pair and the one before
    const [fromI, fromJ] = at > 0 ? [pairs[at - 1][0] + 1, pairs[at - 1][1] + 1] : [0, 0];
    const [mine, block] = [part(ours, fromI, i), part(other, fromJ, j)];
    const oneToOne =
      mine.nodes.length === block.nodes.length && mine.nodes.every((node, n) => node.type === block.nodes[n].type);
    if (!oneToOne) rewrite(tr, theirs, mine, block);
    else for (let n = i - fromI - 1; n >= 0; n -= 1) take(fromI + n, fromJ + n);
  }
}

/**
 * Turns the document into `theirs` touching only what is different, so that whoever is writing on it goes on after
 * the same letter: the cursor, the selection and what they can undo stay with the words they were on. `bare` leaves
 * out of a text what isn't written in it (the marks of the comments).
 */
export function takeText(
  tr: Transaction,
  theirs: ProseMirrorNode,
  bare: (doc: ProseMirrorNode) => ProseMirrorNode
): Transaction {
  const { selection } = tr;
  const [ours, wanted] = [bare(tr.doc), bare(theirs)];
  merge(tr, wanted, childrenOf(ours, 0), childrenOf(wanted, 0));
  const text = (doc: ProseMirrorNode) => bare(doc).textBetween(0, doc.content.size, "\n", " ");
  if (text(tr.doc) !== text(wanted)) tr.replaceWith(0, tr.doc.content.size, wanted.content);
  if (selection.empty) {
    // their paragraph is no more: the end of the one before, not the start of what comes next
    const at = tr.doc.resolve(tr.mapping.map(selection.head));
    if (!at.parent.inlineContent) tr.setSelection(Selection.near(at, -1));
  }
  return tr;
}
