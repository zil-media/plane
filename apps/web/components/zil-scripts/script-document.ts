/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TZilScript, TZilScriptBox, TZilScriptComment, TZilScriptPart } from "@/services/zil-scripts.service";

/**
 * A script as a document and back. The team writes freely: a title ("Hook · 0–5 s") starts a part, a
 * subtitle ("En pantalla", "Imagen") says what the text under it is, everything else is what is said.
 * The client still reads parts, questions and boxes, so they are read from the document on each change.
 */

/** The titles the document gives a meaning to; any other title is a part of the script. */
export const SECTION_TITLES = {
  questions: "Para confirmar con el cliente",
  copy: "Texto del posteo",
  references: "Referencias",
  production: "Producción",
} as const;
export const SCREEN_TITLE = "En pantalla";
export const VISUAL_TITLE = "Imagen";

type TSection = keyof typeof SECTION_TITLES;

const SECTION_NAMES: Record<string, TSection> = {
  "para confirmar con el cliente": "questions",
  "para confirmar": "questions",
  "preguntas para el cliente": "questions",
  "texto del posteo": "copy",
  copy: "copy",
  referencias: "references",
  produccion: "production",
};
const TRACK_NAMES: Record<string, "screen" | "visual"> = {
  "en pantalla": "screen",
  "texto en pantalla": "screen",
  imagen: "visual",
  visual: "visual",
  "lo que se ve": "visual",
};
/** "En pantalla: …" written in one line, without the subtitle. */
const INLINE_TRACK = /^(en pantalla|texto en pantalla|imagen|visual)\s*:\s*/i;
/** The time at the end of a part's title: "Hook · 0–5 s", "Cuerpo 5-22", "Cierre (22 a 30 seg)". */
const TIME = /[\s·(-]+(\d+\s*(?:[-–—a]\s*\d+\s*(?:s|seg|segundos|")?|s|seg|segundos|"))\)?\s*$/i;

const nameOf = (title: string) =>
  title
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[:.]\s*$/, "")
    .trim()
    .toLowerCase();

const escape = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const paragraphs = (text: string) =>
  text
    .split(/\n+/)
    .filter((line) => line.trim())
    .map((line) => `<p>${escape(line.trim())}</p>`)
    .join("");

/** The document of a script that was written in boxes. */
function fromBoxes(script: TZilScript): string {
  const parts = script.parts.map((part) => {
    const title = [part.label, part.time].filter(Boolean).join(" · ");
    const track = (name: string, text: string) => {
      // an import could leave the label inside its own text
      const bare = text.trim().replace(INLINE_TRACK, "");
      const written = paragraphs(bare.charAt(0).toUpperCase() + bare.slice(1));
      return written ? `<h3>${name}</h3>${written}` : "";
    };
    return [
      `<h2 data-id="${escape(part.id)}">${escape(title)}</h2>`,
      paragraphs(part.voice) || "<p></p>",
      track(SCREEN_TITLE, part.screen),
      track(VISUAL_TITLE, part.visual),
    ].join("");
  });
  const questions = script.questions
    .filter((question) => question.text.trim())
    .map((question) => `<li><p data-id="${escape(question.id)}">${escape(question.text)}</p></li>`)
    .join("");
  const boxes = (["copy", "references", "production"] as const).map((box) => {
    const written = paragraphs(script.boxes[box].text);
    return written ? `<h2>${SECTION_TITLES[box]}</h2>${written}` : "";
  });
  return [...parts, questions && `<h2>${SECTION_TITLES.questions}</h2><ul>${questions}</ul>`, ...boxes].join("");
}

/** The client's comments and answers of a review, as comments of the document. */
export function commentsOf(script: TZilScript): TZilScriptComment[] {
  if (script.comments) return script.comments;
  const feedback = script.client_feedback;
  if (!feedback) return [];
  const base = { from: "client" as const, author: "", created_at: "", version: feedback.version, replies: [] };
  return [
    ...feedback.comments.map((comment, at) => ({
      ...base,
      id: `client-${feedback.version}-${at}`,
      text: comment.text,
      quote: comment.quote,
      part_id: comment.part_id,
      resolved: null,
    })),
    ...feedback.answers.map((answer, at) => ({
      ...base,
      id: `answer-${feedback.version}-${at}`,
      text: answer.answer,
      quote: answer.question,
      resolved: null,
    })),
  ];
}

