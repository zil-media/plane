# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A script read outside the editor: its plain text, and where a quote is in it.

The editor ties a comment to its passage by block, words and which one of the times they read there
(`find()` in packages/editor/src/extensions/text-comments.ts). A comment made through the API has to land
on the same words, so this reads the document exactly as that does. What changes there changes here."""

import re
import unicodedata
from bisect import bisect_right
from collections import namedtuple

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

# what JavaScript's \s and trim() take as a space, which is not what Python's do
SPACE = "[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
SPACES = re.compile(f"{SPACE}+")
# the label the client's page writes before a text ("En pantalla: …")
LABEL = re.compile(
    rf"^(en pantalla|texto en pantalla|imagen|lo que se ve|on screen|image|visual){SPACE}*:{SPACE}*", re.I
)
INLINE_TRACK = re.compile(rf"^(en pantalla|texto en pantalla|imagen|visual){SPACE}*:{SPACE}*", re.I)

# the document of a script written in boxes, and the titles that open a section of their own
# (packages/editor/src/helpers/script-document.ts)
TITLES = {
    "questions": "Para confirmar con el cliente",
    "copy": "Texto del posteo",
    "references": "Referencias",
    "production": "Producción",
    "screen": "En pantalla",
    "visual": "Imagen",
}
CLOSING = {
    "para confirmar con el cliente": "questions",
    "para confirmar": "questions",
    "preguntas para el cliente": "questions",
    "texto del posteo": "copy",
    "copy": "copy",
    "referencias": "references",
    "produccion": "production",
}

HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
TEXT_BLOCKS = {"p", "pre", *HEADINGS}
BLOCKS = TEXT_BLOCKS | {
    *("ul", "ol", "li", "blockquote", "div", "table", "thead", "tbody", "tr", "td", "th", "hr", "label", "input")
}

# `section` is the id of the title it is under and `closing` what that title opens ("copy", "questions"…)
Block = namedtuple("Block", ["text", "id", "section", "closing", "title"])
# where a comment says its passage is, in the fields of ZilScriptComment
Place = namedtuple("Place", ["block", "nth", "part_id"])


def plain(text):
    return SPACES.sub(" ", str(text or "")).strip(" ")


def _name(title):
    bare = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFD", title))
    return re.sub(rf"{SPACE}*[:.]$", "", plain(bare)).lower()


def _inline(node):
    if isinstance(node, NavigableString):
        return str(node)
    if node.name == "br":
        return "\n"
    return "".join(_inline(child) for child in node.children)


def _is_block(node):
    return isinstance(node, Tag) and (node.name in BLOCKS or node.find(list(BLOCKS)) is not None)


def _text_blocks(node):
    """(text, id) of every block of text inside a node, however deep, in reading order."""
    if node.name in TEXT_BLOCKS:
        yield plain(_inline(node)), node.get("data-id")
        return
    run = ""
    for child in node.children:
        if _is_block(child):
            if plain(run):
                yield plain(run), None
            run = ""
            yield from _text_blocks(child)
        else:
            run += _inline(child)
    if plain(run):
        yield plain(run), None


def _from_html(html):
    section = closing = None
    for top in BeautifulSoup(html, "html.parser").children:
        if not isinstance(top, Tag):
            if plain(top):
                yield Block(plain(top), None, section, closing, False)
            continue
        title = top.name in HEADINGS
        if top.name in ("h1", "h2"):
            section, closing = top.get("data-id"), CLOSING.get(_name(_inline(top)))
        for text, block_id in _text_blocks(top) if _is_block(top) else [(plain(_inline(top)), None)]:
            if text:
                yield Block(text, block_id, section, closing, title)


def _from_boxes(content):
    """The blocks the panel lays out a script written in boxes with."""

    def lines(text, section, closing=None):
        return [Block(plain(line), None, section, closing, False) for line in text.split("\n") if plain(line)]

    for part in content.get("parts") or []:
        own = part.get("id")
        title = plain(" · ".join(filter(None, [part.get("label"), part.get("time")])))
        closing = CLOSING.get(_name(title))
        if title:
            yield Block(title, own, own, closing, True)
        for paragraph in re.split(rf"\n{SPACE}*\n", part.get("voice") or ""):
            if plain(paragraph):
                yield Block(plain(paragraph), None, own, closing, False)
        for track in ("screen", "visual"):
            found = lines(INLINE_TRACK.sub("", (part.get(track) or "").strip()), own, closing)
            if found:
                yield Block(TITLES[track], None, own, closing, True)
                yield from found
    questions = [item for item in content.get("questions") or [] if plain(item.get("text"))]
    if questions:
        yield Block(TITLES["questions"], None, None, "questions", True)
        for item in questions:
            yield Block(plain(item["text"]), item.get("id"), None, "questions", False)
    for box in ("copy", "references", "production"):
        found = lines(((content.get("boxes") or {}).get(box) or {}).get("text") or "", None, box)
        if found:
            yield Block(TITLES[box], None, None, box, True)
            yield from found


def blocks_of(content):
    content = content or {}
    return list(_from_html(content["body_html"]) if content.get("body_html") else _from_boxes(content))


def script_text(content):
    """What a script says, one line per block."""
    return "\n".join(block.text for block in blocks_of(content))


def html_text(html):
    """What a piece of HTML of Ops says, one line per block."""
    return "\n".join(block.text for block in _from_html(html or ""))


def _line(blocks):
    """The blocks as one line, and where each one starts in it."""
    text, starts = "", []
    for block in blocks:
        starts.append(len(text))
        text += f"{block.text} "
    return text, starts


def _is_letter(char):
    # the editor reads half of what is past U+FFFF, which is no letter
    return ord(char) <= 0xFFFF and unicodedata.category(char)[0] in "LN"


def _spots(text, words):
    """(where `words` read as whole words, where they read at all): "va" is also in "cueva"."""
    whole, every = [], []
    at = text.find(words)
    while at >= 0:
        every.append(at)
        end = at + len(words)
        joined = (at > 0 and _is_letter(words[0]) and _is_letter(text[at - 1])) or (
            end < len(text) and _is_letter(words[-1]) and _is_letter(text[end])
        )
        if not joined:
            whole.append(at)
        at = text.find(words, at + 1)
    return whole, every


def _place(blocks, words, at):
    """How a comment says it is on the words at `at` of the script's line; None when the editor couldn't
    find them there."""
    text, starts = _line(blocks)
    index = bisect_right(starts, at) - 1
    block = blocks[index]
    whole, every = _spots(text, words)
    if block.id and next(item for item in blocks if item.id == block.id) is block:
        return Place(block.id, sum(1 for spot in every if starts[index] <= spot < at), "")
    # a text nobody opened yet has no ids on its blocks: by the title they are under
    section = block.section or block.closing
    if section:
        own = [item for item in blocks if section in (item.section, item.closing)]
        # the text before the titles, as the editor looks for it
        for group in ([item for item in own if not item.title], own):
            group_text, group_starts = _line(group)
            group_whole, group_every = _spots(group_text, words)
            if not group_every:
                continue
            mine = next((start for item, start in zip(group, group_starts) if item is block), None)
            spot = None if mine is None else mine + at - starts[index]
            if spot not in group_every:
                return None
            nth = group_every.index(spot)
            return Place("", nth, section) if nth or spot == (group_whole or group_every)[0] else None
    return Place("", 0, "") if whole == [at] else None


def places_of(content, quote):
    """(the words as they read in the script, [Place] of each time they do, in reading order). A place is
    None where they read but nothing would tell the editor it is that one."""
    blocks = blocks_of(content)
    text, _ = _line(blocks)
    for words in dict.fromkeys([plain(quote), LABEL.sub("", plain(quote))]):
        whole, every = _spots(text, words) if words else ([], [])
        if every:
            return words, [_place(blocks, words, at) for at in whole or every]
    return plain(quote), []
