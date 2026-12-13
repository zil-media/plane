# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A short reference title for a script the team left untitled ("Guion 24F · Diciembre" says nothing).

Claude Haiku 5.5 reads the script (its hook, objective and parts) and names it the way the team names
its other scripts. The title is a suggestion kept apart from the team's own (`content["auto_title"]`):
a title the team writes always wins, and the panel shows the suggestion until they do.
"""

import hashlib
import logging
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
        prompt.append("Así nombró el equipo otros guiones de esta marca:\n" + "\n".join(f"- {t}" for t in references))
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


AUTO_FIELDS = ("auto_title", "auto_title_source", "auto_title_at")


def carry_auto_title(old, new):
    """The panel never sends the suggestion back: a save keeps the one the script had."""
    for key in AUTO_FIELDS:
        if key in (old or {}) and key not in new:
            new[key] = old[key]
    return new
