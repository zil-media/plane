/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor } from "@tiptap/core";
import { Slice } from "@tiptap/pm/model";
import { StarterKit } from "@tiptap/starter-kit";
import { afterEach, describe, expect, it } from "vitest";
import { commonEnds } from "../take-text";
import { createTextComments, samePassage } from "../text-comments";
import type { TTextComments } from "../text-comments";
import { UniqueID } from "../unique-id/extension";

let editor: Editor;
let comments: TTextComments;
let updates = 0;
const open = async (content: string) => {
  updates = 0;
  comments = createTextComments({ onPick: () => {}, onUpdate: () => {} });
  editor = new Editor({
    element: document.createElement("div"),
    content,
    extensions: [StarterKit, UniqueID.configure({ provider: undefined }), comments.extension],
  });
  await new Promise((done) => setTimeout(done, 5));
  editor.on("update", () => (updates += 1));
};
/** The position of the first place `text` reads, or right after it. */
const at = (text: string, after = false) => {
  let found = -1;
  editor.state.doc.descendants((node, pos) => {
    const index = node.isText ? (node.text ?? "").indexOf(text) : -1;
    if (found < 0 && index >= 0) found = pos + index + (after ? text.length : 0);
  });
  return found;
};
const select = (from: string, to = from) => editor.commands.setTextSelection({ from: at(from), to: at(to, true) });
const type = (text: string) => {
  // the way typing gets in: a character at a time over the selection
  for (const letter of text) editor.view.dispatch(editor.state.tr.insertText(letter));
};

afterEach(() => editor.destroy());

describe("a commented passage", () => {
  it("is still that passage when it is typed over, whole or in part", async () => {
    await open("<p>uno dos tres cuatro</p>");
    select("dos tres");
    comments.add("c");
    select("dos tres");
    type("nuevo");
    expect(comments.textOf("c")).toBe("nuevo");
    select("evo");
    type("do");
    expect(comments.textOf("c")).toBe("nudo");
  });

  it("is still that passage when it is deleted and written again", async () => {
    await open("<p>uno dos tres</p>");
    select("dos");
    comments.add("c");
    select("dos");
    editor.commands.deleteSelection();
    expect(comments.textOf("c")).toBeNull();
    type("2 y medio");
    expect(comments.textOf("c")).toBe("2 y medio");
  });

  it("doesn't take what is written after it, nor the next paragraph", async () => {
    await open("<p>uno dos</p>");
    select("dos");
    comments.add("c");
    editor.commands.setTextSelection(at("dos", true));
    type(" tres");
    editor.commands.splitBlock();
    type("cuatro");
    expect(comments.textOf("c")).toBe("dos");
  });

  it("stops being written once the cursor goes elsewhere", async () => {
    await open("<p>uno dos</p>");
    select("dos");
    comments.add("c");
    select("dos");
    type("2");
    editor.commands.setTextSelection(1);
    editor.commands.setTextSelection(at("2", true));
    type(" más");
    expect(comments.textOf("c")).toBe("2");
  });

  it("keeps its comment through undo", async () => {
    await open("<p>uno dos</p>");
    editor.commands.setTextSelection(at("dos", true));
    type("x");
    select("uno");
    comments.add("c");
    editor.commands.undo();
    expect(editor.getText()).toBe("uno dos");
    expect(comments.textOf("c")).toBe("uno");
  });
});

const where = (id: string) =>
  [...editor.view.dom.querySelectorAll(`[data-comment-id="${id}"]`)].map((element) => element.textContent).join("|");

