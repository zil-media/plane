# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Scripts written straight in Ops and reviewed by the brand's clients, one at a time.

The team writes a batch in the brand's "Guiones" tab: one post (work item) per script, in the
"Guion" state, the script's boxes in `ZilScript.content`. "Enviar al cliente" sends the ready ones;
the client reviews them in the portal and sends their review once: approved scripts move to the
state after "Guion" (Producción), changes come back as external comments with the passage quoted,
and discarded ones go back to "Idea" with the client's reason. The team hears it once per review.
"""

import json
import re
import uuid
from collections import namedtuple
from datetime import date, timedelta
from html.parser import HTMLParser

import nh3
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import F, Max
from django.utils import timezone
from django.utils.html import escape

from plane.db.models import (
    Issue,
    IssueComment,
    IssueLabel,
    Label,
    Notification,
    State,
    ZilBrandClient,
    ZilClientPortal,
    ZilScript,
    ZilScriptBatch,
    ZilScriptVerdict,
    ZilScriptVersion,
)
from plane.utils.zil_publication_guard import CODE, DELETE, MESSAGES, MOVE, STATE, held
from plane.utils.content_validator import ALLOWED_STYLE_PROPERTIES, ALLOWED_TAGS, ATTRIBUTES, SAFE_PROTOCOLS
from plane.utils.zil_script_comments import comments_of, keep_client_comments, nth_of, waiting_for_fixes
from plane.utils.zil_script_ai import carry_auto_title, fill_details, keep_filled_details, refresh_auto_title
from plane.utils.zil_client_portal import (
    FORMAT_LABELS,
    NETWORK_LABELS,
    _clients_of,
    _portal_mapping,
    _team_to_notify,
    assign_if_unassigned,
    portal_url,
    review_status,
)

# the parts every script starts with: the brands' script docs all have a hook, a body and a close
# (the team renames, adds or removes parts per script)
PARTS = ["Hook", "Cuerpo", "Cierre"]
BOXES = ("copy", "references", "production")
KINDS = ("paid", "organic", "")
MAX_BATCH = 60
MAX_PARTS = 30
MAX_QUESTIONS = 30
MAX_COMMENTS = 100
# how long each text of a script may be (an import places what doesn't fit instead of cutting it)
LIMITS = {
    "title": 255,
    "objective": 2000,
    "format": 40,
    "network": 40,
    "duration": 40,
    "speaker": 120,
    "label": 255,
    "time": 40,
    # these are read out of the document: a save past them is refused, the client never reads a cut text
    "voice": 20000,
    "screen": 10000,
    "visual": 10000,
    "question": 2000,
    "box": 20000,
}
# the document itself, tags included; past this a save is refused, never cut
MAX_BODY = 500_000
# what the document may carry: what any page of Ops does, plus the marks that tie a passage to its comment
BODY_ATTRIBUTES = {**ATTRIBUTES, "span": {*ATTRIBUTES.get("span", ()), "data-comment-id"}}
# what a pasted or converted document can carry and Postgres refuses to store: NUL, half an emoji
UNSTORABLE = re.compile("[\x00\ud800-\udfff]")
# the tags the panel lays out a script written in boxes with
LAID_OUT = {"h2", "h3", "p", "br", "ul", "li"}
SCRIPT_STATE = "Guion"
APPROVED_STATE = "Producción"
DISCARDED_STATE = "Idea"
# marks the posts (Issue.external_source) of the scripts loaded from the documents of past months
HISTORY_SOURCE = "carga-historica"
NETWORK_NAMES = {label["name"] for label in NETWORK_LABELS}
FORMAT_NAMES = {label["name"] for label in FORMAT_LABELS}

# what review_status() reads of a post's review, for a script
_Window = namedtuple("_Window", ["started_at", "rounds_used"])


class ScriptError(Exception):
    """A request the API answers with 400 and this message (and `code`, for the panel's copy)."""

    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


def _text(value, limit):
    return UNSTORABLE.sub("", str(value or "")).strip()[:limit] if not isinstance(value, (dict, list)) else ""


def _body(value):
    """The document as the team wrote it, clean of anything Ops' editor doesn't write."""
    if not isinstance(value, str) or not value.strip():
        return ""
    if len(value) > MAX_BODY:
        raise ScriptError("The script is too long", code="too_long")
    body = nh3.clean(
        UNSTORABLE.sub("", value),
        tags=ALLOWED_TAGS,
        attributes=BODY_ATTRIBUTES,
        url_schemes=SAFE_PROTOCOLS,
        filter_style_properties=ALLOWED_STYLE_PROPERTIES,
    )
    # cleaning can make it longer (a bare "&" comes out as "&amp;"): what is kept has to fit next time too
    if len(body) > MAX_BODY:
        raise ScriptError("The script is too long", code="too_long")
    return body


def _whole(value, limit):
    """A text of the document, whole or refused."""
    text = _text(value, limit + 1)
    if len(text) > limit:
        raise ScriptError("The script is too long", code="too_long")
    return text


def _id(value):
    raw = str(value or "")
    return raw[:64] if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw) else uuid.uuid4().hex


def empty_content():
    return {
        "title": "",
        "details": {"format": "Reel", "network": "", "duration": "", "kind": "", "speaker": ""},
        "objective": "",
        "parts": [
            {
                "id": uuid.uuid4().hex,
                "label": label,
                "time": "",
                "voice": "",
                "screen": "",
                "visual": "",
            }
            for label in PARTS
        ],
        "questions": [],
        "boxes": {box: {"text": "", "client_visible": True} for box in BOXES},
    }


def clean_content(raw):
    """The script as the team sent it, kept to known fields and sizes; raises ScriptError."""
    if not isinstance(raw, dict):
        raise ScriptError("Invalid script")
    details = raw.get("details") if isinstance(raw.get("details"), dict) else {}
    kind = details.get("kind") or ""
    if kind not in KINDS:
        raise ScriptError("Invalid kind")
    parts = raw.get("parts") if isinstance(raw.get("parts"), list) else []
    questions = raw.get("questions") if isinstance(raw.get("questions"), list) else []
    if len(parts) > MAX_PARTS or len(questions) > MAX_QUESTIONS:
        raise ScriptError("Too many parts or questions", code="too_many")
    boxes = raw.get("boxes") if isinstance(raw.get("boxes"), dict) else {}
    return {
        "title": _text(raw.get("title"), LIMITS["title"]),
        "details": {
            "format": _text(details.get("format"), LIMITS["format"]),
            "network": _text(details.get("network"), LIMITS["network"]),
            "duration": _text(details.get("duration"), LIMITS["duration"]),
            "kind": kind,
            "speaker": _text(details.get("speaker"), LIMITS["speaker"]),
        },
        "objective": _text(raw.get("objective"), LIMITS["objective"]),
        # empty for a script written in boxes (an import, an older copy): the panel lays it out from them
        "body_html": _body(raw.get("body_html")),
        "parts": [
            {
                "id": _id(part.get("id")),
                "label": _text(part.get("label"), LIMITS["label"]),
                "time": _text(part.get("time"), LIMITS["time"]),
                "voice": _whole(part.get("voice"), LIMITS["voice"]),
                "screen": _whole(part.get("screen"), LIMITS["screen"]),
                "visual": _whole(part.get("visual"), LIMITS["visual"]),
            }
            for part in parts
            if isinstance(part, dict)
        ],
        "questions": [
            {"id": _id(question.get("id")), "text": _whole(question.get("text"), LIMITS["question"])}
            for question in questions
            if isinstance(question, dict)
        ],
        "boxes": {
            box: {
                "text": _whole(
                    (boxes.get(box) or {}).get("text") if isinstance(boxes.get(box), dict) else "", LIMITS["box"]
                ),
                "client_visible": bool((boxes.get(box) or {}).get("client_visible", True))
                if isinstance(boxes.get(box), dict)
                else True,
            }
            for box in BOXES
        },
    }


