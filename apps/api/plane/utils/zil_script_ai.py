# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Claude Haiku 5.5 on the scripts the team writes in the "Guiones" tab.

- A title for a script left untitled ("Guion 24F · Diciembre" says nothing): named the way the team
  names its other scripts, kept apart from the team's own (`content["auto_title"]`), which always wins.
- The "Ficha" filled once the script is written: format, network, duration, speaker and objective
  that the team left empty, drawn from the text. A field the team wrote, or emptied after the fill, is
  never touched; what the text doesn't tell stays empty.
"""

import hashlib
import logging
import math
import os

from django.utils import timezone

logger = logging.getLogger("plane.zil_scripts")

MODEL = "claude-haiku-5-5"
# below this much text there is nothing to name yet
MIN_SOURCE_CHARS = 40
# a list row shows about this much; longer names get cut at a word
MAX_TITLE_CHARS = 60
# enough of the script to say what it is about; a title never needs the whole text
MAX_SOURCE_CHARS = 2500
MAX_REFERENCES = 12

SYSTEM = (
    "You name video scripts that a social media agency writes for a brand. The name is a short reference "
    "the team and the client scan in a calendar and a list of scripts to tell them apart, so it says what "
    "this video is about (its topic, product or angle), in the language the script is written in. A list "
    f"row shows about {MAX_TITLE_CHARS} characters, so it fits in that (6 to 9 words). Reply with the name only."
)


def source_of(content):
    """The text the title is drawn from: what the video is (format, network), its objective and parts."""
    details = content.get("details") or {}
    lines = []
    kind = " · ".join(value for value in (details.get("format"), details.get("network")) if value)
    if kind:
        lines.append(f"Formato: {kind}")
    if content.get("objective"):
        lines.append(f"Objetivo: {content['objective']}")
    for part in content.get("parts") or []:
        text = " / ".join(value for value in (part.get("voice"), part.get("screen"), part.get("visual")) if value)
        if text:
            lines.append(f"{part.get('label') or 'Tramo'}: {text}")
    return "\n".join(lines)[:MAX_SOURCE_CHARS]


def _fingerprint(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


def _client():
    """The Anthropic client, or None when Ops has no key (the feature is then off)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    # a save waits for this: a slow answer is dropped, the next save asks again
    return anthropic.Anthropic(timeout=10.0, max_retries=1)


def _references(script):
    """Titles the team wrote for this brand's other scripts: how they like to name them."""
    from plane.db.models import ZilScript

    titles = []
    rows = (
        ZilScript.objects.filter(project_id=script.project_id)
        .exclude(pk=script.pk)
        .order_by("-updated_at")
        .values_list("content", flat=True)[:100]
    )
    for content in rows:
        title = ((content or {}).get("title") or "").strip()
        if title and title not in titles:
            titles.append(title)
        if len(titles) >= MAX_REFERENCES:
            break
    return titles


def _ask(client, script, source):
    brand = script.project.name
    references = _references(script)
    prompt = [f"Marca: {brand}", f"Tanda: {script.batch.title}"]
    if references:
        prompt.append(
            "Así nombró el equipo otros guiones de esta marca (su estilo; el idioma del nombre es el del guion):\n"
            + "\n".join(f"- {t}" for t in references)
        )
    prompt.append(f"El guion:\n{source}")
    import anthropic

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=200,
            system=SYSTEM,
            thinking={"type": "disabled"},
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "\n\n".join(prompt)}],
        )
    except anthropic.APIError as exc:
        # the script still saves with its usual name; the next save asks again
        logger.warning("script title: %s: %s", type(exc).__name__, exc)
        return None
    if response.stop_reason not in ("end_turn", "stop_sequence"):
        logger.warning("script title: stopped with %s", response.stop_reason)
        return None
    text = "".join(block.text for block in response.content if block.type == "text")
    # a bare name: no wrapping quotes, no closing period (the model may add either, in any order)
    title = " ".join(text.split())
    previous = None
    while title != previous:
        previous = title
        title = title.strip().strip("\"'«»“”").rstrip(".").strip()
    if len(title) > MAX_TITLE_CHARS + 20:
        # far too long for a row: keep whole words only
        title = title[: MAX_TITLE_CHARS + 20].rsplit(" ", 1)[0].rstrip(",;:-–")
    return title or None