/** Ties a comment to the first place its passage reads, inside its part when it names one. */
function anchor(root: HTMLElement, comment: TZilScriptComment) {
  // a passage over several paragraphs is tied to its longest one
  const quote = comment.quote
    .split("\n")
    .map((line) => line.trim())
    .reduce((longest, line) => (line.length > longest.length ? line : longest), "");
  if (!quote) return;
  let inPart = !comment.part_id || !root.querySelector(`h2[data-id="${CSS.escape(comment.part_id)}"]`);
  const scoped = !inPart;
  for (const block of Array.from(root.children)) {
    if (scoped && block.tagName === "H2") inPart = block.getAttribute("data-id") === comment.part_id;
    if (!inPart) continue;
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
      const at = node.data.indexOf(quote);
      if (at < 0) continue;
      const passage = node.splitText(at);
      passage.splitText(quote.length);
      const span = document.createElement("span");
      span.setAttribute("data-comment-id", comment.id);
      passage.replaceWith(span);
      span.append(passage);
      return;
    }
  }
}

/** The script's document, with every open comment tied to its passage. */
export function documentOf(script: TZilScript): string {
  const { body } = new DOMParser().parseFromString(script.body_html || fromBoxes(script), "text/html");
  for (const comment of commentsOf(script)) {
    if (comment.resolved || body.querySelector(`[data-comment-id="${CSS.escape(comment.id)}"]`)) continue;
    anchor(body, comment);
  }
  return body.innerHTML;
}

/** The lines of a block: a paragraph is one (or more, with line breaks), a list or a table one per row. */
function linesOf(block: Element): { id: string | null; text: string }[] {
  const rows = block.matches("ul, ol, table") ? Array.from(block.querySelectorAll("li, tr")) : [block];
  return rows.flatMap((row) => {
    const copy = row.cloneNode(true) as Element;
    copy.querySelectorAll("ul, ol").forEach((nested) => nested.remove());
    copy.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
    copy.querySelectorAll("td, th").forEach((cell) => cell.append("  "));
    const text = (copy.textContent ?? "").trim();
    return text ? [{ id: row.querySelector("p")?.getAttribute("data-id") ?? row.getAttribute("data-id"), text }] : [];
  });
}

/** What the client reads (parts, questions, boxes) out of the document. */
export function readDocument(html: string, before: TZilScript): Pick<TZilScript, "parts" | "questions" | "boxes"> {
  const { body } = new DOMParser().parseFromString(html, "text/html");
  const parts: TZilScriptPart[] = [];
  const questions: TZilScript["questions"] = [];
  const boxes: Record<TZilScriptBox, string[]> = { copy: [], references: [], production: [] };
  let section: TSection | "part" = "part";
  let track: "voice" | "screen" | "visual" = "voice";
  // a subtitle of their own ("Música"): its name goes with its text
  let named = "";
  const add = (field: "voice" | "screen" | "visual", text: string) => {
    // text before the first title is a script without parts
    if (parts.length === 0) parts.push({ id: "intro", label: "Guion", time: "", voice: "", screen: "", visual: "" });
    const part = parts[parts.length - 1];
    part[field] = [part[field], text].filter(Boolean).join(field === "voice" ? "\n\n" : "\n");
  };

  for (const block of Array.from(body.children)) {
    const text = (block.textContent ?? "").trim();
    if (block.matches("h1, h2")) {
      if (!text) continue;
      const known = SECTION_NAMES[nameOf(text)];
      section = known ?? "part";
      track = "voice";
      named = "";
      if (!known) {
        const time = TIME.exec(text)?.[1]?.trim() ?? "";
        const label = time ? text.replace(TIME, "").trim() : text;
        parts.push({
          id: block.getAttribute("data-id") ?? crypto.randomUUID(),
          label: label || text,
          time: label ? time : "",
          voice: "",
          screen: "",
          visual: "",
        });
      }
      continue;
    }
    if (block.matches("h3, h4, h5, h6") && section === "part") {
      if (!text) continue;
      const known = TRACK_NAMES[nameOf(text)];
      track = known ?? "visual";
      named = known ? "" : text.replace(/:\s*$/, "");
      continue;
    }
    for (const line of linesOf(block)) {
      if (section === "questions") questions.push({ id: line.id ?? crypto.randomUUID(), text: line.text });
      else if (section !== "part") boxes[section].push(line.text);
      else {
        const inline = INLINE_TRACK.exec(line.text);
        if (inline) add(TRACK_NAMES[nameOf(inline[1])], line.text.slice(inline[0].length));
        else {
          add(track, named ? `${named}: ${line.text}` : line.text);
          named = "";
        }
      }
    }
  }
  const box = (kind: TZilScriptBox) => ({ ...before.boxes[kind], text: boxes[kind].join("\n") });
  return {
    parts,
    questions,
    boxes: { copy: box("copy"), references: box("references"), production: box("production") },
  };
}

/** The client's comments nobody took care of yet: what holds the script back. */
export const openClientComments = (script: TZilScript) =>
  commentsOf(script).filter((comment) => comment.from === "client" && !comment.resolved);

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