def missing(content, publish_date):
    """What a script still needs before it can go to the client (the panel shows the same). A post
    without a date never reaches the calendar, so the publish date is part of being ready."""
    out = []
    # the suggested title counts: naming every script by hand is what it saves the team
    if not (content.get("title") or content.get("auto_title")):
        out.append("title")
    if not publish_date:
        out.append("publish_date")
    parts = content.get("parts") or []
    if not parts or not parts[0].get("voice"):
        out.append("hook")
    elif any(not (part.get("voice") or part.get("screen") or part.get("visual")) for part in parts):
        out.append("voice")
    return out


def _issue_name(content, script_code, batch):
    return (content.get("title") or content.get("auto_title") or f"Guion {script_code} · {batch.title}")[:255]


def _state(project, name):
    return State.objects.filter(project=project, name__iexact=name).first()


def _state_after_script(project):
    """Where an approved script's post goes: "Producción", else the state after "Guion" in the
    project's order (a workspace whose client states come from a model project), else None."""
    state = _state(project, APPROVED_STATE)
    if state is not None:
        return state
    script = _state(project, SCRIPT_STATE)
    if script is None:
        return None
    return State.objects.filter(project=project, sequence__gt=script.sequence).order_by("sequence").first()


def _sync_labels(issue, content, before=None):
    """The post's network and format labels follow the script's details. A script names one network; the
    others the team put on the post are kept, and only the one it named before (`before`) goes."""
    details, was = content["details"], ((before or {}).get("details") or {})
    wanted = {details["network"], details["format"]} & (NETWORK_NAMES | FORMAT_NAMES)
    gone = {was.get("network")} - wanted
    if details["format"] in FORMAT_NAMES or was.get("format") in FORMAT_NAMES:
        # a post has one format
        gone |= FORMAT_NAMES - wanted
    managed = Label.objects.filter(project_id=issue.project_id, name__in=NETWORK_NAMES | FORMAT_NAMES)
    by_name = {label.name: label for label in managed}
    IssueLabel.objects.filter(issue=issue, label__in=managed, label__name__in=gone).delete(soft=False)
    have = set(IssueLabel.objects.filter(issue=issue, label__in=managed).values_list("label__name", flat=True))
    IssueLabel.objects.bulk_create(
        [
            IssueLabel(
                issue=issue,
                label=by_name[name],
                project_id=issue.project_id,
                workspace_id=issue.workspace_id,
                created_by_id=issue.updated_by_id,
                updated_by_id=issue.updated_by_id,
            )
            for name in wanted - have
            if name in by_name
        ],
        ignore_conflicts=True,
    )


# ---------------------------------------------------------------------------
# The team ("Guiones" tab)
# ---------------------------------------------------------------------------


def _client_ids(project_id):
    return set(
        ZilBrandClient.objects.filter(
            brand_project__project_id=project_id, user__isnull=False, kind=ZilBrandClient.CLIENT_KIND
        ).values_list("user_id", flat=True)
    )


def _open_comments(script, clients):
    """The client's comments on the copy they have (since it was sent), while it has changes."""
    if script.status != ZilScript.CHANGES or not clients:
        return 0
    sent = last_sent(script)
    comments = IssueComment.objects.filter(issue_id=script.issue_id, access="EXTERNAL", actor_id__in=clients)
    if sent is not None:
        comments = comments.filter(created_at__gte=sent.created_at)
    return comments.count()


# ---------------------------------------------------------------------------
# Versions (like a doc's version history)
# ---------------------------------------------------------------------------

COMPARED = ("title", "details", "objective", "parts", "questions", "boxes")


def _comparable(content):
    return {key: (content or {}).get(key) for key in COMPARED}


class _Unmarked(HTMLParser):
    """Reads a document back without the marks of its comments."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self.spans = []

    def handle_starttag(self, tag, attrs):
        if tag == "span":
            self.spans.append(any(name == "data-comment-id" for name, _ in attrs))
            if self.spans[-1]:
                return
        self.out.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag == "span" and self.spans and self.spans.pop():
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        self.out.append(data)

    def handle_entityref(self, name):
        self.out.append(f"&{name};")

    def handle_charref(self, name):
        self.out.append(f"&#{name};")


def _words(body):
    """The document without the marks of its comments."""
    reader = _Unmarked()
    reader.feed(body or "")
    reader.close()
    return "".join(reader.out)


def _read_out(content):
    """What is read out of the document: with these unchanged, the document still says the same."""
    content = content or {}
    boxes = content.get("boxes") or {}
    return (
        content.get("parts") or [],
        [question.get("text") for question in content.get("questions") or []],
        {box: (boxes.get(box) or {}).get("text") or "" for box in BOXES},
    )


def _same_text(before, after):
    """Whether a save changed nothing but which passages have a comment: that is no new text, neither for
    the history nor for whoever else is writing."""
    was, now = (before or {}).get("body_html"), _words((after or {}).get("body_html"))
    if _comparable(before) != _comparable(after):
        return False
    # the first document of a script written in boxes is those boxes laid out, unless it has a format of its own
    return _words(was) == now if was else set(re.findall(r"<([a-z0-9]+)", now)) <= LAID_OUT


def script_title(script):
    content = script.content or {}
    return content.get("title") or content.get("auto_title") or script.issue.name


def last_sent(script):
    return ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.SENT).order_by("-number").first()


def unsent_changes(script, sent=None):
    """Whether the text the team is editing differs from the copy the client has (never sent: no)."""
    if script.status == ZilScript.DRAFT:
        return False
    sent = sent if sent is not None else last_sent(script)
    return sent is None or _comparable(sent.content) != _comparable(script.content)


def _record_edit(script, content, user, window=""):
    """Keep the team's save in the history: one row per person and stretch of work (a save within
    EDIT_STRETCH minutes of their last one, with nothing sent nor saved by anyone else in between, updates
    that row). It says which of the person's windows it came from: see `_seen_before`."""
    if window:
        content = {**content, "window": window}
    since = timezone.now() - timedelta(minutes=ZilScriptVersion.EDIT_STRETCH)
    row = (
        ZilScriptVersion.objects.filter(script=script)
        .exclude(kind=ZilScriptVersion.ASIDE)
        .order_by("-created_at")
        .first()
    )
    if (
        row is not None
        and row.kind == ZilScriptVersion.EDIT
        and row.author_id == getattr(user, "id", None)
        and row.updated_at >= since
    ):
        row.content = content
        row.save(update_fields=["content", "updated_at"])
        return row
    return ZilScriptVersion.objects.create(
        script=script, kind=ZilScriptVersion.EDIT, content=content, author=user, created_by=user, updated_by=user
    )


def _author(user):
    if user is None:
        return None
    return (user.display_name or f"{user.first_name} {user.last_name}".strip() or user.email).strip()


def history(script):
    """The script's history, newest first: what was sent (v1, v2…) and the team's stretches of work."""
    rows = ZilScriptVersion.objects.filter(script=script).select_related("author")[:200]
    return [
        {
            "id": str(row.id),
            "kind": row.kind,
            "number": row.number,
            "author": _author(row.author),
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
            "content": row.content,
            "feedback": row.feedback or {},
        }
        for row in rows
    ]


def restore_version(script, version_id, user, window=""):
    """Put an earlier copy back as the text being edited. The current text is kept in the history
    first, so restoring never loses anything. Not sent to the client until the team sends it."""
    try:
        row = ZilScriptVersion.objects.filter(script=script, pk=uuid.UUID(str(version_id))).first()
    except ValueError:
        row = None
    if row is None:
        raise ScriptError("Version not found")
    with transaction.atomic():
        # by whoever wrote it, not by who restores over it
        last = (
            ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.EDIT).order_by("-created_at").first()
        )
        ZilScriptVersion.objects.create(
            script=script,
            kind=ZilScriptVersion.EDIT,
            content=script.content,
            author=last.author if last is not None and _same_text(last.content, script.content) else user,
            created_by=user,
            updated_by=user,
        )
        restored = clean_content(row.content)
        update_script(
            script,
            {**restored, "code": script.code, "publish_date": script.issue.target_date},
            user,
            record=False,
        )
        # the restored text is a step of its own in the history (and others' open panels see it)
        ZilScriptVersion.objects.create(
            script=script,
            kind=ZilScriptVersion.EDIT,
            content={**restored, "window": str(window or "")[:64]},
            author=user,
            created_by=user,
            updated_by=user,
        )
    return script


