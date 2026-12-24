/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * A video script as a document and back. The team writes freely: a title ("Hook · 0–5 s") starts a part,
 * a subtitle ("En pantalla", "Imagen") says what the text under it is, everything else is what is said.
 * The client still reads parts, questions and boxes, so they are read from the document on each change:
 * whatever is written has to come out somewhere.
 */

type TPart = { id: string; label: string; time: string; voice: string; screen: string; visual: string };
type TBoxes = Record<"copy" | "references" | "production", { text: string; client_visible: boolean }>;
export type TScriptContent = { parts: TPart[]; questions: { id: string; text: string }[]; boxes: TBoxes };

/** The titles the document gives a meaning to; any other title is a part of the script. */
export const SCRIPT_TITLES = {
  questions: "Para confirmar con el cliente",
  copy: "Texto del posteo",
  references: "Referencias",
  production: "Producción",
  voice: "Voz",
  screen: "En pantalla",
  visual: "Imagen",
} as const;

type TBox = keyof TBoxes;
type TSection = TBox | "questions";
type TTrack = "voice" | "screen" | "visual";
const BOXES = ["copy", "references", "production"] as const;

const SECTIONS = new Map<string, TSection>([
  ["para confirmar con el cliente", "questions"],
  ["para confirmar", "questions"],
  ["preguntas para el cliente", "questions"],
  ["texto del posteo", "copy"],
  ["copy", "copy"],
  ["referencias", "references"],
  ["produccion", "production"],
]);
const TRACKS = new Map<string, TTrack>([
  ["en pantalla", "screen"],
  ["texto en pantalla", "screen"],
  ["imagen", "visual"],
  ["visual", "visual"],
  ["lo que se ve", "visual"],
  ["voz", "voice"],
  ["voz en off", "voice"],
  ["locucion", "voice"],
  ["lo que se dice", "voice"],
]);
/** "En pantalla: …" written in one line, without the subtitle. */
const INLINE_TRACK = /^(en pantalla|texto en pantalla|imagen|visual)\s*:\s*/i;

const UNIT = String.raw`(?:segundos|segs|seg|s|minutos?|min|"|'')\.?`;
const MOMENT = String.raw`\d{1,3}(?::\d{2})?`;
/** "5 s", "0:05", "0–5", "3s-7s", "22 a 30 seg". */
const SPAN = String.raw`${MOMENT}\s*(?:${UNIT})?(?:\s*(?:[-–—]|al?|hasta)\s*${MOMENT}\s*(?:${UNIT})?)?`;
/** After a "·" or in brackets, any of them is the time; a number alone is not ("Escena · 2"). */
const SET_APART = new RegExp(
  String.raw`^(.*?)\s*(?:·\s*(?!\d+\s*$)(${SPAN})|\(\s*(?!\d+\s*\))(${SPAN})\s*\))\s*$`,
  "i"
);
/** Loose at the end, only a stretch that says it is one ("5-22 s", "0:00-0:05")... */
const LOOSE = new RegExp(
  String.raw`^(.*?)\s+(${MOMENT}\s*(?:${UNIT})?\s*(?:[-–—]|al?|hasta)\s*${MOMENT}\s*${UNIT}|\d{1,2}:\d{2}\s*(?:[-–—]|al?|hasta)\s*\d{1,2}:\d{2})\s*$`,
  "i"
);
/** ...or any, after the names parts always have ("Cuerpo 5-22", never "Escena 2-3" nor "Hook 2"). */
const USUAL = new RegExp(
  String.raw`^(hook|gancho|cuerpo|desarrollo|cierre|cta|llamado|intro)\s*:?\s+(${MOMENT}\s*(?:${UNIT}|(?:${UNIT})?\s*(?:[-–—]|al?|hasta)\s*${MOMENT}\s*(?:${UNIT})?))\s*$`,
  "i"
);

const squash = (text: string) => text.replace(/\s+/g, " ").trim();
const nameOf = (title: string) =>
  squash(title.normalize("NFD").replace(/[\u0300-\u036f]/g, ""))
    .replace(/\s*[:.]$/, "")
    .toLowerCase();

/** The section a title opens after the script itself (questions, copy…); null: a part of it. */
export const closingSection = (title: string) => SECTIONS.get(nameOf(title)) ?? null;

/** A part's title as its name and its time. */
export function readTitle(title: string): { label: string; time: string } {
  const text = squash(title);
  const found = SET_APART.exec(text) ?? USUAL.exec(text) ?? LOOSE.exec(text);
  const time = (found?.[2] ?? found?.[3] ?? "").trim();
  const label = (found?.[1] ?? "").replace(/\s*:\s*$/, "").trim();
  return label && time ? { label, time } : { label: text, time: "" };
}