def refresh_auto_title(script, content):
    """Fill or refresh `content["auto_title"]` when the team left the title empty and its text changed
    since the last suggestion (each save, so the title always names the text as it stands).

    Mutates and returns `content`. Without a key, or when Claude doesn't answer, the previous
    suggestion stays."""
    if content.get("title"):
        return content
    source = source_of(content)
    if len(source) < MIN_SOURCE_CHARS:
        return content
    fingerprint = _fingerprint(source)
    if fingerprint == content.get("auto_title_source") and content.get("auto_title"):
        return content
    client = _client()
    if client is None:
        return content
    title = _ask(client, script, source)
    if title:
        content["auto_title"] = title
        content["auto_title_source"] = fingerprint
        content["auto_title_at"] = timezone.now().isoformat()
    return content


AUTO_FIELDS = (
    "auto_title",
    "auto_title_source",
    "auto_title_at",
    "auto_details",
    "auto_details_source",
    "auto_details_at",
)


def carry_auto_title(old, new):
    """The panel never sends the suggestion back: a save keeps the one the script had."""
    for key in AUTO_FIELDS:
        if key in (old or {}) and key not in new:
            new[key] = old[key]
    return new


# ---------------------------------------------------------------------------
# The "Ficha"
# ---------------------------------------------------------------------------

FORMATS = ("Reel", "Post", "Carrusel", "Historia")
NETWORKS = ("Instagram", "TikTok", "Facebook", "LinkedIn", "YouTube")
# not "kind" (paid or organic): that is the media plan's call, the text doesn't tell it
DETAIL_FIELDS = ("format", "network", "duration", "speaker")
FIELDS = (*DETAIL_FIELDS, "objective")
# what Claude is asked for: the duration is arithmetic on the spoken words (see `estimated_duration`)
ASKED = tuple(field for field in FIELDS if field != "duration")
# people say about this many words a second; the duration goes up in steps of this many seconds
WORDS_PER_SECOND = 2.5
DURATION_STEP = 5
MAX_SCRIPT_CHARS = 12000

DETAILS_SYSTEM = (
    "A social media agency writes video scripts for a brand; each script has a short sheet (ficha) the team "
    "and the client read before the script itself. The team wrote the script and left some of the sheet "
    "empty: fill those fields from what the script says, in the script's language. A field the script "
    "doesn't settle stays an empty string: the sheet is read as fact, so an empty field is better than a "
    "guess. Only the fields listed as empty matter; the others are already set."
)

DETAILS_SCHEMA = {
    "type": "object",
    "properties": {
        "format": {
            "type": "string",
            "enum": [*FORMATS, ""],
            "description": "Reel (vertical video), Post (one image), Carrusel (several slides) or Historia (story).",
        },
        "network": {
            "type": "string",
            "enum": [*NETWORKS, ""],
            "description": "Only when the script names or clearly targets one network.",
        },
        "speaker": {
            "type": "string",
            "description": 'Who speaks or appears, in a few words, like "el dueño a cámara" or "voz en off".',
        },
        "objective": {
            "type": "string",
            "description": "What the video has to achieve for the brand, in one sentence.",
        },
    },
    "required": list(ASKED),
    "additionalProperties": False,
}


def _value(content, field):
    if field == "objective":
        return (content.get("objective") or "").strip()
    return ((content.get("details") or {}).get(field) or "").strip()


def _set(content, field, value):
    if field == "objective":
        content["objective"] = value
    else:
        content.setdefault("details", {})[field] = value


def _script_text(content):
    lines = []
    for part in content.get("parts") or []:
        lines.append(f"[{part.get('label') or 'Tramo'}{' · ' + part['time'] if part.get('time') else ''}]")
        for key, name in (("voice", "Se dice"), ("screen", "En pantalla"), ("visual", "Se ve")):
            if part.get(key):
                lines.append(f"{name}: {part[key]}")
    copy = ((content.get("boxes") or {}).get("copy") or {}).get("text")
    if copy:
        lines.append(f"[Copy del posteo]\n{copy}")
    return "\n".join(lines)[:MAX_SCRIPT_CHARS]