def _client_feedback(script, sent):
    """What the client asked for on the copy they reviewed, while the script has changes to make:
    the passages they quoted with their comment, and their answers to the script's questions."""
    if script.status != ZilScript.CHANGES or sent is None:
        return None
    feedback = sent.feedback or {}
    return {
        "version": sent.number,
        "comments": feedback.get("comments") or [],
        "answers": feedback.get("answers") or [],
    }


def _reference_reactions(script):
    """{link: reaction}: what the client said of each reference on the last copy they reviewed."""
    sent = (
        ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.SENT, feedback__has_key="reactions")
        .order_by("-number")
        .first()
    )
    return {item["link"]: item["reaction"] for item in (sent.feedback.get("reactions") or [])} if sent else {}


def outcome(issue):
    """How the script's post ended: "published", "unpublished" (written in a month before Ops kept the scripts,
    with no record of it going out) or None while it is still on its way."""
    if issue.state is not None and issue.state.group == "completed":
        return "published"
    return "unpublished" if issue.external_source == HISTORY_SOURCE else None


NOT_READ = object()


def team_script(script, clients=None, comments=None, loaded_at=None, check=NOT_READ):
    """A script for the panel. `comments` ({script id: [comment]}) when the caller already has them, and
    `loaded_at` when it read the script a while ago. The same with `check`, its review inside the team."""
    from plane.utils.zil_script_check import checks_of

    if check is NOT_READ:
        check = checks_of([script])[script.id]
    content = script.content or {}
    issue = script.issue
    sent = last_sent(script) if script.status == ZilScript.CHANGES else None
    return {
        "id": str(script.id),
        "issue_id": str(script.issue_id),
        "code": script.code,
        "title": content.get("title", ""),
        # what Claude suggests while the title is empty (the panel shows it until the team writes one)
        "auto_title": content.get("auto_title", ""),
        "details": content.get("details") or empty_content()["details"],
        "publish_date": issue.target_date.isoformat() if issue.target_date else None,
        "objective": content.get("objective", ""),
        "body_html": content.get("body_html", ""),
        "comments": (comments if comments is not None else comments_of([script])).get(script.id, []),
        "parts": content.get("parts") or [],
        "questions": content.get("questions") or [],
        "boxes": content.get("boxes") or empty_content()["boxes"],
        "status": script.status,
        "outcome": outcome(issue),
        "version": script.version,
        # edited after it reached the client: "Enviar" sends it as the next version
        "unsent_changes": unsent_changes(script),
        # where its review inside the team is, before the client gets it (None until someone asks for it)
        "check": check["now"],
        # who would get it if its review were asked for now: "agent", "approver" or None
        "next_reader": check["next"],
        "open_comments": _open_comments(script, clients if clients is not None else _client_ids(script.project_id)),
        # what they asked for, to read it next to the text (the same is in the post's comments)
        "client_feedback": _client_feedback(script, sent),
        # what the client thought of each reference video, shown on its cover
        "reference_reactions": _reference_reactions(script),
        # the post in Ops, where the client's comments and the team's answers are
        "issue_path": f"/{script.project.workspace.slug}/browse/{script.project.identifier}-{issue.sequence_id}/",
        # when the panel got this text; sent back with each save, so a save over another person's
        # newer edit is refused instead of overwriting it
        "loaded_at": (loaded_at or timezone.now()).isoformat(),
    }


def team_batch(batch, who=None):
    """`who`: the brand's reviewers, when the caller already has them."""
    # before reading: an edit that lands while this is put together is newer than what the panel gets
    loaded_at = timezone.now()
    clients = _client_ids(batch.project_id)
    scripts = list(
        ZilScript.objects.filter(batch=batch, issue__deleted_at__isnull=True).select_related(
            "issue__state", "project__workspace"
        )
    )
    comments = comments_of(scripts)
    from plane.utils.zil_script_check import checks_of
    from plane.utils.zil_shoots import batch_shoot

    checks = checks_of(scripts, who)
    shoot, pending = batch_shoot(batch)
    return {
        "id": str(batch.id),
        "title": batch.title,
        "created_at": batch.created_at.isoformat(),
        "scripts": [team_script(script, clients, comments, loaded_at, checks[script.id]) for script in scripts],
        # its tanda ("Armar tanda") and how many approved scripts are in no tanda yet
        "shoot": shoot,
        "approved_pending": pending,
    }


def _new_script(batch, position, user):
    project = batch.project
    code = f"{position + 1:02d}"
    content = empty_content()
    issue = Issue.objects.create(
        name=_issue_name(content, code, batch),
        project=project,
        workspace_id=project.workspace_id,
        state=_state(project, SCRIPT_STATE),
        created_by=user,
        updated_by=user,
    )
    return ZilScript.objects.create(
        batch=batch,
        project=project,
        issue=issue,
        position=position,
        code=code,
        content=content,
        created_by=user,
        updated_by=user,
    )


def create_batch(project, title, count, user):
    title = str(title or "").strip()[:255]
    if not title:
        raise ScriptError("The batch needs a name")
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_BATCH:
        raise ScriptError(f"Between 1 and {MAX_BATCH} scripts")
    with transaction.atomic():
        batch = ZilScriptBatch.objects.create(project=project, title=title, created_by=user, updated_by=user)
        for position in range(count):
            _new_script(batch, position, user)
    return batch


def imported_batch(project, import_id):
    """The tab an import was already saved as, if it was."""
    return ZilScriptBatch.objects.filter(project=project, pk=_import_pk(project, import_id)).first()


def _import_pk(project, import_id):
    return uuid.uuid5(project.id, f"zil-script-import:{import_id}")


def create_batch_from(project, title, drafts, user, import_id=None):
    """A tab made from an imported document ("Importar guiones"): one post per script, with its text,
    date and network/format labels already in place. Raises ScriptError.

    An import (`import_id`) is one tab: its id comes from the import's, so of two saves at once (a
    double click, a retry after a timeout that did save) the database takes one; the other raises
    IntegrityError and nothing of it stays."""
    title = _text(title, 255)
    if not title:
        raise ScriptError("The batch needs a name")
    if not isinstance(drafts, list) or not 1 <= len(drafts) <= MAX_BATCH:
        raise ScriptError(f"Between 1 and {MAX_BATCH} scripts")
    cleaned = []
    for draft in drafts:
        content = clean_content(draft)
        publish_date = draft.get("publish_date") if isinstance(draft, dict) else None
        try:
            publish_date = date.fromisoformat(str(publish_date)) if publish_date else None
        except ValueError as exc:
            raise ScriptError("Invalid publish date") from exc
        cleaned.append((content, publish_date))
    pk = _import_pk(project, import_id) if import_id else uuid.uuid4()
    with transaction.atomic():
        batch = ZilScriptBatch.objects.create(id=pk, project=project, title=title, created_by=user, updated_by=user)
        for position, (content, publish_date) in enumerate(cleaned):
            script = _new_script(batch, position, user)
            script.content = content
            script.save(update_fields=["content", "updated_at"])
            issue = script.issue
            issue.name = _issue_name(content, script.code, batch)
            issue.target_date = publish_date
            issue.save(update_fields=["name", "target_date", "updated_at"])
            _sync_labels(issue, content)
            _record_edit(script, content, user)
    return batch