/** The longest name a part can have: past it, a title is a paragraph that was given that format. */
const LONGEST_NAME = 255;

const escape = (text: string) =>
  text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** What is said: a paragraph per blank line, and its line breaks as they are. */
const speech = (text: string) =>
  text
    .split(/\n\s*\n/)
    .filter((paragraph) => paragraph.trim())
    .map((paragraph) => `<p>${escape(paragraph.trim()).replace(/\n/g, "<br>")}</p>`)
    .join("");
/** Everything else goes a paragraph per line. */
const lines = (text: string) =>
  text
    .split("\n")
    .filter((line) => line.trim())
    .map((line) => `<p>${escape(line.trim())}</p>`)
    .join("");

/** The document of a script that was written in boxes. */
export function scriptDocument(script: TScriptContent): string {
  const track = (name: string, text: string) => {
    // an import could leave the label inside its own text
    const written = lines(text.trim().replace(INLINE_TRACK, ""));
    return written ? `<h3>${name}</h3>${written}` : "";
  };
  const parts = script.parts.map((part) =>
    [
      `<h2 data-id="${escape(part.id)}">${escape([part.label, part.time].filter(Boolean).join(" · "))}</h2>`,
      speech(part.voice) || "<p></p>",
      track(SCRIPT_TITLES.screen, part.screen),
      track(SCRIPT_TITLES.visual, part.visual),
    ].join("")
  );
  const questions = script.questions
    .filter((question) => question.text.trim())
    .map((question) => `<li><p data-id="${escape(question.id)}">${escape(question.text)}</p></li>`)
    .join("");
  const boxes = BOXES.map((box) => {
    const written = lines(script.boxes[box].text);
    return written ? `<h2>${SCRIPT_TITLES[box]}</h2>${written}` : "";
  });
  return [...parts, questions && `<h2>${SCRIPT_TITLES.questions}</h2><ul>${questions}</ul>`, ...boxes].join("");
}

const BLOCK = "p,h1,h2,h3,h4,h5,h6,ul,ol,li,blockquote,div,pre,table,thead,tbody,tr,td,th,hr,label,input";

/** The text of a run of words: line breaks, and where a link goes when its words don't say it. */
function inline(nodes: Node[]): string {
  return nodes
    .map((node) => {
      if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? "";
      if (!(node instanceof Element)) return "";
      if (node.tagName === "BR") return "\n";
      const text = inline(Array.from(node.childNodes));
      const href = node.tagName === "A" ? (node.getAttribute("href") ?? "") : "";
      const says = (value: string) =>
        value
          .trim()
          .replace(/^(https?:\/\/|mailto:|tel:)/i, "")
          .replace(/\/$/, "");
      return href && says(text) !== says(href) ? `${text} (${href})` : text;
    })
    .join("");
}

/** Every line inside a block, however deep: nothing written is left out, and no two blocks run together. */
function linesOf(block: Element): { id: string | null; text: string }[] {
  if (block.matches("tr")) {
    const cells = Array.from(block.children, (cell) =>
      linesOf(cell)
        .map((line) => line.text)
        .join(" ")
    );
    const text = cells.filter(Boolean).join(" · ");
    return text ? [{ id: block.querySelector("[data-id]")?.getAttribute("data-id") ?? null, text }] : [];
  }
  const found: { id: string | null; text: string }[] = [];
  let run: Node[] = [];
  const flush = () => {
    const text = inline(run)
      .split("\n")
      .map((line) => line.trim())
      .join("\n")
      .trim();
    if (text) found.push({ id: block.getAttribute("data-id"), text });
    run = [];
  };
  for (const child of Array.from(block.childNodes)) {
    if (child instanceof Element && (child.matches(BLOCK) || child.querySelector(BLOCK))) {
      flush();
      found.push(...linesOf(child));
    } else run.push(child);
  }
  flush();
  return found;
}