def spoken_words(content):
    return sum(len((part.get("voice") or "").split()) for part in content.get("parts") or [])


def estimated_duration(content):
    """How long the video runs read at a natural pace, rounded up to a step ("10 s"), or "" when
    nothing is said. The same arithmetic every time: a model asked for it filled it one day and left
    it empty the next for the same script."""
    words = spoken_words(content)
    if not words:
        return ""
    seconds = math.ceil(words / WORDS_PER_SECOND / DURATION_STEP) * DURATION_STEP
    return f"{seconds} s"


def keep_filled_details(old, new, loaded_at):
    """A save the panel built before it got the filled sheet sends those fields empty: keep the fill.
    Once the panel has it (its `loaded_at` is after the fill), an empty field is the team's choice."""
    filled = (old or {}).get("auto_details") or {}
    filled_at = (old or {}).get("auto_details_at")
    if not filled or not filled_at:
        return new
    if loaded_at and str(loaded_at).replace("Z", "+00:00") >= filled_at:
        return new
    for field, value in filled.items():
        if field in FIELDS and value and not _value(new, field) and _value(old, field) == value:
            _set(new, field, value)
    return new


def fill_details(script, content):
    """Fill the empty sheet fields of a written script (each field once). Mutates and returns `content`."""
    filled = dict(content.get("auto_details") or {})
    empty = [field for field in FIELDS if not _value(content, field) and field not in filled]
    if not empty:
        return content
    # asked once: what it left empty (the text didn't tell) isn't asked again on every save
    if _fingerprint(",".join(empty)) == content.get("auto_details_source"):
        return content
    if "duration" in empty:
        duration = estimated_duration(content)
        if duration:
            _set(content, "duration", duration)
            filled["duration"] = duration
    asked = [field for field in empty if field in ASKED]
    client = _client() if asked else None
    if client is None:
        # no key (or nothing to ask): the duration is kept as filled; the rest is asked once there is one
        return _record_fill(content, filled, empty, answered=not asked)
    text = _script_text(content)
    words = spoken_words(content)
    known = {field: _value(content, field) for field in FIELDS if field not in asked}
    prompt = "\n\n".join(
        [
            f"Marca: {script.project.name}",
            "Campos vacíos: " + ", ".join(asked),
            "Ya completos: " + (", ".join(f"{k}={v}" for k, v in known.items()) or "ninguno"),
            f"Palabras habladas en el guion: {words}",
            f"El guion:\n{text}",
        ]
    )
    import json

    import anthropic

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=600,
            system=DETAILS_SYSTEM,
            thinking={"type": "disabled"},
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": DETAILS_SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as exc:
        logger.warning("script details: %s: %s", type(exc).__name__, exc)
        return _record_fill(content, filled, empty, answered=False)
    if response.stop_reason != "end_turn":
        logger.warning("script details: stopped with %s", response.stop_reason)
        return _record_fill(content, filled, empty, answered=False)
    try:
        answer = json.loads(next(block.text for block in response.content if block.type == "text"))
    except (StopIteration, ValueError):
        logger.warning("script details: no JSON in the answer")
        return _record_fill(content, filled, empty, answered=False)
    allowed = {"format": FORMATS, "network": NETWORKS}
    limits = {"speaker": 120, "objective": 2000}
    for field in asked:
        value = " ".join(str(answer.get(field) or "").split())
        if field in allowed and value not in allowed[field]:
            continue
        value = value[: limits.get(field, 40)]
        if value:
            _set(content, field, value)
            filled[field] = value
    return _record_fill(content, filled, empty, answered=True)


def _record_fill(content, filled, empty, answered):
    """Keep what was filled (a field the team empties afterwards stays empty). Once Claude answered,
    the fields it left empty are marked as asked, so they aren't asked again on every save; when it
    couldn't answer, the next save asks again. Returns `content`."""
    if filled != (content.get("auto_details") or {}):
        content["auto_details"] = filled
        content["auto_details_at"] = timezone.now().isoformat()
    if answered:
        content["auto_details_source"] = _fingerprint(",".join(f for f in empty if f not in filled))
    return content