def add_script(batch, user):
    with transaction.atomic():
        # one add at a time per tab: two at once would both read the same last position and code
        ZilScriptBatch.objects.select_for_update().filter(pk=batch.pk).first()
        last = ZilScript.objects.filter(batch=batch).aggregate(top=Max("position"))["top"]
        return _new_script(batch, 0 if last is None else last + 1, user)


def delete_script(script):
    """Remove a script that never reached the client, and its post (the batch created it and it
    holds nothing else). Once the client has seen it, it stays: raises ScriptError."""
    from plane.utils.zil_script_check import last_checks, left_out

    if script.status != ZilScript.DRAFT or script.sent_at is not None:
        raise ScriptError("A script already sent to the client can't be deleted", code="already_sent")
    if held([script.issue_id], DELETE):
        raise ScriptError(MESSAGES[DELETE], code=CODE)
    with transaction.atomic():
        # the script first, as a save does: one of the two waits instead of both
        now = ZilScript.objects.select_for_update().filter(pk=script.pk).first()
        if now is not None and (now.status != ZilScript.DRAFT or now.sent_at is not None):
            # it was being sent
            raise ScriptError("A script already sent to the client can't be deleted", code="already_sent")
        review = last_checks([script]).get(script.id)
        # the post goes to Ops' trash like any deleted work item; the script goes with it
        script.issue.delete()
        script.delete()
    if review is not None:
        left_out(review, script.project_id)


def rename_batch(batch, title, user):
    """Rename a tab. The posts of its scripts without a title of their own are named after it."""
    title = str(title or "").strip()[:255]
    if not title:
        raise ScriptError("The batch needs a name")
    with transaction.atomic():
        batch.title = title
        batch.updated_by = user
        batch.save(update_fields=["title", "updated_by", "updated_at"])
        for script in ZilScript.objects.filter(batch=batch, issue__deleted_at__isnull=True).select_related("issue"):
            if (script.content or {}).get("title"):
                continue
            script.issue.name = _issue_name(script.content or {}, script.code, batch)
            script.issue.updated_by = user
            script.issue.save(update_fields=["name", "updated_by", "updated_at"])
    return batch


class ScriptConflict(Exception):
    """Someone else saved the script after the text this save started from."""


def _seen_before(script, seen, user, window=""):
    """Whether the text changed somewhere else after `seen` (when the panel loaded it): another person of
    the team, or the same one in another `window`. Only text edits count: a client's review or a send
    doesn't touch what the team writes."""
    if not seen:
        return False
    from datetime import datetime

    try:
        loaded = datetime.fromisoformat(str(seen).replace("Z", "+00:00"))
    except ValueError:
        return False
    edits = ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.EDIT, updated_at__gt=loaded)
    return any(
        author_id != getattr(user, "id", None) or bool(window and there and there != window)
        for author_id, there in edits.values_list("author_id", "content__window")
    )


def _set_aside(script, content, user, seen):
    """Someone else saved first: what this person was writing goes to the history, to bring it back.
    `seen`: when the text they were writing over was loaded."""
    if user is None or _same_text((ZilScript.objects.get(pk=script.pk)).content, content):
        return
    content = {**content, "loaded_at": str(seen)}
    last = (
        ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.ASIDE, author=user)
        .order_by("-created_at")
        .first()
    )
    if last is not None and last.content.get("loaded_at") == content["loaded_at"]:
        # they went on writing over the same text before the other came in; any other is a text of its own
        last.content = content
        last.save(update_fields=["content", "updated_at"])
        return
    ZilScriptVersion.objects.create(
        script=script, kind=ZilScriptVersion.ASIDE, content=content, author=user, created_by=user, updated_by=user
    )


def update_script(script, data, user, record=True):
    """Save what the team wrote and keep the post in step: its name, date and network/format labels.
    The save goes to the script's history (`record`); the client keeps the copy they were sent.
    Raises ScriptConflict when someone else saved after the text this save started from."""
    content = carry_auto_title(script.content, clean_content(data))
    seen, window = data.get("loaded_at"), str(data.get("window") or "")[:64]
    # `only_marks`: they only commented, so there is no text of theirs to keep
    wrote = data.get("only_marks") is not True
    if _seen_before(script, seen, user, window):
        if wrote:
            _set_aside(script, content, user, seen)
        raise ScriptConflict()
    # a panel from before the document (open since the deploy) knows nothing of it: it leaves it out, or
    # sends it back as it came with the text it changed beside it
    kept = (script.content or {}).get("body_html", "")
    if "body_html" not in data or content["body_html"] == kept:
        content["body_html"] = kept if _read_out(script.content) == _read_out(content) else ""
    content = keep_filled_details(script.content, content, data.get("loaded_at"))
    # Claude, before the transaction (network calls): the empty "Ficha" fields once the script is
    # written, then a title while it has none (named with the filled sheet, so it isn't asked twice)
    # a comment changes only the marks, and opening an older script only lays it out: a script the client has
    # doesn't turn into a new version for that
    untouched = _comparable(script.content) == _comparable(content)
    if not untouched or (script.status == ZilScript.DRAFT and content["body_html"] == kept):
        if not {"hook", "voice"} & set(missing(content, True)):
            fill_details(script, content)
        refresh_auto_title(script, content)
    code = str(data.get("code") or script.code).strip()[:32]
    publish_date = data.get("publish_date")
    issue = script.issue
    script_date = issue.target_date
    if publish_date in (None, ""):
        issue.target_date = None
    elif hasattr(publish_date, "isoformat"):
        issue.target_date = publish_date
    else:
        from datetime import date

        try:
            issue.target_date = date.fromisoformat(str(publish_date))
        except ValueError as exc:
            raise ScriptError("Invalid publish date") from exc
    if issue.target_date != script_date and held([issue.id], MOVE):
        raise ScriptError(MESSAGES[MOVE], code=CODE)
    try:
        _write(script, content, code, script_date, seen, user, record, window)
    except ScriptConflict:
        # out of the transaction the conflict undoes
        if wrote:
            _set_aside(script, content, user, seen)
        raise
    return script


def _write(script, content, code, script_date, seen, user, record, window):
    from plane.utils.zil_script_check import keep_approval

    issue = script.issue
    with transaction.atomic():
        # Claude can take seconds: whoever saved meanwhile is there now, and the next save waits for this one
        now = ZilScript.objects.select_for_update().filter(pk=script.pk).first()
        if now is None:
            raise ScriptError("Script not found")
        if _seen_before(script, seen, user, window):
            raise ScriptConflict()
        before = now.content
        # the date and the number are the script's too, though they aren't in its text
        moved = now.code != code or script_date != issue.target_date
        script.content = content
        script.code = code
        script.updated_by = user
        script.save(update_fields=["content", "code", "updated_by", "updated_at"])
        issue.name = _issue_name(content, code, script.batch)
        issue.updated_by = user
        issue.save(update_fields=["name", "target_date", "updated_by", "updated_at"])
        _sync_labels(issue, content, before)
        if record and (moved or not _same_text(before, content)):
            _record_edit(script, content, user, window)
        keep_approval(script, before, user)


def notify_clients_scripts(project, batch, count):
    """The team sent scripts: the brand's clients get one email with the batch."""
    from plane.utils.agent_pipeline import notify

    mapping = _portal_mapping(project.id)
    if mapping is None or not count:
        return
    portal = ZilClientPortal.objects.filter(project=project).first()
    terms = []
    if portal and portal.change_rounds:
        rounds = portal.change_rounds
        terms.append(f"{rounds} {'ronda' if rounds == 1 else 'rondas'} de cambios por guion")
    if portal and portal.change_days:
        days = portal.change_days
        terms.append(f"{days} {'día hábil' if days == 1 else 'días hábiles'}")
    link = portal_url(f"{project.id}?scripts={batch.id}")
    for email in _clients_of(mapping):
        notify.send(
            email,
            f"Tenés {count} {'guion' if count == 1 else 'guiones'} para revisar en {project.name}",
            "Tenés guiones para revisar",
            [
                "Hola,",
                f"El equipo te mandó «{batch.title}» de {project.name}.",
                "Los revisás de a uno: aprobás, pedís cambios sobre la frase puntual o descartás.",
                f"Tenés {' y '.join(terms)}." if terms else "Contanos qué te parece cada uno.",
            ],
            "Revisar los guiones",
            link,
            signature=f"Equipo de {project.name}",
        )