/** What the document says, by itself. `was`: the script it was made from. */
function read(
  html: string,
  was: TScriptContent
): { parts: TPart[]; questions: TScriptContent["questions"]; boxes: Record<TBox, string> } {
  const { body } = new DOMParser().parseFromString(html, "text/html");
  const parts: TPart[] = [];
  const questions: TScriptContent["questions"] = [];
  const boxes: Record<TBox, string[]> = { copy: [], references: [], production: [] };
  let section: TSection | null = null;
  let track: TTrack = "voice";
  // a subtitle of their own ("Música"): its name goes with its text, or alone when it has none
  let named = "";
  const add = (field: TTrack, text: string) => {
    // text before the first title is a script without parts
    if (parts.length === 0) parts.push({ id: "intro", label: "Guion", time: "", voice: "", screen: "", visual: "" });
    const part = parts[parts.length - 1];
    part[field] = [part[field], text].filter(Boolean).join(field === "voice" ? "\n\n" : "\n");
  };
  const say = (text: string) => {
    const label = INLINE_TRACK.exec(text);
    const rest = label ? text.slice(label[0].length) : "";
    if (label && rest) add(TRACKS.get(nameOf(label[1])) ?? track, rest);
    else {
      add(track, named ? `${named}: ${text}` : text);
      named = "";
    }
  };
  const closeName = () => {
    if (named) add("visual", named);
    named = "";
  };

  for (const block of Array.from(body.children)) {
    const text = linesOf(block)
      .map((line) => line.text)
      .join(" ");
    if (block.matches("h1, h2")) {
      closeName();
      const id = block.getAttribute("data-id");
      const own = was.parts.find((part) => part.id === id);
      // a part that has always been called "Copy" is still a part
      const known = own && nameOf(own.label) === nameOf(text) ? undefined : SECTIONS.get(nameOf(text));
      section = known ?? null;
      track = "voice";
      if (!known) {
        const { label, time } = readTitle(text);
        const long = label.length > LONGEST_NAME;
        parts.push({
          // read twice, the same document says the same
          id: id ?? `part-${parts.length + 1}`,
          label: long ? "" : label,
          time,
          voice: long ? label : "",
          screen: "",
          visual: "",
        });
      }
      continue;
    }
    if (block.matches("h3, h4, h5, h6") && !section) {
      if (!text) continue;
      closeName();
      const known = TRACKS.get(nameOf(text));
      const label = known ? null : INLINE_TRACK.exec(text);
      track = known ?? (label && TRACKS.get(nameOf(label[1]))) ?? "visual";
      if (label && text.length > label[0].length) add(track, text.slice(label[0].length));
      else if (!known) named = text.replace(/\s*:\s*$/, "");
      continue;
    }
    const found = linesOf(block);
    if (section === "questions")
      for (const line of found) questions.push({ id: line.id ?? `question-${questions.length + 1}`, text: line.text });
    else if (section) boxes[section].push(...found.map((line) => line.text));
    else if (track === "voice" && found.length > 1) say(found.map((line) => line.text).join("\n"));
    else for (const line of found) say(line.text);
  }
  closeName();
  return {
    // a title still without a name nor text is one about to be written
    parts: parts.filter((part) => part.label || part.time || part.voice || part.screen || part.visual),
    questions,
    boxes: {
      copy: boxes.copy.join("\n"),
      // one link per line, also those written over other words
      references: boxes.references.join("\n").replace(/ \((https?:\/\/[^\s)]+)\)/g, "\n$1"),
      production: boxes.production.join("\n"),
    },
  };
}

const alike = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other);

/**
 * Reads what the client gets out of the document of `script`, opened as `html`. What the team didn't touch
 * comes out exactly as it was, down to its line breaks: the client sees as changed only what changed.
 */
export function scriptReader(
  script: TScriptContent,
  html: string
): (now: string) => {
  parts: TPart[];
  questions: TScriptContent["questions"];
  boxes: Record<TBox, string>;
} {
  const opened = read(html, script);
  return (now) => {
    const found = read(now, script);
    return {
      parts: alike(found.parts, opened.parts)
        ? script.parts
        : found.parts.map((part) => {
            const was = opened.parts.find((item) => item.id === part.id);
            const original = script.parts.find((item) => item.id === part.id);
            if (!was || !original) return part;
            const same = (field: keyof TPart) => (part[field] === was[field] ? original[field] : part[field]);
            const title = part.label === was.label && part.time === was.time;
            return {
              id: part.id,
              label: title ? original.label : part.label,
              time: title ? original.time : part.time,
              voice: same("voice"),
              screen: same("screen"),
              visual: same("visual"),
            };
          }),
      questions: alike(
        found.questions.map((question) => question.text),
        opened.questions.map((question) => question.text)
      )
        ? script.questions
        : found.questions,
      boxes: {
        copy: found.boxes.copy === opened.boxes.copy ? script.boxes.copy.text : found.boxes.copy,
        references:
          found.boxes.references === opened.boxes.references ? script.boxes.references.text : found.boxes.references,
        production:
          found.boxes.production === opened.boxes.production ? script.boxes.production.text : found.boxes.production,
      },
    };
  };
}
