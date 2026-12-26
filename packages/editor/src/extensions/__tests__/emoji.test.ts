/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor, Extension } from "@tiptap/core";
import { StarterKit } from "@tiptap/starter-kit";
import { afterEach, describe, expect, it } from "vitest";
import { Emoji } from "../emoji/emoji";
import { createTextComments } from "../text-comments";

const Utility = Extension.create({ name: "utility", addStorage: () => ({ isTouchDevice: false }) });

let editor: Editor;
const comments = createTextComments({ onPick: () => {}, onUpdate: () => {} });
const open = async (content: string) => {
  editor = new Editor({
    element: document.createElement("div"),
    content,
    extensions: [StarterKit, Utility, Emoji, comments.extension],
  });
  await new Promise((done) => setTimeout(done, 5));
};
afterEach(() => editor.destroy());

describe("a text with emojis nobody edited yet", () => {
  it("undoing gives it back whole", async () => {
    for (const text of ["Llevala con vos 👩‍👩‍👧 a todos lados.", "Para toda la familia 👩‍👩‍👧", "🔥 para tu casa 🔥"]) {
      // oxlint-disable-next-line no-await-in-loop
      await open(`<p>${text}</p>`);
      const before = editor.getText();
      editor.view.dispatch(editor.state.tr.insertText("x", 4));
      editor.commands.undo();
      expect(editor.getText()).toBe(before);
      editor.destroy();
    }
    await open("<p></p>");
  });

  it("another person's text comes in without eating letters", async () => {
    const said = (hook: string, end: string) => `<p>${hook}</p><p>Traé la luz 👩‍👩‍👧 a tu mesa hoy</p><p>${end} 👩‍👩‍👧</p>`;
    await open(said("Hook", "Para toda la familia"));
    editor.view.dispatch(editor.state.tr.insertText("x", 12).insertText("y", 20));
    expect(comments.take(said("Otro hook", "Para la familia"))).toBe(true);
    const text = editor.getText({ blockSeparator: " / " });
    editor.destroy();
    await open(said("Otro hook", "Para la familia"));
    expect(text).toBe(editor.getText({ blockSeparator: " / " }));
  });
});