def _name_untitled(batch, ids, user):
    """The client reads the title: an untitled script goes with a title drawn from its final text."""
    for script in ZilScript.objects.filter(batch=batch, issue__deleted_at__isnull=True).select_related(
        "issue", "project", "batch"
    ):
        content = dict(script.content or {})
        if str(script.id) not in ids or content.get("title"):
            continue
        before = content.get("auto_title")
        refresh_auto_title(script, content)
        if content.get("auto_title") == before:
            continue
        with transaction.atomic():
            # onto the text as it is now: someone may have saved while Claude was naming it
            now = ZilScript.objects.select_for_update().get(pk=script.pk).content or {}
            if now.get("title"):
                continue
            content = {**now, **{key: value for key, value in content.items() if key.startswith("auto_title")}}
            script.content = content
            script.save(update_fields=["content", "updated_at"])
            script.issue.name = _issue_name(content, script.code, batch)
            script.issue.updated_by = user
            script.issue.save(update_fields=["name", "updated_by", "updated_at"])


def send_scripts(batch, script_ids, user, seen=None, window=""):
    """Send the chosen ready scripts to the client: those never sent (v1) and those the team changed
    since the client's copy (the next version, whatever the client had decided). Each send freezes a
    copy: the client sees that, not the text the team keeps editing. A script with something the client
    asked for still to take care of stays (they may have asked after the panel loaded), and so does one whose
    text changed after the sender last saw it (`seen`: {script id: when their panel loaded it}). Returns how
    many went, and how many stayed for each reason: {to_fix, changed, missing, already, unapproved}: where someone
    approves the scripts, none goes without it. Raises ScriptError
    when the brand's portal is off, or when what the client asked for is why none went."""
    from plane.utils.zil_script_check import is_approved, last_checks, left_out, reviewers_of

    project = batch.project
    if _portal_mapping(project.id) is None:
        raise ScriptError("The client portal is off for this brand", code="portal_off")
    who = reviewers_of(project.id)
    ids = {str(value) for value in script_ids or []}
    _name_untitled(batch, ids, user)
    now = timezone.now()
    sent = 0
    sent_issues = []
    reviews = []
    with transaction.atomic():
        scripts = (
            ZilScript.objects.select_for_update(of=("self",))
            .filter(batch=batch, issue__deleted_at__isnull=True)
            .select_related("issue")
        )
        # with the scripts locked: a review the client is sending right now is either in, or waits
        chosen = [script for script in scripts if str(script.id) in ids]
        to_fix = set(waiting_for_fixes(chosen).values_list("script_id", flat=True))
        guion = _state(project, SCRIPT_STATE)
        # a post already in Metricool keeps its state, whatever happens to its script
        scheduled = held([script.issue_id for script in scripts], STATE)
        stayed = {"to_fix": len(to_fix), "changed": 0, "missing": 0, "already": 0, "unapproved": 0}
        checks = last_checks(chosen)
        for script in chosen:
            if script.id in to_fix:
                continue
            if _seen_before(script, (seen or {}).get(str(script.id)), user, window):
                stayed["changed"] += 1
                continue
            if missing(script.content or {}, script.issue.target_date):
                stayed["missing"] += 1
                continue
            sent_copy = last_sent(script)
            if script.status != ZilScript.DRAFT and not unsent_changes(script, sent_copy):
                stayed["already"] += 1
                continue
            if who.approver is not None and not is_approved(script, checks.get(script.id), who):
                stayed["unapproved"] += 1
                continue
            number = (sent_copy.number or 0) + 1 if sent_copy else 1
            ZilScriptVersion.objects.create(
                script=script,
                kind=ZilScriptVersion.SENT,
                number=number,
                content=script.content,
                author=user,
                created_by=user,
                updated_by=user,
            )
            # a script the client had approved or discarded goes back to them for this version
            if (
                script.status in (ZilScript.APPROVED, ZilScript.DISCARDED)
                and guion is not None
                and script.issue_id not in scheduled
            ):
                script.issue.state = guion
                script.issue.save(update_fields=["state", "updated_at"])
            script.version = number
            script.status = ZilScript.REVIEW
            # each copy gives the client their full time to review it (the rounds add up across copies)
            script.sent_at = now
            script.updated_by = user
            script.save(update_fields=["status", "version", "sent_at", "updated_by", "updated_at"])
            # the client decides again on a new version; what they had written and not sent goes on with it
            for verdict in ZilScriptVerdict.objects.filter(script=script):
                carry_over(verdict, sent_copy.content if sent_copy else {}, script.content or {})
                verdict.decision = ""
                if wrote(verdict):
                    verdict.save()
                else:
                    verdict.delete(soft=False)
            sent += 1
            sent_issues.append(script.issue)
            if script.id in checks:
                reviews.append(checks[script.id])
        if to_fix and not sent and not any(count for reason, count in stayed.items() if reason != "to_fix"):
            raise ScriptError("The client's comments come first", code="comments_open")
    # the post the client will read about has someone in charge: whoever sent it, unless it has one
    assign_if_unassigned(sent_issues, user)
    if sent:
        notify_clients_scripts(project, batch, sent)
    # sent while the agent was still on them: the rest of what was handed over isn't waiting for these any more
    for row in {row.asked: row for row in reviews if row.stage == row.AGENT}.values():
        left_out(row, project.id)
    return sent, stayed


# ---------------------------------------------------------------------------
# The client (portal)
# ---------------------------------------------------------------------------


def window(portal, script):
    """The script's rounds of changes left and until when, in the posts' terms (review_status)."""
    started = _Window(script.sent_at, script.rounds_used) if script.sent_at else None
    return review_status(portal, started)


def _paragraphs(text):
    return "".join(f"<p>{escape(line)}</p>" for line in str(text or "").splitlines() if line.strip())


def _links(text):
    items = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^https?://\S+$", line):
            items.append(
                f'<li><a href="{escape(line)}" target="_blank" rel="noopener noreferrer">{escape(line)}</a></li>'
            )
        else:
            items.append(f"<li>{escape(line)}</li>")
    return f"<ul>{''.join(items)}</ul>" if items else ""


def client_content(script, sent=None):
    """The copy the client reads: the latest one sent to them (never the text still being edited).
    A script never sent (a team member previewing) shows its current text."""
    sent = sent if sent is not None else last_sent(script)
    return (sent.content if sent is not None else script.content) or {}


# the id the post's copy has among what the client comments on
COPY = "copy"


def shown_copy(content):
    """The post's copy as the client reads it with the script ("" while the team hides it)."""
    box = ((content or {}).get("boxes") or {}).get("copy") or {}
    return str(box.get("text") or "").strip() if box.get("client_visible", True) else ""


def _read_parts(content):
    """What the client reads and comments on: the script's parts and, as one more, the post's copy."""
    parts, copy = (content or {}).get("parts") or [], shown_copy(content)
    return [*parts, {"id": COPY, "voice": copy}] if copy else parts


def approved_copies(issue_ids):
    """{post id: copy} of the posts whose script the client approved: the copy of the version they approved,
    never what the team went on writing. It goes out with the post, also when it was hidden in the script."""
    rows = ZilScriptVersion.objects.filter(
        script__issue_id__in=issue_ids,
        script__status=ZilScript.APPROVED,
        kind=ZilScriptVersion.SENT,
        number=F("script__version"),
    ).values_list("script__issue_id", "content__boxes__copy__text")
    return {issue_id: copy.strip() for issue_id, copy in rows if isinstance(copy, str) and copy.strip()}


