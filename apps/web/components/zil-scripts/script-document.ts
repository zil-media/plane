/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { isEqual } from "lodash-es";
// plane imports
import type { TPassage } from "@plane/editor";
import { SCRIPT_TITLES, scriptDocument } from "@plane/editor";
// services
import type { TZilScript, TZilScriptComment } from "@/services/zil-scripts.service";

/** The script's comments (none for a moment while a deploy has the panel ahead of the API). */
export const commentsOf = (script: Pick<TZilScript, "comments">): TZilScriptComment[] => script.comments ?? [];

/** What tells one text of a script from another (one never opened as a document has only its boxes). */
export const textKey = ({ body_html, parts, questions, boxes }: TZilScript): string =>
  body_html ||
  JSON.stringify([
    parts,
    questions.map((item) => item.text),
    boxes.copy.text,
    boxes.references.text,
    boxes.production.text,
  ]);

const unmarked = (html: string) => {
  const { body } = new DOMParser().parseFromString(html, "text/html");
  for (const mark of Array.from(body.querySelectorAll("span[data-comment-id]")))
    mark.replaceWith(...Array.from(mark.childNodes));
  body.normalize();
  return body.innerHTML;
};

/** Whether two of those keys are the same text: a comment only leaves its mark on it. */
export const sameText = (one: string, other: string | undefined): boolean =>
  one === other ||
  (!!other && [one, other].some((key) => key.includes("data-comment-id")) && unmarked(one) === unmarked(other));

/** The document the script opens as: its own, or laid out from the boxes it was written in. */
export function documentOf(script: TZilScript): string {
  const { body } = new DOMParser().parseFromString(script.body_html || scriptDocument(script), "text/html");
  const comments = commentsOf(script);
  // a comment that was started and never saved left its mark behind
  for (const mark of Array.from(body.querySelectorAll("span[data-comment-id]")))
    if (!comments.some((comment) => comment.id === mark.getAttribute("data-comment-id")))
      mark.replaceWith(...Array.from(mark.childNodes));
  return body.innerHTML;
}

/** Whether from one text to the other only the comments changed: nothing was written. */
export function onlyComments(before: TZilScript, after: TZilScript): boolean {
  const said = ({ code, title, details, publish_date, objective, parts, questions, boxes }: TZilScript) => ({
    code,
    title,
    details,
    publish_date,
    objective,
    parts,
    questions: questions.map((item) => item.text),
    boxes,
  });
  // the format counts, not what the editor adds to each block
  const written = (script: TZilScript) =>
    documentOf({ ...script, comments: [] }).replace(/<([a-z0-9]+)[^>]*>/g, "<$1>");
  return isEqual(said(before), said(after)) && written(before) === written(after);
}

/** Where a comment's passage is. An answer is about its question, wherever that is written. */
export const passageOf = (comment: TZilScriptComment): TPassage => ({
  quote: comment.quote,
  block: comment.block,
  nth: comment.nth,
  section: comment.part_id,
});

/** The client's comments nobody took care of yet (or that were opened again): what holds the script back. */
export const openClientComments = (script: TZilScript) =>
  commentsOf(script).filter((comment) => comment.from === "client" && !comment.resolved);

/** What the review inside the team marked (or the agent left to who approves). */
export const marksOf = (script: TZilScript) => {
  const marks = new Set(script.check?.state === "approved" ? [] : script.check?.marks);
  return commentsOf(script).filter((comment) => marks.has(comment.id));
};
/** Of that, what nobody took care of yet. */
export const openMarks = (script: TZilScript) => marksOf(script).filter((comment) => !comment.resolved);

/** What a script still needs before it can go to the client (the API checks the same). */
export function missingOf(script: TZilScript): ("title" | "publish_date" | "hook" | "voice")[] {
  const missing: ("title" | "publish_date" | "hook" | "voice")[] = [];
  // the suggested title counts, as in the API
  if (!script.title.trim() && !script.auto_title) missing.push("title");
  // a post without a date never shows on the calendar
  if (!script.publish_date) missing.push("publish_date");
  if (!script.parts[0]?.voice.trim()) missing.push("hook");
  else if (script.parts.some((part) => !part.voice.trim() && !part.screen.trim() && !part.visual.trim()))
    missing.push("voice");
  return missing;
}

/** What "Insertar" adds, with its title already in place. */
export const INSERTS = [
  { key: "voice", html: `<h3>${SCRIPT_TITLES.voice}</h3><p></p>`, where: "block" },
  { key: "screen", html: `<h3>${SCRIPT_TITLES.screen}</h3><p></p>`, where: "block" },
  { key: "visual", html: `<h3>${SCRIPT_TITLES.visual}</h3><p></p>`, where: "block" },
  { key: "part", html: "<h2></h2><p></p>", where: "section" },
  { key: "questions", html: `<h2>${SCRIPT_TITLES.questions}</h2><ul><li><p></p></li></ul>`, where: "end" },
  { key: "copy", html: `<h2>${SCRIPT_TITLES.copy}</h2><p></p>`, where: "end" },
  { key: "references", html: `<h2>${SCRIPT_TITLES.references}</h2><p></p>`, where: "end" },
  { key: "production", html: `<h2>${SCRIPT_TITLES.production}</h2><p></p>`, where: "end" },
] as const;
