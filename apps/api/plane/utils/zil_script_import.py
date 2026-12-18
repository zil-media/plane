# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

""" "Importar guiones": a whole document of scripts becomes a tab of scripts in the "Guiones" panel.

The team used to copy each script into Ops box by box. Now they paste the document or upload it:
- Ops' template (what "Instrucciones para Claude" asks Claude to write) is read here, at once and word
  for word: no model in between.
- Any other document (the brands' Drive docs, each labelled its own way) goes to Claude, in the
  background (a long document takes longer than a request may last); the panel asks until it's done.
Nothing is created until the team checks the preview and creates the tab (`create_batch_from`).
"""

import base64
import io
import json
import logging
import os
import re
import uuid
import zipfile
from datetime import date
from xml.etree import ElementTree

from django.utils import timezone

from plane.settings.redis import redis_instance
from plane.utils.zil_script_ai import FORMATS, NETWORKS

logger = logging.getLogger("plane.zil_scripts")

MODEL = "claude-opus-5-5"
# a job (and its file) lives this long: the preview is read within minutes
JOB_TTL = 60 * 60
MAX_TEXT_CHARS = 200_000
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_SCRIPTS = 60
TEXT_FILES = (".txt", ".md", ".markdown")


class ImportError_(Exception):
    """A document that can't be imported; `code` names why for the panel's copy."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------------
# The template ("Instrucciones para Claude")
# ---------------------------------------------------------------------------

SCRIPT_MARK = re.compile(r"^=+\s*GUI[OÓ]N\b[^=]*=+$", re.IGNORECASE)
SECTION_MARK = re.compile(r"^-{3,}\s*(.+?)\s*-{3,}$")
TAB_LINE = re.compile(r"^pesta[ñn]a\s*:\s*(.*)$", re.IGNORECASE)
FIELD_LINE = re.compile(r"^([A-Za-zÁÉÍÓÚáéíóúÑñ ]{3,24}):\s?(.*)$")

# the template's labels → the script's fields
HEAD_FIELDS = {
    "título": "title",
    "titulo": "title",
    "fecha": "publish_date",
    "formato": "format",
    "red": "network",
    "duración": "duration",
    "duracion": "duration",
    "tipo": "kind",
    "quién habla": "speaker",
    "quien habla": "speaker",
    "objetivo": "objective",
}
PART_FIELDS = {
    "tiempo": "time",
    "se dice": "voice",
    "en pantalla": "screen",
    "se ve": "visual",
}
QUESTIONS = ("preguntas para el cliente", "preguntas", "para confirmar")
BOX_SECTIONS = {"copy": "copy", "referencias": "references", "producción": "production", "produccion": "production"}
KIND_WORDS = {"pauta": "paid", "paid": "paid", "anuncio": "paid", "orgánico": "organic", "organico": "organic"}


def template_text(project):
    """What the team pastes into Claude with the month's brief: the format Ops reads word for word."""
    formats = " | ".join(FORMATS)
    networks = " | ".join(NETWORKS)
    today = timezone.localdate().isoformat()
    return f"""# Guiones para {project.name} · plantilla de Zil Ops

Instrucciones para Claude: escribí (o pasá a limpio) los guiones que te pido en este formato exacto, así
se cargan solos en Zil Ops. Reglas:
- Un bloque por guion, empezando con su línea `=== GUION NN ===` (01, 02…).
- No cambies los rótulos (Título:, Fecha:, --- Hook ---, Se dice:…). Lo que va después de cada rótulo
  es tuyo, y puede ocupar varias líneas.
- Fecha de publicación en formato AAAA-MM-DD (hoy es {today}). Si no se sabe, dejala vacía.
- Formato: uno de {formats}. Red: una de {networks}. Tipo: Pauta u Orgánico. Si no se sabe, vacío.
- Los tramos son Hook, Cuerpo y Cierre: podés sumar otros (CTA, Hook B…) con su propia línea
  `--- Nombre ---`, o sacar los que no van. En cada tramo: qué se dice, qué se lee en pantalla y qué
  se ve (plano, B-roll). Tiempo es opcional (0–3 s).
- En «Preguntas para el cliente» va lo que el cliente tiene que confirmar (stock, precios, permisos),
  una por línea con guion.
- No pongas nada fuera de los bloques salvo la línea `Pestaña:` del principio. No uses tablas.

Pestaña: (el mes o la tanda, por ejemplo Enero)

=== GUION 01 ===
Título:
Fecha:
Formato:
Red:
Duración:
Tipo:
Quién habla:
Objetivo:

--- Hook ---
Tiempo: 0–3 s
Se dice:
En pantalla:
Se ve:

--- Cuerpo ---
Tiempo:
Se dice:
En pantalla:
Se ve:

--- Cierre ---
Tiempo:
Se dice:
En pantalla:
Se ve:

--- Preguntas para el cliente ---
-

--- Copy ---

--- Referencias ---

--- Producción ---
"""