def _what_changed(before, after):
    """{part id: {"new": true} | {field: text before}} for the parts of `after` that differ from `before`."""
    was, now = _read_parts(before), _read_parts(after)
    old = {part.get("id"): part for part in was}
    # one moved by cutting and pasting comes with another id: it is the part of the same name that is missing
    ids = {part.get("id") for part in now}
    gone = {}
    for part in was:
        if part.get("id") not in ids and part.get("label"):
            gone.setdefault(part["label"], part)
    changes = {}
    for part in now:
        previous = old.get(part.get("id")) or gone.pop(part.get("label"), None)
        if previous is None:
            changes[part["id"]] = {"new": True}
            continue
        fields = {
            field: previous.get(field) or ""
            for field in ("voice", "screen", "visual")
            if (previous.get(field) or "") != (part.get(field) or "")
        }
        if fields:
            changes[part["id"]] = fields
    return changes


# what the client can say of a reference video: its emoji and words, for the comment in Ops
REACTIONS = {
    "fire": "🔥 Me encanta",
    "like": "👍 Va",
    "laugh": "😂 Me divierte",
    "wow": "😮 Me sorprende",
    "doubt": "🤔 No sé",
    "dislike": "👎 No va",
}


def reference_lines(content):
    """The references the client sees, one per line as the team wrote them (none while hidden)."""
    box = ((content or {}).get("boxes") or {}).get("references") or {}
    if not box.get("client_visible", True):
        return []
    return [line.strip() for line in str(box.get("text") or "").splitlines() if line.strip()]


def client_script(script, portal=None, live=False):
    """A script as the client reads it: only what they see (no hidden box, no internal notes), from the
    copy they were sent. On v2 and later: what changed since the copy before and what they asked for
    on it. `live`: a team member previewing a script that was never sent sees its current text."""
    sent = None if live else last_sent(script)
    content = script.content if live or sent is None else sent.content
    content = content or {}
    details = content.get("details") or {}
    chips = [details.get("format"), details.get("network"), details.get("duration")]
    chips.append({"paid": "Pauta", "organic": "Orgánico"}.get(details.get("kind") or ""))
    if details.get("speaker"):
        chips.append(f"Habla {details['speaker']}")
    sections = []
    for box in BOXES:
        value = (content.get("boxes") or {}).get(box) or {}
        if not value.get("client_visible", True) or not str(value.get("text") or "").strip():
            continue
        html = _links(value["text"]) if box == "references" else _paragraphs(value["text"])
        section = {"id": f"{script.id}-{box}", "kind": box, "html": html}
        if box == "copy":
            # as it is written: the client comments on it like on any part
            section["text"] = shown_copy(content)
        if box == "references":
            # one per line, so the portal can play the video links in place
            section["lines"] = reference_lines(content)
        sections.append(section)
    return {
        "id": str(script.id),
        "code": script.code,
        "title": content.get("title") or content.get("auto_title") or script.issue.name,
        "details": [chip for chip in chips if chip],
        "objective": content.get("objective") or None,
        "parts": [
            {
                "id": part["id"],
                "label": part.get("label") or "",
                "time": part.get("time") or None,
                "voice": part.get("voice") or None,
                "screen": part.get("screen") or None,
                "visual": part.get("visual") or None,
            }
            for part in content.get("parts") or []
            if part.get("voice") or part.get("screen") or part.get("visual")
        ],
        "body_html": None,
        "questions": [question for question in content.get("questions") or [] if question.get("text")],
        "sections": sections,
        "waiting": script.status == ZilScript.REVIEW,
        "version": sent.number if sent is not None else script.version,
        # its own rounds of changes left and until when (each script has its own)
        "review": window(portal, script) if portal is not None and script.sent_at else None,
        **_previous(script, sent, content),
    }


def approved_script_of(issue):
    """The approved script of a post as the client read it (the copy they were sent, never the text the
    team keeps editing), for the post's page; None while the post has none or it is not approved."""
    script = ZilScript.objects.filter(issue=issue, status=ZilScript.APPROVED).select_related("issue").first()
    sent = last_sent(script) if script is not None else None
    if sent is None:
        return None
    shown = client_script(script)
    return {key: shown[key] for key in ("id", "code", "title", "details", "objective", "parts", "sections", "version")}


def _previous(script, sent, content):
    """On a copy after the first: the parts that changed, and what the client asked for, since the last one
    they reviewed."""
    if sent is None or not sent.number or sent.number < 2:
        return {"changes": {}, "previous_feedback": None}
    copies = list(
        ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.SENT, number__lt=sent.number).order_by(
            "-number"
        )
    )
    # the last one they reviewed (the team may have sent another before they looked), or the first of all
    before = next((copy for copy in copies if (copy.feedback or {}).get("decision")), copies[-1] if copies else None)
    if before is None:
        return {"changes": {}, "previous_feedback": None}
    feedback = before.feedback or {}
    return {
        "changes": _what_changed(before.content, content),
        "previous_feedback": {"version": before.number, **feedback} if feedback else None,
    }


def preview_scripts(project, batch_id):
    """What a team member previewing the portal sees of a batch: every live script, sent or not."""
    return ZilScript.objects.filter(project=project, batch_id=batch_id, issue__deleted_at__isnull=True).select_related(
        "issue", "batch"
    )


def client_scripts(project):
    """The scripts the client has seen: sent at least once, live."""
    return (
        ZilScript.objects.filter(project=project, issue__deleted_at__isnull=True, sent_at__isnull=False)
        .exclude(status=ZilScript.DRAFT)
        .select_related("issue", "batch")
    )


def _verdict_json(verdict):
    return {
        "decision": verdict.decision or None,
        "comments": verdict.comments or [],
        "answers": verdict.answers or {},
        "reactions": verdict.reactions or {},
        "reason": verdict.reason or "",
    }


def client_verdicts(scripts, user):
    """{script id: verdict}: the client's unsent decision on the scripts waiting for them, and what
    was already decided on the others (so they count as reviewed)."""
    out = {}
    mine = {str(v.script_id): v for v in ZilScriptVerdict.objects.filter(script__in=scripts, actor=user)}
    for script in scripts:
        key = str(script.id)
        if script.status == ZilScript.REVIEW:
            if key in mine:
                out[key] = _verdict_json(mine[key])
        else:
            out[key] = {"decision": script.status, "comments": [], "answers": {}, "reactions": {}, "reason": ""}
    return out


def clean_verdict(script, raw, content=None):
    """The client's decision, checked against the copy they were sent (its parts and questions); `content`:
    that copy, when it isn't the last one."""
    if not isinstance(raw, dict):
        raise ScriptError("Invalid verdict")
    decision = raw.get("decision") or ""
    if decision not in ("approved", "changes", "discarded", ""):
        raise ScriptError("Invalid decision")
    content = client_content(script) if content is None else content
    part_ids = {part["id"] for part in _read_parts(content)}
    question_ids = {question["id"] for question in content.get("questions") or []}
    comments = raw.get("comments") if isinstance(raw.get("comments"), list) else []
    if len(comments) > MAX_COMMENTS:
        raise ScriptError("Too many comments")
    answers = raw.get("answers") if isinstance(raw.get("answers"), dict) else {}
    reactions = raw.get("reactions") if isinstance(raw.get("reactions"), dict) else {}
    references = set(reference_lines(content))
    return {
        "decision": decision,
        "comments": [
            {
                "id": _id(comment.get("id")),
                "part_id": str(comment.get("part_id")),
                "quote": _text(comment.get("quote"), 500),
                # which of the times those words read in the part
                "nth": nth_of(comment.get("nth")),
                "text": _text(comment.get("text"), 5000),
            }
            for comment in comments
            if isinstance(comment, dict) and str(comment.get("part_id")) in part_ids and _text(comment.get("text"), 1)
        ],
        "answers": {key: _text(value, 2000) for key, value in answers.items() if key in question_ids},
        # only on the references of the copy they were sent
        "reactions": {
            key: value
            for key, value in reactions.items()
            if key in references and isinstance(value, str) and value in REACTIONS
        },
        "reason": _text(raw.get("reason"), 2000),
    }