describe("what isn't writing it again", () => {
  it("undoing gives back the passage as it was", async () => {
    await open("<p>uno dos tres</p>");
    for (const word of ["uno", "dos"]) {
      select(word);
      comments.add(word);
    }
    select("s tres");
    editor.commands.deleteSelection();
    editor.commands.undo();
    select("uno dos tres");
    editor.commands.deleteSelection();
    editor.commands.undo();
    expect(editor.getText()).toBe("uno dos tres");
    expect([where("uno"), where("dos")]).toEqual(["uno", "dos"]);
  });

  it("cutting it with what is around and pasting it back keeps it as it was", async () => {
    await open("<p>uno dos tres</p><p>fin</p>");
    select("dos");
    comments.add("c");
    select("uno dos tres");
    const slice = editor.state.selection.content();
    editor.view.dispatch(editor.state.tr.deleteSelection());
    editor.view.dispatch(editor.state.tr.replaceSelection(slice));
    expect(where("c")).toBe("dos");
  });

  it("a block that is cut and pasted somewhere else is the same block", async () => {
    await open('<h2 data-id="a">Hook</h2><p data-id="b">uno</p><h2 data-id="c">Cierre</h2><p data-id="d">fin</p>');
    const ids = () => {
      const found: Record<string, string> = {};
      editor.state.doc.forEach((node) => (found[node.textContent] = node.attrs.id));
      return found;
    };
    cutAndPaste("Hook", "uno");
    expect(ids()).toMatchObject({ Hook: "a", uno: "b", Cierre: "c", fin: "d" });
    // two that say the same are still two
    await open(
      '<h2 data-id="a">Escena</h2><p data-id="x">1</p><h2 data-id="b">Escena</h2><p data-id="y">2</p><p>fin</p>'
    );
    cutAndPaste("Escena", "2");
    const order: string[] = [];
    editor.state.doc.forEach((node) => node.textContent && order.push(`${node.textContent}:${node.attrs.id}`));
    expect(order.slice(-4)).toEqual(["Escena:a", "1:x", "Escena:b", "2:y"]);
  });

  const cutAndPaste = (from: string, to: string) => {
    select(from, to);
    const slice = editor.state.selection.content();
    for (const { props } of editor.state.plugins)
      (props.handleDOMEvents?.cut as ((view: unknown) => void) | undefined)?.(editor.view);
    editor.view.dispatch(editor.state.tr.deleteSelection());
    const pasted = Slice.fromJSON(
      editor.schema,
      JSON.parse(JSON.stringify(slice).replace(/"id":"[^"]*"/g, '"id":null'))
    );
    const end = editor.state.doc.content.size;
    editor.view.dispatch(editor.state.tr.replaceRange(end, end, pasted).setMeta("paste", true));
  };

  it("a whole part pasted on the title of another doesn't join it", async () => {
    await open('<h2 data-id="a">Hook</h2><p data-id="b">uno</p><h2 data-id="c">Cierre</h2><p data-id="d">fin</p>');
    const part = () =>
      editor.schema.nodeFromJSON({
        type: "doc",
        content: [
          { type: "heading", attrs: { level: 2 }, content: [{ type: "text", text: "Nuevo" }] },
          { type: "paragraph", content: [{ type: "text", text: "dice" }] },
        ],
      }).content;
    const pasteHere = () =>
      editor.state.plugins.some(({ props }) =>
        props.handlePaste?.call({} as never, editor.view, {} as never, new Slice(part(), 1, 1))
      );
    const paste = (pos: number) => {
      editor.commands.setTextSelection(pos);
      pasteHere();
    };
    paste(at("Hook"));
    paste(at("uno", true));
    expect(editor.getText({ blockSeparator: "|" })).toBe("Nuevo|dice|Hook|uno|Nuevo|dice|Cierre|fin");
    // over a line, only the line goes
    await open("<h2>A</h2><p>uno</p><p>dos</p><h2>B</h2><p>tres</p>");
    select("uno");
    pasteHere();
    expect(editor.getText({ blockSeparator: "|" })).toBe("A|dos|Nuevo|dice|B|tres");
    await open("<h2>Nuevo</h2><p>dice</p><h2>Hook</h2><p>uno</p><h2>Nuevo</h2><p>dice</p><h2>Cierre</h2><p>fin</p>");
    // at the end of a title it doesn't take what that title has under it
    paste(at("Cierre", true));
    expect(editor.getText({ blockSeparator: "|" })).toBe("Nuevo|dice|Hook|uno|Nuevo|dice|Cierre|fin|Nuevo|dice");
  });

  it("moving it takes its comment along", async () => {
    await open("<p>uno dos tres</p><p>fin</p>");
    select("dos");
    comments.add("c");
    select("dos");
    const slice = editor.state.selection.content();
    const tr = editor.state.tr.deleteSelection();
    editor.view.dispatch(tr.replaceRange(tr.mapping.map(at("fin", true)), tr.mapping.map(at("fin", true)), slice));
    expect(editor.getText({ blockSeparator: "|" })).toBe("uno  tres|findos");
    expect(where("c")).toBe("dos");
  });

  it("rewriting one paragraph of a passage keeps the others", async () => {
    await open("<p>uno</p><p>dos</p>");
    editor.commands.selectAll();
    comments.add("c");
    select("dos");
    type("nuevo");
    expect(comments.textOf("c")).toBe("uno\nnuevo");
  });

  it("code takes no comment", async () => {
    await open("<pre><code>uno</code></pre>");
    select("uno");
    expect(comments.add("c")).toBe(false);
  });
});

describe("tying a comment to where its passage reads", () => {
  it("finds it across formatting, line breaks and blocks, without counting as an edit", async () => {
    await open("<h2>Hook</h2><p>uno <strong>dos</strong><br>tres</p><p>cuatro</p>");
    expect(comments.tie("a", { quote: "uno dos tres" })).toBe(true);
    expect(comments.tie("b", { quote: "tres\n\ncuatro" })).toBe(true);
    expect(comments.textOf("a")).toBe("uno dos\ntres");
    expect(comments.textOf("b")).toBe("tres\ncuatro");
    expect(updates).toBe(0);
  });

  it("goes to its own block and turn, then its section", async () => {
    await open('<h2 data-id="h1">A</h2><p data-id="p1">sol sol</p><h2 data-id="h2">B</h2><p data-id="p2">sol sol</p>');
    comments.tie("a", { quote: "sol", block: "p2", nth: 1 });
    comments.tie("b", { quote: "sol", section: "h2" });
    const [first, second] = editor.view.dom.querySelectorAll('[data-id="p2"] [data-comment-id]');
    expect(first.getAttribute("data-comment-id")).toBe("b");
    expect(second.getAttribute("data-comment-id")).toBe("a");
    expect(editor.view.dom.querySelectorAll('[data-id="p1"] [data-comment-id]')).toHaveLength(0);
  });

  it("never marks the same words somewhere else", async () => {
    await open(
      '<h2 data-id="h1">Hook</h2><p>otra cosa</p><h2 data-id="h2">Cierre</h2><p>Comprá ahora, Cierre en la cueva que va</p>'
    );
    expect(comments.tie("a", { quote: "Comprá ahora", section: "h1" })).toBe(false);
    expect(comments.tie("b", { quote: "Importante: otra cosa", section: "h1" })).toBe(false);
    comments.tie("c", { quote: "Cierre", section: "h2" });
    expect(editor.view.dom.querySelector('h2 [data-comment-id="c"]')).toBeNull();
    comments.tie("d", { quote: "va", section: "h2" });
    const marked = editor.view.dom.querySelector('[data-comment-id="d"]');
    expect(marked?.previousSibling?.textContent?.endsWith("que ")).toBe(true);
  });

  it("ties the time the client meant, and what they read with labels or a link's address", async () => {
    await open(
      '<h2 data-id="h1">Hook</h2><p>firma, firma y firma. Mirá <strong>este link</strong> ya</p><h3>Música</h3><p>Tranquila</p>'
    );
    comments.tie("a", { quote: "firma", section: "h1", nth: 2 });
    const marked = editor.view.dom.querySelector('[data-comment-id="a"]');
    expect(marked?.previousSibling?.textContent).toBe("firma, firma y ");
    comments.tie("b", { quote: "este link (https://a.com/x) ya", section: "h1" });
    expect(comments.textOf("b")).toBe("este link ya");
    comments.tie("c", { quote: "link (https://a.com/x) ya\nMúsica: Tranquila", section: "h1" });
    expect(comments.textOf("c")).toBe("link ya\nMúsica\nTranquila");
    expect(comments.tie("d", { quote: "tran, qui", section: "h1" })).toBe(false);
    // the portal calls it by the kind of text it is
    comments.tie("e", {
      quote: "firma, firma y firma. Mirá este link (https://a.com/x) ya\nImagen: Tranquila",
      section: "h1",
    });
    expect(comments.textOf("e")).toBe("firma, firma y firma. Mirá este link ya\nTranquila");
  });

  it("finds what the client said of the post's copy in its section", async () => {
    await open('<h2 data-id="h1">Hook</h2><p>Seguinos hoy</p><h2 data-id="h2">Texto del posteo</h2><p>Seguinos</p>');
    comments.tie("a", { quote: "Seguinos", section: "copy" });
    expect(editor.view.dom.querySelector('[data-comment-id="a"]')?.parentElement?.textContent).toBe("Seguinos");
  });

  it("reads past the portal's label, and says when the passage isn't there", async () => {
    await open("<h2>Hook</h2><h3>En pantalla</h3><p>VENCIDO</p>");
    expect(comments.tie("a", { quote: "En pantalla: VENCIDO" })).toBe(true);
    expect(comments.textOf("a")).toBe("VENCIDO");
    expect(comments.tie("b", { quote: "otra cosa" })).toBe(false);
  });

  it("says where the selected passage is, so it can be tied again", async () => {
    await open('<p data-id="p1">sol y sol</p>');
    const second = at("sol y sol", true);
    editor.commands.setTextSelection({ from: second - 3, to: second });
    editor.view.coordsAtPos = () => ({ top: 0, bottom: 0, left: 0, right: 0 });
    expect(comments.selection()).toMatchObject({ quote: "sol", block: "p1", nth: 1 });
  });
});

describe("whether a passage changed", () => {
  it("doesn't mind what the client's page adds", () => {
    expect(samePassage("Hola a todos\nEn pantalla\nFIRMÁ YA", "Hola a todos\nEn pantalla: FIRMÁ YA")).toBe(true);
    expect(samePassage("Hola\nTranquila", "Hola\nImagen: Tranquila")).toBe(true);
    expect(samePassage("nuestros precios hoy", "nuestros precios (https://a.com/x) hoy")).toBe(true);
  });
  it("sees a comma and a word", () => {
    expect(samePassage("Hola, a todos", "Hola a todos")).toBe(false);
    expect(samePassage("Abrimos: ya?", "Abrimos: ya!")).toBe(false);
    expect(samePassage("Hola\nFIRMÁ HOY", "Hola\nEn pantalla: FIRMÁ YA")).toBe(false);
  });
});

describe("inserting", () => {
  it("leaves what is already written under its own title", async () => {
    await open("<h2>A</h2><p>uno</p><p>dos</p><h2>B</h2><p>tres</p>");
    editor.commands.setTextSelection(at("uno", true));
    comments.insertBlocks("<h3>En pantalla</h3><p></p>", "block");
    expect(editor.getText({ blockSeparator: "|" })).toBe("A|uno|dos|En pantalla||B|tres");
  });

  it("stays in the script when the cursor is in the questions or the copy", async () => {
    await open("<h2>A</h2><p>uno</p><h2>Texto del posteo</h2><p>dos</p><h2>Referencias</h2><p>tres</p>");
    editor.commands.setTextSelection(at("tres", true));
    comments.insertBlocks("<h3>Imagen</h3><p></p>", "block");
    expect(editor.getText({ blockSeparator: "|" })).toBe("A|uno|Imagen||Texto del posteo|dos|Referencias|tres");
    await open("<h2>Copy</h2><p>dos</p>");
    comments.insertBlocks("<h3>Imagen</h3><p></p>", "block");
    type("x");
    expect(editor.getText({ blockSeparator: "|" })).toBe("Imagen|x|Copy|dos");
  });

  it("goes to a section that is already there instead of adding it again", async () => {
    await open("<h2>Referencias</h2><p>uno</p><h2>B</h2><p>tres</p>");
    comments.insertBlocks("<h2>Referencias</h2><p></p>", "end");
    type(" dos");
    expect(editor.getText({ blockSeparator: "|" })).toBe("Referencias|uno dos|B|tres");
  });
});

describe("accepting what would read there", () => {
  const accept = async (html: string, from: string, to: string, text: string) => {
    await open(html);
    select(from, to);
    comments.add("c");
    expect(comments.replace("c", text)).toBe(true);
    expect(comments.textOf("c")).toBe(text);
    return editor.getHTML().replace(/<\/?span[^>]*>| data-id="[^"]*"/g, "");
  };

  it("changes only the words that change: the others keep how they look", async () => {
    expect(
      await accept("<p><strong>Tu momento</strong> beauty o de relax</p>", "Tu", "relax", "Tu momento de relax")
    ).toBe("<p><strong>Tu momento</strong> de relax</p>");
    expect(
      await accept("<p>Luz cálida y <strong>sin cables</strong>.</p>", "Luz", ".", "Luz tenue y sin cables.")
    ).toBe("<p>Luz tenue y <strong>sin cables</strong>.</p>");
  });

  it("writes it all, adds at the end or takes out, and the same text is nothing", async () => {
    expect(await accept("<p>uno dos tres</p>", "dos", "dos", "2")).toBe("<p>uno 2 tres</p>");
    expect(await accept("<p>uno dos</p>", "uno", "dos", "uno dos tres")).toBe("<p>uno dos tres</p>");
    expect(await accept("<p>uno dos tres</p>", "uno", "tres", "uno tres")).toBe("<p>uno tres</p>");
    expect(await accept("<p>uno dos</p>", "uno", "dos", "uno dos")).toBe("<p>uno dos</p>");
  });

  it("never splits an emoji", () => {
    expect(commonEnds("a😀b", "a😁b")).toEqual([1, 1]);
    expect(commonEnds("aa", "aaa")).toEqual([2, 0]);
  });
});

describe("another person's text coming in", () => {
  /** The text with the cursor ("|") or the selection ("[…]") in it. */
  const shown = () => {
    const { from, to } = editor.state.selection;
    const blocks: string[] = [];
    editor.state.doc.descendants((node, pos) => {
      if (!node.isTextblock) return;
      const places = [from, to].map((place) => place - pos - 1);
      let text = node.textContent;
      const inside = (place: number) => place >= 0 && place <= node.content.size;
      if (from === to) {
        if (inside(places[0])) text = `${text.slice(0, places[0])}|${text.slice(places[0])}`;
      } else {
        if (inside(places[1])) text = `${text.slice(0, places[1])}]${text.slice(places[1])}`;
        if (inside(places[0])) text = `${text.slice(0, places[0])}[${text.slice(places[0])}`;
      }
      blocks.push(text);
    });
    return blocks.join(" / ");
  };
  const after = (text: string) => editor.commands.setTextSelection(at(text, true));
  const TWO = '<p data-id="a">Con luz cálida. Pesa poco.</p><p data-id="b">Cierre final</p>';

  it("leaves the cursor after the same letter, whatever changed around it", async () => {
    for (const [theirs, wanted] of [
      [
        '<p data-id="a">Con una luz cálida. Pesa poco.</p><p data-id="b">Cierre final</p>',
        "Con una luz cálida. Pesa poco.| / Cierre final",
      ],
      [
        '<p data-id="a">Con luz cálida. Pesa poco.</p><p data-id="b">Otro cierre</p>',
        "Con luz cálida. Pesa poco.| / Otro cierre",
      ],
      [
        '<p data-id="n">Nuevo arranque</p><p data-id="a">Con luz cálida. Pesa poco.</p><p data-id="b">Fin</p>',
        "Nuevo arranque / Con luz cálida. Pesa poco.| / Fin",
      ],
      [
        '<p data-id="a">Con luz cálida.</p><p data-id="c">Pesa poco.</p><p data-id="b">Cierre final</p>',
        "Con luz cálida. / Pesa poco.| / Cierre final",
      ],
      ['<p data-id="b">Cierre final</p>', "|Cierre final"],
    ]) {
      await open(TWO);
      after("Pesa poco.");
      expect(comments.take(theirs)).toBe(true);
      expect(shown()).toBe(wanted);
    }
  });

  it("stays in the paragraph the other person is on, whatever they do to it", async () => {
    const HERE =
      '<h2 data-id="t">Hook</h2><p data-id="a">La carpa se arma sola en dos minutos.</p><p data-id="b">Fin.</p>';
    const TITLE = '<h2 data-id="t">Hook</h2>';
    const END = '<p data-id="b">Fin.</p>';
    for (const [theirs, cursor, chosen] of [
      // a line over it, with the id of the one that was there
      [
        '<p data-id="a">Mirá esto.</p><p data-id="n">La carpa se arma sola en dos minutos.</p>',
        "Mirá esto. / La carpa se arma sola| en dos minutos.",
        "Mirá esto. / La carpa se arma sola en [dos minutos].",
      ],
      // two words, one on each side
      [
        '<p data-id="a">La tienda se arma sola en dos pasos.</p>',
        "La tienda se arma sola| en dos pasos.",
        "La tienda se arma sola en [dos pasos].",
      ],
      // made two, before and after it
      [
        '<p data-id="a">La carpa</p><p data-id="n">se arma sola en dos minutos.</p>',
        "La carpa / se arma sola| en dos minutos.",
        "La carpa / se arma sola en [dos minutos].",
      ],
      [
        '<p data-id="a">La carpa se arma sola en</p><p data-id="n">dos minutos.</p>',
        "La carpa se arma sola| en / dos minutos.",
        "La carpa se arma sola en / [dos minutos].",
      ],
      // its format
      [
        '<p data-id="a"><strong>La carpa se arma sola en dos minutos.</strong></p>',
        "La carpa se arma sola| en dos minutos.",
        "La carpa se arma sola en [dos minutos].",
      ],
      [
        '<h3 data-id="a">La carpa se arma sola en dos minutos.</h3>',
        "La carpa se arma sola| en dos minutos.",
        "La carpa se arma sola en [dos minutos].",
      ],
      [
        '<ul><li><p data-id="a">La carpa se arma sola en dos minutos.</p></li></ul>',
        "La carpa se arma sola| en dos minutos.",
        "La carpa se arma sola en [dos minutos].",
      ],
    ]) {
      await open(HERE);
      after("sola");
      comments.take(TITLE + theirs + END);
      expect(shown()).toBe(`Hook / ${cursor} / Fin.`);
      editor.destroy();
      await open(HERE);
      select("dos minutos");
      comments.take(TITLE + theirs + END);
      expect(shown()).toBe(`Hook / ${chosen} / Fin.`);
    }
    // joined with the one over it
    await open(HERE);
    after("sola");
    comments.take('<h2 data-id="t">HookLa carpa se arma sola en dos minutos.</h2><p data-id="b">Fin.</p>');
    expect(shown()).toBe("HookLa carpa se arma sola| en dos minutos. / Fin.");
  });

  it("undoing takes back what one wrote and nothing of theirs, however close", async () => {
    for (const [theirs, left] of [
      ['<p data-id="a">Una mochila azul chica para todos</p>', "Una mochila azul para todos"],
      ['<p data-id="a">Una mochila chica azul para todos</p>', "Una mochila azul para todos"],
      ['<p data-id="a"><strong>Una mochila chica para todos</strong></p>', "Una mochila para todos"],
      [
        '<p data-id="a">Dos mochilas</p><p data-id="n">Una mochila chica para todos</p>',
        "Dos mochilas / Una mochila para todos",
      ],
    ]) {
      await open('<p data-id="a">Una mochila para todos</p>');
      after("mochila");
      type(" chica");
      comments.take(theirs);
      editor.commands.undo();
      expect(editor.getText({ blockSeparator: " / " })).toBe(left);
      editor.destroy();
    }
    await open("<p></p>");
  });

  it("does it too between two changes, and when their paragraphs have other ids", async () => {
    await open("<h2>Hook</h2><p>Uno viejo</p><h2>Cuerpo</h2><p>tres intensidades de luz</p><p>Dos viejo</p>");
    after("tres intensidades");
    comments.take(
      '<h2 data-id="1">Hook</h2><p data-id="2">Uno nuevo y largo</p><h2 data-id="3">Cuerpo</h2><p data-id="4">tres intensidades de luz</p><p data-id="5">Dos nuevo</p>'
    );
    expect(shown()).toBe("Hook / Uno nuevo y largo / Cuerpo / tres intensidades| de luz / Dos nuevo");
    const ids: string[] = [];
    editor.state.doc.descendants((node) => void (node.attrs.id && ids.push(node.attrs.id)));
    expect(ids).toEqual(["1", "2", "3", "4", "5"]);
  });

  it("goes to the end of the one before when their paragraph is no more", async () => {
    await open(
      '<p data-id="a">Antes</p><p data-id="b">Lo que se borra</p><h3 data-id="c">Imagen</h3><p data-id="d">x</p>'
    );
    after("se borra");
    comments.take('<p data-id="a">Antes</p><h3 data-id="c">Imagen</h3><p data-id="d">x</p>');
    expect(shown()).toBe("Antes| / Imagen / x");
  });

  it("keeps what was selected to be written over", async () => {
    await open(TWO);
    select("luz cálida");
    comments.take('<p data-id="a">Ya con luz cálida. Pesa poco.</p><p data-id="b">Cierre final</p>');
    expect(shown()).toBe("Ya con [luz cálida]. Pesa poco. / Cierre final");
    type("x");
    expect(shown()).toBe("Ya con x|. Pesa poco. / Cierre final");
  });

  it("goes into lists, and brings the format", async () => {
    await open('<ul><li data-id="l1"><p data-id="a">uno</p></li><li data-id="l2"><p data-id="b">dos</p></li></ul>');
    after("dos");
    comments.take(
      '<ul><li data-id="l1"><p data-id="a">uno <strong>más</strong></p></li><li data-id="l2"><p data-id="b">dos</p></li><li data-id="l3"><p data-id="c">tres</p></li></ul>'
    );
    expect(shown()).toBe("uno más / dos| / tres / ");
    expect(editor.getHTML()).toContain("<strong>más</strong>");
  });

  it("is no edit, and undoing takes back only one's own", async () => {
    await open(TWO);
    after("Pesa poco.");
    type(" Mío.");
    updates = 0;
    comments.take('<p data-id="a">Con una luz cálida. Pesa poco. Mío.</p><p data-id="b">Otro cierre</p>');
    expect(updates).toBe(0);
    editor.commands.undo();
    expect(editor.getText({ blockSeparator: " / " })).toBe("Con una luz cálida. Pesa poco. / Otro cierre");
  });

  it("the passages come as they left them, and those it doesn't know stay", async () => {
    await open(TWO);
    select("Pesa poco");
    comments.add("mine");
    select("Cierre");
    comments.add("both");
    comments.take(
      '<p data-id="a">Con una luz cálida. Pesa poco.</p><p data-id="b"><span data-comment-id="both">Cierre muy</span> final</p>'
    );
    expect([comments.textOf("mine"), comments.textOf("both")]).toEqual(["Pesa poco", "Cierre muy"]);
  });

  it("ends up saying what they left, whatever it was", async () => {
    const words = ["uno", "dos", "tres", "ana", "banana", "sol", "luz", ""];
    let seed = 7;
    const pick = (size: number) => (seed = (seed * 16807) % 2147483647) % size;
    const text = () =>
      Array.from({ length: pick(5) }, () => words[pick(words.length)])
        .join(" ")
        .replace(/ +/g, " ")
        .trim();
    const page = () =>
      Array.from({ length: 1 + pick(5) }, () => {
        const id = pick(3) ? ` data-id="${pick(6)}"` : "";
        return pick(5) ? `<p${id}>${text()}</p>` : `<h2${id}>${text()}</h2>`;
      }).join("");
    // without the empty line the editor keeps last
    const said = () =>
      editor
        .getHTML()
        .replace(/ data-id="[^"]*"/g, "")
        .replace(/(<p><\/p>)+$/, "");
    for (let turn = 0; turn < 300; turn += 1) {
      const [ours, theirs] = [page(), page()];
      // oxlint-disable-next-line no-await-in-loop
      await open(theirs);
      const wanted = said();
      editor.destroy();
      // oxlint-disable-next-line no-await-in-loop
      await open(ours);
      editor.commands.setTextSelection(1 + pick(editor.state.doc.content.size));
      comments.take(theirs);
      expect(said(), `${ours} → ${theirs}`).toBe(wanted);
      editor.destroy();
    }
    await open("<p></p>");
  });
});