def _plain(line):
    """A line as written, without the markdown Claude may wrap it in (bold labels, headings)."""
    line = re.sub(r"\*\*|__", "", line.rstrip())
    return re.sub(r"^#{1,6}\s+", "", line)


def _date(value):
    """AAAA-MM-DD, or DD/MM/AAAA, or DD/MM (the next such day): None when it isn't a date."""
    value = value.strip()
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?", value)
    if not match:
        return None
    day, month, year = int(match[1]), int(match[2]), match[3]
    today = timezone.localdate()
    try:
        if year:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
        found = date(today.year, month, day)
        return found if found >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _unfilled(value):
    # a field left as the template shows its options ("Reel | Post | …") wasn't filled
    return " | " in value


def _draft():
    return {
        "title": "",
        "details": {"format": "", "network": "", "duration": "", "kind": "", "speaker": ""},
        "publish_date": None,
        "objective": "",
        "parts": [],
        "questions": [],
        "boxes": {box: {"text": "", "client_visible": True} for box in ("copy", "references", "production")},
    }


def _join(old, new):
    return f"{old}\n{new}" if old else new


def _read_block(lines):
    """One `=== GUION ===` block of the template → a draft script."""
    draft = _draft()
    head = {}
    section = None  # ("head"|"part"|"questions"|"box", key)
    field = None
    for raw in lines:
        line = _plain(raw)
        mark = SECTION_MARK.match(line.strip())
        if mark:
            name = mark[1].strip()
            low = name.lower()
            if low in QUESTIONS:
                section = ("questions", None)
            elif low in BOX_SECTIONS:
                section = ("box", BOX_SECTIONS[low])
            else:
                draft["parts"].append({"label": name[:80], "time": "", "voice": "", "screen": "", "visual": ""})
                section = ("part", len(draft["parts"]) - 1)
            field = None
            continue
        text = line.strip()
        if section is None:
            found = FIELD_LINE.match(text)
            if found and found[1].strip().lower() in HEAD_FIELDS:
                field = HEAD_FIELDS[found[1].strip().lower()]
                head[field] = found[2].strip()
            elif field and text:
                head[field] = _join(head.get(field, ""), text)
            continue
        kind, key = section
        if kind == "questions":
            item = re.sub(r"^[-•*]\s*", "", text)
            if item:
                draft["questions"].append({"text": item})
            continue
        if kind == "box":
            box = draft["boxes"][key]
            # the box keeps its own line breaks (copy with hashtags, a list of links)
            box["text"] = _join(box["text"], line.rstrip()) if (box["text"] or text) else ""
            continue
        part = draft["parts"][key]
        found = FIELD_LINE.match(text)
        if found and found[1].strip().lower() in PART_FIELDS:
            field = PART_FIELDS[found[1].strip().lower()]
            part[field] = found[2].strip()
        elif text:
            # a line before any label is what's said
            field = field or "voice"
            part[field] = _join(part[field], text)
    for box in draft["boxes"].values():
        box["text"] = box["text"].strip()
    head = {key: ("" if _unfilled(value) else value.strip()) for key, value in head.items()}
    draft["title"] = head.get("title", "")
    draft["objective"] = head.get("objective", "")
    draft["publish_date"] = _date(head.get("publish_date", ""))
    for key in ("format", "network", "duration", "speaker"):
        draft["details"][key] = head.get(key, "")
    draft["details"]["kind"] = KIND_WORDS.get(head.get("kind", "").lower(), "")
    return draft