def _said(text):
    """The words of a text, one after another: how it is laid out doesn't make it another text."""
    return f" {' '.join(re.findall(r'\w+', str(text or '').lower()))} "


def _part_text(part, labels=False):
    """What a part says; with the `labels` the portal writes, when the client selected over them."""
    fields = [("voice", ""), ("screen", "En pantalla: "), ("visual", "Imagen: ")]
    return "\n".join(f"{label if labels else ''}{part[key]}" for key, label in fields if part.get(key))


def _still_reads(quote, now, before):
    """Whether what the client marked in a part (`before`) reads in it `now`."""
    labels = bool(re.search(r"(en pantalla|imagen)\s*:", quote, re.I))
    text, was = _part_text(now, labels), _part_text(before or {}, labels)
    if text == was:
        return True
    words = _said(quote)
    if words.strip() and words in _said(text):
        return True
    # half a word, or an emoji: to the letter, unless they had marked whole words ("firma" is not in "confirmamos")
    whole = words.strip() and words in _said(was)
    return not whole and " ".join(quote.split()) in " ".join(text.split())


def _kept_questions(before, content):
    """The questions of `before` that `content` still asks: the same id with other words is another question."""
    was = {question["id"]: question.get("text") for question in (before or {}).get("questions") or []}
    return {q["id"] for q in content.get("questions") or [] if q["id"] in was and q.get("text") == was[q["id"]]}


def carry_over(verdict, before, content, late=()):
    """What the client wrote on a copy (`before`) goes on with the next one (`content`); what they decided is
    up to the caller. A comment stays on its part, without the words that aren't there any more; when the part
    itself is gone, it goes where its words went. `late`: comments that came in for the earlier copy."""
    parts = {part["id"]: part for part in _read_parts(content)}
    was = {part["id"]: part for part in _read_parts(before)}
    had = {comment.get("id") for comment in verdict.comments or []}
    comments = []
    for comment in [*(verdict.comments or []), *(item for item in late if item.get("id") not in had)]:
        own, quote = comment.get("part_id"), comment.get("quote") or ""
        if own in parts and quote and not _still_reads(quote, parts[own], was.get(own)):
            comment = {**comment, "quote": "", "nth": 0}
        elif own not in parts:
            # its part is gone: with its words, if they went whole to another one
            words = _said(quote)
            moved = next(
                (key for key, part in parts.items() if words.strip() and words in _said(_part_text(part))), None
            )
            comment = {**comment, "part_id": moved or next(iter(parts), ""), "quote": quote if moved else "", "nth": 0}
        comments.append(comment)
    verdict.comments = comments if parts else []
    questions = _kept_questions(before, content)
    verdict.answers = {key: value for key, value in (verdict.answers or {}).items() if key in questions}
    references = set(reference_lines(content))
    verdict.reactions = {key: value for key, value in (verdict.reactions or {}).items() if key in references}


def wrote(verdict):
    """Whether the client left anything on it besides a decision."""
    return bool(verdict.comments or verdict.answers or verdict.reactions or verdict.reason)


def keep_late(verdict, script, raw):
    """What the client wrote on a copy that is no longer the last (`raw`, as their page sent it): kept on the
    last one beside what they already have there, the newest over the oldest. Their decision there, if any,
    stands."""
    content = client_content(script)
    earlier = ZilScriptVersion.objects.filter(
        script=script, kind=ZilScriptVersion.SENT, number=raw["version"] if type(raw["version"]) is int else None
    ).first()
    before = (earlier.content if earlier is not None else None) or {}
    try:
        # checked against the copy they had in front
        data = clean_verdict(script, {**raw, "decision": ""}, before)
    except ScriptError:
        return
    kept = _kept_questions(before, content)
    answers = {key: value for key, value in data["answers"].items() if value and key in kept}
    verdict.reactions = {**(verdict.reactions or {}), **data["reactions"]}
    # why they were discarding it: there again if they still want to
    verdict.reason = verdict.reason or data["reason"]
    # what they already have on the last one isn't touched by the late one
    mine, answered = verdict.comments or [], verdict.answers or {}
    verdict.comments, verdict.answers = [], answers
    carry_over(
        verdict, before, content, [item for item in data["comments"] if item["id"] not in {c["id"] for c in mine}]
    )
    verdict.comments, verdict.answers = [*mine, *verdict.comments], {**answered, **verdict.answers}
    if wrote(verdict) or not verdict._state.adding:
        verdict.save()


def _comment(script, user, html):
    return IssueComment(
        issue_id=script.issue_id,
        project_id=script.project_id,
        workspace_id=script.issue.workspace_id,
        actor=user,
        access="EXTERNAL",
        comment_html=html,
        created_by_id=user.id,
    )


def _answers(content, answers):
    """[{question, answer}] for the questions of the copy the client answered."""
    questions = {q["id"]: q["text"] for q in (content or {}).get("questions") or []}
    return [
        {"question": questions[key], "answer": value} for key, value in answers.items() if key in questions and value
    ]


def _answers_html(content, answers):
    questions = {q["id"]: q["text"] for q in (content or {}).get("questions") or []}
    rows = [
        f"<li><strong>{escape(questions[key])}</strong> {escape(value)}</li>"
        for key, value in answers.items()
        if key in questions and value
    ]
    return f"<p>Respuestas:</p><ul>{''.join(rows)}</ul>" if rows else ""


def _reactions(content, reactions):
    """[{link, reaction}] in the order the team listed the references."""
    return [
        {"link": line, "reaction": reactions[line]}
        for line in reference_lines(content)
        if (reactions or {}).get(line) in REACTIONS
    ]


def _reactions_html(content, reactions):
    rows = [
        f"<li>{REACTIONS[item['reaction']]}: "
        f'<a href="{escape(link[0])}" target="_blank" rel="noopener noreferrer">{escape(item["link"])}</a></li>'
        for item in _reactions(content, reactions)
        if (link := re.search(r"https?://\S+", item["link"]))
    ]
    return f"<p>Referencias:</p><ul>{''.join(rows)}</ul>" if rows else ""


DECISIONS = {ZilScript.APPROVED: "aprobado", ZilScript.CHANGES: "con cambios", ZilScript.DISCARDED: "descartado"}


def _review_text(script, sent):
    """What the client wrote on a copy, for an agent to read; "" when they only decided."""
    feedback, content = sent.feedback, sent.content or {}
    said = [
        f"«{item['quote']}»: {item.get('text')}" if item.get("quote") else item.get("text")
        for item in feedback["comments"]
    ]
    said += [f"{item['question']} {item['answer']}" for item in feedback["answers"]]
    said += [feedback["reason"]]
    said = [line for line in said if line]
    if not said:
        return ""
    title = content.get("title") or content.get("auto_title") or script.issue.name
    said += [f"{REACTIONS[item['reaction']]}: {item['link']}" for item in feedback["reactions"]]
    return "\n".join([f"{script.code} · {title}: {DECISIONS[feedback['decision']]}", *(f"- {line}" for line in said)])


