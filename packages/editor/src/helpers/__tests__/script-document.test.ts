/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { readTitle, scriptDocument, scriptReader } from "../script-document";
import type { TScriptContent } from "../script-document";

const part = (id: string, label: string, voice = "", extra = {}) => ({
  id,
  label,
  time: "",
  voice,
  screen: "",
  visual: "",
  ...extra,
});
const script = (over: Partial<TScriptContent> = {}): TScriptContent => ({
  parts: [part("p1", "Hook", "Hola")],
  questions: [],
  boxes: {
    copy: { text: "", client_visible: true },
    references: { text: "", client_visible: true },
    production: { text: "", client_visible: true },
  },
  ...over,
});
/** What the client gets out of `html`, for a script that starts from nothing. */
const read = (html: string) => scriptReader(script({ parts: [] }), "")(html);

it("keeps whole a paragraph that was made a title", () => {
  const long = "Una frase larga. ".repeat(20).trim();
  const { parts } = read(`<h2>${long}</h2><p>Sigue</p>`);
  expect(parts).toMatchObject([{ label: "", voice: `${long}\n\nSigue` }]);
});

describe("a script written in boxes", () => {
  const old = script({
    parts: [
      part("p1", "Hook", "Uno\ndos\n\n\ntres", { time: "0:00–0:05", screen: "vencido", visual: "Imagen: iPhone 15" }),
      part("p2", "", "sin rótulo\nImagen: así te ven"),
      part("p3", "Producción", "dice algo"),
      part("p4", "Copy", "- una\n- otra", { time: "al final" }),
      part("p5", "Escena 2-3", "x"),
      part("p6", "Cierre", ""),
    ],
    questions: [{ id: "q1", text: "¿Qué\nmodelos?" }],
    boxes: {
      copy: { text: "a\n\nb", client_visible: true },
      references: { text: "https://a.com/x\n\nver esto", client_visible: true },
      production: { text: "  planos", client_visible: false },
    },
  });
  const html = scriptDocument(old);

  it("comes out the same until someone writes", () => {
    const now = scriptReader(old, html)(html);
    expect(now.parts).toEqual(old.parts);
    expect(now.questions).toEqual(old.questions);
    expect(now.boxes).toEqual({ copy: "a\n\nb", references: "https://a.com/x\n\nver esto", production: "  planos" });
  });

  it("changes only the part that was written", () => {
    const now = scriptReader(old, html)(html.replace("dice algo", "dice otra cosa"));
    expect(now.parts.map((item) => item.id)).toEqual(old.parts.map((item) => item.id));
    expect(now.parts[2]).toEqual({ ...old.parts[2], voice: "dice otra cosa" });
    for (const at of [0, 1, 3, 4, 5]) expect(now.parts[at]).toEqual(old.parts[at]);
  });

  it("keeps the comments' marks out of what the client reads", () => {
    const marked = html.replace("dice algo", 'dice <span data-comment-id="c">algo</span>');
    expect(scriptReader(old, html)(marked).parts).toEqual(old.parts);
  });
});

describe("what is written comes out", () => {
  it.each([
    ["Hook · 0–5 s", "Hook", "0–5 s"],
    ["Hook 0–5 s", "Hook", "0–5 s"],
    ["Hook · 0:00–0:05", "Hook", "0:00–0:05"],
    ["Hook 3s-7s", "Hook", "3s-7s"],
    ["Hook · 0s - 5s", "Hook", "0s - 5s"],
    ["Hook · 0-5 seg.", "Hook", "0-5 seg."],
    ["Cuerpo 5-22", "Cuerpo", "5-22"],
    ["Prueba social (5 a 9 seg)", "Prueba social", "5 a 9 seg"],
    ["Cierre · 1 min", "Cierre", "1 min"],
    ["Hook: 0-5 s", "Hook", "0-5 s"],
    ["Hook 0 al 5 s", "Hook", "0 al 5 s"],
    ["Hook 2", "Hook 2", ""],
    ["Hook (2)", "Hook (2)", ""],
    ["Escena · 2", "Escena · 2", ""],
    ["Escena 2-3", "Escena 2-3", ""],
    ["Atención 24-7", "Atención 24-7", ""],
    ["Temporada 2025-2026", "Temporada 2025-2026", ""],
    ["Los próximos 10 s", "Los próximos 10 s", ""],
    ["Opción A · 2 personas", "Opción A · 2 personas", ""],
    ["Los 5 errores", "Los 5 errores", ""],
  ])("%s", (title, label, time) => {
    expect(readTitle(title)).toEqual({ label, time });
  });

  it("names no title after the insides of JavaScript", () => {
    const { parts } = read("<h2>Constructor</h2><p>Hola</p><h3>constructor</h3><p>grúa</p>");
    expect(parts[0]).toMatchObject({ label: "Constructor", voice: "Hola", visual: "constructor: grúa" });
  });

  it("goes into quotes, lists and tables, and runs nothing together", () => {
    const { parts } = read(
      "<h2>Hook</h2><blockquote><p>uno</p><ul><li><p>dos</p><p>tres</p></li></ul></blockquote>" +
        "<table><tbody><tr><td><p>a</p><p>b</p></td><td><p>c</p></td></tr></tbody></table>"
    );
    expect(parts[0].voice).toBe("uno\ndos\ntres\n\na b · c");
  });

  it("keeps a subtitle that has no text of its own", () => {
    const { parts } = read(
      "<h2>Hook</h2><h3>Música alegre</h3><h3>En pantalla: 50% OFF</h3><h3>Voz en off</h3><p>Hola</p>"
    );
    expect(parts[0]).toMatchObject({ visual: "Música alegre", screen: "50% OFF", voice: "Hola" });
  });

  it("says the same read twice", () => {
    const html =
      "<h2>Hook</h2><p>a</p><h2>Preguntas para el cliente</h2><table><tbody><tr><td><p>¿Sí?</p></td></tr></tbody></table>";
    expect(read(html)).toEqual(read(html));
  });

  it("says where a link goes", () => {
    const { boxes, parts } = read(
      '<h2>Hook</h2><p>mirá <a href="https://x.com/a">esto</a> y <a href="https://y.com">y.com</a></p>' +
        '<h2>Referencias</h2><p><a href="https://v.com/1">este video</a></p><p><a href="https://v.com/2">https://v.com/2</a></p>'
    );
    expect(parts[0].voice).toBe("mirá esto (https://x.com/a) y y.com");
    expect(boxes.references).toBe("este video\nhttps://v.com/1\nhttps://v.com/2");
  });

  it("knows its sections however they were typed", () => {
    const { boxes, questions, parts } = read(
      "<p>Suelto</p><h2>texto&nbsp;del  posteo:</h2><p>Copy</p><h1>PRODUCCIÓN</h1><p>Luz</p><h2>Para confirmar</h2><ul><li><p>¿Sí?</p></li></ul>"
    );
    expect(boxes).toEqual({ copy: "Copy", references: "", production: "Luz" });
    expect(questions.map((question) => question.text)).toEqual(["¿Sí?"]);
    expect(parts).toMatchObject([{ label: "Guion", voice: "Suelto" }]);
  });
});