def parse_template(text):
    """(tab name, drafts) when `text` is Ops' template, else None (then Claude reads it)."""
    # Claude may wrap its answer in a code block: the fences aren't part of any script
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if not line.strip().startswith("```")]
    starts = [index for index, line in enumerate(lines) if SCRIPT_MARK.match(_plain(line).strip())]
    if not starts:
        return None
    title = ""
    for line in lines[: starts[0]]:
        found = TAB_LINE.match(_plain(line).strip())
        if found and not found[1].strip().startswith("("):
            title = found[1].strip()
    blocks = [lines[start + 1 : end] for start, end in zip(starts, [*starts[1:], len(lines)])]
    drafts = [_read_block(block) for block in blocks]
    # a block with nothing in it (the template's empty example left at the end) isn't a script
    drafts = [draft for draft in drafts if draft["title"] or any(p["voice"] or p["screen"] for p in draft["parts"])]
    return title[:255], drafts


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text(data):
    """A Word document's text: paragraphs in order, table cells separated by " | "."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise ImportError_("unreadable") from exc
    body = root.find(f"{W}body")
    lines = []

    def paragraph(node):
        parts = []
        for element in node.iter():
            if element.tag == f"{W}t" and element.text:
                parts.append(element.text)
            elif element.tag in (f"{W}tab",):
                parts.append("\t")
            elif element.tag in (f"{W}br", f"{W}cr"):
                parts.append("\n")
        return "".join(parts)

    for node in body if body is not None else []:
        if node.tag == f"{W}p":
            lines.append(paragraph(node))
        elif node.tag == f"{W}tbl":
            for row in node.iter(f"{W}tr"):
                cells = [" ".join(paragraph(p) for p in cell.iter(f"{W}p")).strip() for cell in row.iter(f"{W}tc")]
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def read_upload(upload):
    """An uploaded file → ("text", str) or ("pdf", bytes). Raises ImportError_."""
    name = (upload.name or "").lower()
    if upload.size > MAX_FILE_BYTES:
        raise ImportError_("too_long")
    data = upload.read()
    if name.endswith(".pdf"):
        return "pdf", data
    if name.endswith(".docx"):
        return "text", _docx_text(data)
    if name.endswith(TEXT_FILES):
        try:
            return "text", data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ImportError_("unreadable") from exc
    raise ImportError_("unreadable")


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def _key(job_id):
    return f"zil_script_import:{job_id}"


def _save(job):
    redis_instance().set(_key(job["id"]), json.dumps(job, default=str), ex=JOB_TTL)
    return job


def load_job(job_id):
    raw = redis_instance().get(_key(job_id))
    return json.loads(raw) if raw else None


def fail_job(job_id):
    job = load_job(job_id)
    if job is not None and job["status"] == "working":
        job.pop("source", None)
        job.update(status="failed", error="claude")
        _save(job)


def public(job):
    """What the panel reads of a job."""
    return {
        "id": job["id"],
        "status": job["status"],
        "batch_title": job.get("batch_title", ""),
        "scripts": job.get("scripts", []),
        "error": job.get("error", ""),
    }


def _finish(job, title, drafts):
    if not drafts:
        job.update(status="failed", error="no_scripts")
    elif len(drafts) > MAX_SCRIPTS:
        job.update(status="failed", error="too_long")
    else:
        from plane.utils.zil_scripts import ScriptError, clean_content

        scripts = []
        for draft in drafts:
            try:
                content = clean_content(draft)
            except ScriptError:
                # more parts or questions than a script holds: Claude split it wrong
                job.update(status="failed", error="claude")
                return _save(job)
            publish = draft.get("publish_date")
            content["publish_date"] = publish.isoformat() if hasattr(publish, "isoformat") else publish
            scripts.append(content)
        job.update(status="done", batch_title=title, scripts=scripts)
    return _save(job)


def start_import(project, user, text=None, upload=None):
    """Read a pasted document or an uploaded file. The template is read now; anything else is queued
    for Claude. Returns the job; raises ImportError_."""
    kind, payload = ("text", text or "") if upload is None else read_upload(upload)
    if kind == "text":
        payload = payload.strip()
        if not payload:
            raise ImportError_("empty" if upload is None else "unreadable")
        if len(payload) > MAX_TEXT_CHARS:
            raise ImportError_("too_long")
    job = {
        "id": uuid.uuid4().hex,
        "project_id": str(project.id),
        "user_id": str(user.id),
        "status": "working",
        "created_at": timezone.now().isoformat(),
    }
    if kind == "text":
        parsed = parse_template(payload)
        if parsed is not None:
            return _finish(job, *parsed)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ImportError_("claude")
    job["source"] = {"kind": kind, "data": payload if kind == "text" else base64.b64encode(payload).decode()}
    _save(job)
    from plane.bgtasks.zil_script_import_task import sort_script_document

    sort_script_document.delay(job["id"])
    return job


# ---------------------------------------------------------------------------
# Claude (any other document)
# ---------------------------------------------------------------------------

SYSTEM = (
    "A social media agency keeps a brand's video scripts in documents: one document is a batch (a month or "
    "a round), with several scripts in a row, each labelled its own way (Hook / Gancho / HOOK A; Desarrollo / "
    "Cuerpo; CTA / Llamado / Cierre; tables of Tiempo · Voz · En pantalla; plain paragraphs). You split the "
    "document into its scripts and place each piece of text in the agency's script boxes, so the team stops "
    "copying them by hand. The team and the client read this text as the agency wrote it: copy every "
    "sentence word for word, in its language, without rewriting, summarising, translating or adding "
    "anything. A box the document doesn't fill stays an empty string."
)


def _schema():
    text = {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "batch_title": {
                "type": "string",
                "description": (
                    'The batch the document is, as the team would name its tab ("Enero", "Fechas patrias"), or "".'
                ),
            },
            "scripts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "The script's working title, without its number."},
                        "publish_date": {
                            "type": "string",
                            "description": "Publish date the document gives, as YYYY-MM-DD; '' when it gives none.",
                        },
                        "format": {"type": "string", "enum": [*FORMATS, ""]},
                        "network": {"type": "string", "enum": [*NETWORKS, ""]},
                        "duration": {"type": "string", "description": 'As written ("30 s"), or "".'},
                        "kind": {
                            "type": "string",
                            "enum": ["paid", "organic", ""],
                            "description": "paid for an ad (pauta), organic for an organic post, '' when not said.",
                        },
                        "speaker": {"type": "string", "description": "Who speaks or appears, as written."},
                        "objective": text,
                        "parts": {
                            "type": "array",
                            "description": (
                                "The script's parts in order. Name them Hook, Cuerpo and Cierre when they are the "
                                "hook, the body and the close; keep a part the document separates as its own "
                                "(CTA, Hook B, Escena 2). Text before any label: the first sentence that hooks is "
                                "the Hook, the closing call is the Cierre, the rest is the Cuerpo."
                            ),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": text,
                                    "time": {
                                        "type": "string",
                                        "description": 'Its seconds as written ("0–3 s"), or "".',
                                    },
                                    "voice": {"type": "string", "description": "What is said (voz, a cámara, en off)."},
                                    "screen": {"type": "string", "description": "Text on screen."},
                                    "visual": {"type": "string", "description": "What is shown: shot, B-roll, scene."},
                                },
                                "required": ["label", "time", "voice", "screen", "visual"],
                                "additionalProperties": False,
                            },
                        },
                        "questions": {
                            "type": "array",
                            "description": "What the client has to confirm (Validar:, [VALIDAR], data in brackets).",
                            "items": text,
                        },
                        "copy": {"type": "string", "description": "The post's copy or caption, with its line breaks."},
                        "references": {
                            "type": "string",
                            "description": (
                                "Links to example videos, one per line, each with the note the document gives about "
                                "it on the next line (the client sees the video and that note together)."
                            ),
                        },
                        "production": {
                            "type": "string",
                            "description": (
                                "Shot list, shooting and editing notes, music, KPI, and the team's internal notes. "
                                "Not what format, network, paid/organic or date already say."
                            ),
                        },
                        "production_visible": {
                            "type": "boolean",
                            "description": (
                                "Whether the client sees this box in their portal, under how it will be shot. "
                                "The team shows it when it helps the client picture the video; it hides "
                                "logistics, reminders and notes about the client."
                            ),
                        },
                    },
                    "required": [
                        "title",
                        "publish_date",
                        "format",
                        "network",
                        "duration",
                        "kind",
                        "speaker",
                        "objective",
                        "parts",
                        "questions",
                        "copy",
                        "references",
                        "production",
                        "production_visible",
                    ],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["batch_title", "scripts"],
        "additionalProperties": False,
    }


def _to_draft(item):
    draft = _draft()
    draft["title"] = item.get("title") or ""
    draft["objective"] = item.get("objective") or ""
    draft["publish_date"] = _date(item.get("publish_date") or "")
    for key in ("format", "network", "duration", "kind", "speaker"):
        draft["details"][key] = item.get(key) or ""
    draft["parts"] = [
        {key: part.get(key) or "" for key in ("label", "time", "voice", "screen", "visual")}
        for part in item.get("parts") or []
    ]
    draft["questions"] = [{"text": q} for q in item.get("questions") or [] if q]
    for box in ("copy", "references", "production"):
        draft["boxes"][box]["text"] = item.get(box) or ""
    draft["boxes"]["production"]["client_visible"] = bool(item.get("production_visible", True))
    return draft


def _client():
    import anthropic

    # a long document takes minutes to sort; the job runs in the worker, not in a request
    return anthropic.Anthropic(timeout=900.0)


def run_job(job_id):
    """Sort the queued document with Claude and keep the result on the job (the panel polls it)."""
    job = load_job(job_id)
    if job is None or job["status"] != "working":
        return
    from plane.db.models import Project

    project = Project.objects.filter(pk=job["project_id"]).first()
    source = job.pop("source", None) or {}
    if project is None or not source:
        job.update(status="failed", error="claude")
        _save(job)
        return
    intro = (
        f"Marca: {project.name}\nHoy es {timezone.localdate().isoformat()} (para fechas sin año: la próxima).\n"
        "Separá el documento en guiones y ubicá cada texto en su caja."
    )
    if source["kind"] == "pdf":
        content = [
            {
                "type": "document",
                "source": {"type": "base64", "media_type": "application/pdf", "data": source["data"]},
            },
            {"type": "text", "text": intro},
        ]
    else:
        content = f"{intro}\n\n<documento>\n{source['data']}\n</documento>"
    import anthropic

    try:
        with _client().beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": _schema()}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        ) as stream:
            response = stream.get_final_message()
    except anthropic.APIError as exc:
        logger.warning("script import: %s: %s", type(exc).__name__, exc)
        job.update(status="failed", error="claude")
        _save(job)
        return
    if response.stop_reason != "end_turn":
        logger.warning("script import: stopped with %s", response.stop_reason)
        job.update(status="failed", error="too_long" if response.stop_reason == "max_tokens" else "claude")
        _save(job)
        return
    try:
        answer = json.loads("".join(block.text for block in response.content if block.type == "text"))
    except ValueError:
        logger.warning("script import: no JSON in the answer")
        job.update(status="failed", error="claude")
        _save(job)
        return
    _finish(job, (answer.get("batch_title") or "")[:255], [_to_draft(item) for item in answer.get("scripts") or []])