def send_review(portal, batch, user):
    """The client sends their review of a batch: each script they decided on, among those waiting.
    Returns {approved, changes, discarded}. Raises ScriptError when a change can't be asked for any
    more (rounds used or time over), before touching anything."""
    from plane.bgtasks.issue_activities_task import issue_activity
    from plane.bgtasks.zil_agent_events_task import dispatch_script_review

    project = batch.project
    counts = {"approved": 0, "changes": 0, "discarded": 0}
    comments = []
    lines = []
    copies = {}
    with transaction.atomic():
        scripts = list(
            ZilScript.objects.select_for_update()
            .filter(batch=batch, status=ZilScript.REVIEW, issue__deleted_at__isnull=True)
            .select_related("issue")
        )
        verdicts = {
            v.script_id: v for v in ZilScriptVerdict.objects.filter(script__in=scripts, actor=user).exclude(decision="")
        }
        if not verdicts:
            raise ScriptError("Nothing to send")
        for script in scripts:
            verdict = verdicts.get(script.id)
            if verdict is None:
                continue
            if verdict.decision == "changes" and not window(portal, script)["open"]:
                raise ScriptError(f"No more changes can be asked for on {script.code}", code="changes_closed")
            if verdict.decision == "changes" and not (
                verdict.comments or any(str(v).strip() for v in (verdict.answers or {}).values())
            ):
                raise ScriptError(f"Say what to change on {script.code}", code="changes_empty")
            if verdict.decision == "discarded" and not (verdict.reason or "").strip():
                raise ScriptError(f"Say why {script.code} doesn't work", code="reason_missing")
        approved_state = _state_after_script(project)
        discarded_state = _state(project, DISCARDED_STATE)
        scheduled = held([script.issue_id for script in scripts], STATE)
        for script in scripts:
            verdict = verdicts.get(script.id)
            if verdict is None:
                continue
            sent = last_sent(script)
            content = client_content(script, sent)
            title = content.get("title") or content.get("auto_title") or script.issue.name
            answers = _answers_html(content, verdict.answers or {})
            references = _reactions_html(content, verdict.reactions or {})
            # what the client said stays on the copy they reviewed (the next version shows it to them)
            if sent is not None:
                sent.feedback = {
                    "decision": verdict.decision,
                    "comments": [
                        {key: c.get(key) for key in ("part_id", "quote", "text", *(["nth"] if c.get("nth") else []))}
                        for c in verdict.comments or []
                    ],
                    "answers": _answers(content, verdict.answers or {}),
                    "reactions": _reactions(content, verdict.reactions or {}),
                    # one kept from when they were going to discard it says nothing of another decision
                    "reason": verdict.reason if verdict.decision == "discarded" else "",
                }
                sent.save(update_fields=["feedback", "updated_at"])
                copies[script.id] = sent
            # also on one they discarded: the team may bring it back
            if sent is not None:
                keep_client_comments(script, sent, user)
            for item in verdict.comments or []:
                quote = escape(item.get("quote") or "")
                said = f"<p><strong>«{quote}»</strong></p>" if quote else ""
                comments.append(_comment(script, user, f"{said}{_paragraphs(item.get('text'))}"))
            if verdict.decision == "approved":
                script.status = ZilScript.APPROVED
                if approved_state is not None and script.issue_id not in scheduled:
                    script.issue.state = approved_state
                    script.issue.save(update_fields=["state", "updated_at"])
                comments.append(
                    _comment(
                        script,
                        user,
                        f"<p><strong>Guion aprobado</strong> (versión {script.version})</p>{answers}{references}",
                    )
                )
            elif verdict.decision == "changes":
                script.status = ZilScript.CHANGES
                script.rounds_used += 1
                if answers:
                    comments.append(_comment(script, user, answers))
                if references:
                    comments.append(_comment(script, user, references))
            else:
                script.status = ZilScript.DISCARDED
                if discarded_state is not None and script.issue_id not in scheduled:
                    script.issue.state = discarded_state
                    script.issue.save(update_fields=["state", "updated_at"])
                comments.append(
                    _comment(
                        script,
                        user,
                        f"<p><strong>Guion descartado</strong></p>{_paragraphs(verdict.reason)}{references}",
                    )
                )
            counts[verdict.decision] += 1
            lines.append(f"{script.code} · {title}: {verdict.decision}")
            script.updated_by = user
            script.save(update_fields=["status", "rounds_used", "updated_by", "updated_at"])
        for comment in comments:
            comment.save(created_by_id=user.id)
        ZilScriptVerdict.objects.filter(pk__in=[v.pk for v in verdicts.values()]).delete(soft=False)
    # Ops shows each comment like any other; the team hears the review once (below), not per comment
    ids = [str(comment.id) for comment in comments]
    for comment in comments:
        issue_activity.delay(
            type="comment.activity.created",
            requested_data=json.dumps(
                {
                    "id": str(comment.id),
                    "comment_html": comment.comment_html,
                    "zil_round": {"first": False, "comments": ids},
                },
                cls=DjangoJSONEncoder,
            ),
            actor_id=str(user.id),
            issue_id=str(comment.issue_id),
            project_id=str(project.id),
            current_instance=None,
            epoch=int(timezone.now().timestamp()),
        )
    if comments:
        # the notice opens the first script that needs work (else the first one reviewed)
        reviewed = [script for script in scripts if script.id in verdicts]
        target = next((script for script in reviewed if verdicts[script.id].decision == "changes"), reviewed[0])
        notify_team_of_script_review(
            batch, user, counts, target, next((c for c in comments if c.issue_id == target.issue_id), comments[0])
        )
        if target.id in copies:
            said = [_review_text(script, copies[script.id]) for script in reviewed if script.id in copies]
            dispatch_script_review(user, target, copies[target.id].id, "\n\n".join(filter(None, said)))
    return counts


def scripts_path(project, script=None):
    """The brand's "Guiones" tab, on a script when given (the panel keeps the script in the URL)."""
    path = f"/{project.workspace.slug}/projects/{project.id}/scripts"
    return f"{path}?script={script.id}" if script is not None else path


def scripts_url(project, script=None):
    base = (settings.WEB_URL or settings.APP_BASE_URL or "").rstrip("/")
    return f"{base}{scripts_path(project, script)}"


def notify_team_of_script_review(batch, author, counts, script, first):
    """A client sent their review of a batch: one notice per person and one email for the whole
    review. Both open the "Guiones" tab on `script` (the first that needs changes, else the first
    reviewed), whose post and comment `first` the inbox card shows."""
    from plane.utils.agent_pipeline import notify

    mapping = _portal_mapping(batch.project_id)
    if mapping is None:
        return
    project = mapping.project
    issue = Issue.objects.select_related("state").get(pk=script.issue_id)
    name = (author.display_name or author.first_name or author.email).strip()
    several = {key: "" if count == 1 else "s" for key, count in counts.items()}
    summary = (
        f"{counts['approved']} aprobado{several['approved']} · {counts['changes']} con cambios · "
        f"{counts['discarded']} descartado{several['discarded']}"
    )
    title = f"{name} (cliente) revisó «{batch.title}»"
    url = scripts_url(project, script)
    for user in _team_to_notify(mapping):
        Notification.objects.create(
            workspace_id=project.workspace_id,
            project_id=project.id,
            entity_identifier=issue.id,
            entity_name="issue",
            title=title,
            message_html=f"<p>{escape(summary)}</p>",
            message_stripped=summary,
            sender="in_app:issue_activities:comment",
            triggered_by=author,
            receiver=user,
            data={
                # the web inbox opens the scripts tab on this script instead of the post
                "zil_scripts": {
                    "batch_id": str(batch.id),
                    "script_id": str(script.id),
                    "path": scripts_path(project, script),
                },
                "issue": {
                    "id": str(issue.id),
                    "name": issue.name,
                    "identifier": project.identifier,
                    "sequence_id": issue.sequence_id,
                    "state_name": issue.state.name if issue.state else None,
                    "state_group": issue.state.group if issue.state else None,
                },
                "issue_activity": {
                    "id": str(first.id),
                    "verb": "created",
                    "field": "comment",
                    "actor": str(author.id),
                    "new_value": first.comment_html,
                    "old_value": None,
                    "issue_comment": str(first.id),
                },
            },
        )
        notify.send(
            user.email,
            title,
            f"Revisión de guiones en {project.name}",
            [
                notify.greeting(user),
                f"{name} revisó «{batch.title}»: {summary}.",
                "Los cambios llegan como comentarios en cada publicación, con la frase citada.",
            ],
            "Ver los guiones",
            url,
        )
