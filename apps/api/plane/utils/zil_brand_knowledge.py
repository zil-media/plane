# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The knowledge of a brand ("Conocimiento"): what was already said, by whom, when and in which words.

Every rule on who may write what is here, for people (the "Marca" tab) and for agents (the API) alike:
an agent only writes what someone said, with their literal words, and never touches what a person wrote."""

from datetime import timezone as utc_timezone

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from plane.app.permissions import ROLE
from plane.db.models import (
    IssueComment,
    ProjectMember,
    ZilBrandClient,
    ZilBrandKnowledge,
    ZilBrandPass,
    ZilBrandProject,
    ZilScript,
    ZilScriptComment,
    ZilScriptVersion,
)
from plane.utils.zil_agents import is_agent
from plane.utils.zil_brand_files import files_of
from plane.utils.zil_client_portal import comment_text
from plane.utils.zil_publications import TZ
from plane.utils.zil_script_comments import name_of, uuid_of
from plane.utils.zil_script_text import plain, script_text
from plane.utils.zil_scripts import UNSTORABLE, scripts_path

LIMITS = {"text": 600, "quote": 3000, "said_by": 255, "source_ref": 120, "source_label": 200}
LIMITS |= {"reason": 600, "note": 600}
# what is in Ops, so Ops checks that the words read there
IN_OPS = (ZilBrandKnowledge.SCRIPT, ZilBrandKnowledge.PUBLICATION)


class KnowledgeError(Exception):
    """A request the API answers with this message, code and status."""

    def __init__(self, message, code, status=400, **extra):
        super().__init__(message)
        self.body = {"error": message, "code": code, **extra}
        self.status = status


# ---------------------------------------------------------------------------
# What is written
# ---------------------------------------------------------------------------


def _text(data, key):
    """A text as it was sent: whole, or refused."""
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise KnowledgeError(f"{key} must be a text", "invalid")
    text = UNSTORABLE.sub("", value).strip()
    if len(text) > LIMITS[key]:
        raise KnowledgeError(f"{key} is too long (up to {LIMITS[key]})", "too_long")
    return text


def _wording(data, required=True):
    """The topic, the text and whether it is fixed: what can be corrected later."""
    out = {}
    if required or "topic" in data:
        if data.get("topic") not in ZilBrandKnowledge.TOPICS:
            raise KnowledgeError(f"topic must be one of {', '.join(ZilBrandKnowledge.TOPICS)}", "invalid")
        out["topic"] = data["topic"]
    if required or "text" in data:
        out["text"] = _text(data, "text")
        if not out["text"]:
            raise KnowledgeError("Write what is known", "text_missing")
    if required or "fixed" in data:
        if not isinstance(data.get("fixed", False), bool):
            raise KnowledgeError("fixed must be true or false", "invalid")
        out["fixed"] = data.get("fixed", False)
    return out


def _said_on(data):
    value = data.get("said_on")
    if value in (None, ""):
        return None
    try:
        day = parse_date(str(value))
    except ValueError:
        day = None
    if day is None or day > timezone.localdate(timezone=TZ):
        raise KnowledgeError("said_on must be a past date (YYYY-MM-DD)", "invalid")
    return day


def _of_brand(zil_brand_id, path):
    """The filter for what belongs to a brand, in any workspace: `path` goes to the project."""
    return Q(
        **{
            f"{path}__zil_brand__zil_brand_id": zil_brand_id,
            f"{path}__zil_brand__kind": ZilBrandProject.BRAND_KIND,
            f"{path}__zil_brand__deleted_at__isnull": True,
        }
    )


def _said_in(zil_brand_id, kind, pk):
    """[(text, whether it is the client's)] of a comment or a script of this brand; None when it isn't one."""
    if kind == "comment":
        comment = ZilScriptComment.objects.filter(_of_brand(zil_brand_id, "script__project"), pk=pk).first()
        if comment is not None:
            return [(comment.text, comment.from_client), (comment.quote, False)]
        comment = IssueComment.objects.filter(_of_brand(zil_brand_id, "project"), pk=pk).first()
        if comment is not None:
            by_client = ZilBrandClient.objects.filter(
                brand_project__project_id=comment.project_id,
                kind=ZilBrandClient.CLIENT_KIND,
                user_id=comment.actor_id,
            )
            return [(comment_text(comment), by_client.exists())]
        return None
    script = ZilScript.objects.filter(_of_brand(zil_brand_id, "project"), pk=pk).first()
    if script is None:
        return None
    found = [(script_text(script.content), False)]
    for sent in ZilScriptVersion.objects.filter(script=script, kind=ZilScriptVersion.SENT):
        feedback = sent.feedback or {}
        said = [feedback.get("reason"), *(item.get("answer") for item in feedback.get("answers") or [])]
        said += [item.get("text") for item in feedback.get("comments") or []]
        found += [(script_text(sent.content), False), *((text, True) for text in said)]
    return found


def _check_file(zil_brand_id, ref, user):
    """That the file is one of the brand's. Its words are for whoever reads it to quote well: Ops doesn't."""
    slugs = ProjectMember.objects.filter(_of_brand(zil_brand_id, "project"), member=user, is_active=True)
    for slug in slugs.values_list("workspace__slug", flat=True).distinct():
        found = files_of(slug, zil_brand_id, user)
        if found["unavailable"]:
            raise KnowledgeError("The brand's files can't be checked now", "files_unavailable", 503)
        if any(file["ref"] == ref for file in found["files"]):
            return
    raise KnowledgeError("source_ref must be a file of this brand (file:<id>, asset:<id>)", "source_not_found", 422)


def _agent_source(zil_brand_id, data, quote, user):
    """(where an agent read it, whether the client said it). What is in Ops is looked up: it is this
    brand's and says those words."""
    source, ref = data.get("source"), _text(data, "source_ref")
    if source not in ZilBrandKnowledge.SOURCES or source == ZilBrandKnowledge.TEAM:
        raise KnowledgeError(
            "Say where it was said: script, publication, whatsapp, call or file", "source_missing", 422
        )
    kind, _, key = ref.partition(":")
    by_client = data.get("side") == ZilBrandKnowledge.CLIENT
    if source in IN_OPS or kind in ("comment", "script"):
        found = _said_in(zil_brand_id, kind, uuid_of(key)) if kind in ("comment", "script") and uuid_of(key) else None
        if found is None:
            raise KnowledgeError(
                "source_ref must be a comment or a script of this brand (comment:<id>, script:<id>)",
                "source_not_found",
                422,
            )
        reads = [client for text, client in found if plain(quote) in plain(text)]
        if not reads:
            raise KnowledgeError("Those words don't read there: quote them as they are", "quote_not_found", 422)
        by_client = by_client and any(reads)
    elif source == ZilBrandKnowledge.FILE:
        _check_file(zil_brand_id, ref, user)
    return {"source": source, "source_ref": ref, "source_label": _text(data, "source_label")}, by_client


def _fields(zil_brand_id, data, user):
    """(what a new fact is made of, whether the client said it)."""
    side = data.get("side") or (None if is_agent(user) else ZilBrandKnowledge.TEAM)
    if side not in ZilBrandKnowledge.SIDES:
        raise KnowledgeError("side must be client or team", "invalid")
    fields = {
        **_wording(data),
        "side": side,
        "said_by": _text(data, "said_by"),
        "said_on": _said_on(data),
        "quote": _text(data, "quote"),
    }
    if not is_agent(user):
        if side == ZilBrandKnowledge.TEAM and not fields["said_by"]:
            fields["said_by"] = name_of(user)[: LIMITS["said_by"]]
        return {**fields, "source": ZilBrandKnowledge.TEAM}, side == ZilBrandKnowledge.CLIENT
    if not fields["quote"]:
        raise KnowledgeError("Quote the literal words", "quote_missing", 422)
    if fields["said_on"] is None and data.get("source") != ZilBrandKnowledge.FILE:
        raise KnowledgeError("Say when it was said (said_on)", "said_on_missing", 422)
    source, by_client = _agent_source(zil_brand_id, data, fields["quote"], user)
    return {**fields, **source}, by_client


def _new_id(data):
    pk = uuid_of(data.get("id"))
    if pk is None:
        raise KnowledgeError("id must be a uuid", "invalid")
    return pk


def _already(zil_brand_id, pk):
    """The fact of that id, when a retry sends it again."""
    row = ZilBrandKnowledge.objects.filter(pk=pk).first()
    if row is not None and row.zil_brand_id != zil_brand_id:
        raise KnowledgeError("That id is taken", "id_taken", 409)
    return row


def _insert(row):
    # by itself, so a retry that got in first doesn't undo what is around it
    with transaction.atomic():
        row.save(force_insert=True, disable_auto_set_user=True)


def add(zil_brand_id, data, user):
    """(the fact, whether it is new): the same id sent twice is kept once."""
    pk = _new_id(data)
    row = _already(zil_brand_id, pk)
    if row is not None:
        # saved but the answer got lost, and they went on writing before trying again: what they say now holds
        wording = _wording(data)
        mine = row.created_by_id == user.id and row.status == ZilBrandKnowledge.CURRENT and row.updated_by_id is None
        if mine and any(getattr(row, key) != value for key, value in wording.items()):
            row = correct(zil_brand_id, pk, wording, user)
        return row, False
    fields, _ = _fields(zil_brand_id, data, user)
    row = ZilBrandKnowledge(id=pk, zil_brand_id=zil_brand_id, created_by=user, **fields)
    try:
        _insert(row)
    except IntegrityError:
        found = _already(zil_brand_id, pk)
        if found is None:
            raise
        return found, False
    return row, True


# ---------------------------------------------------------------------------
# What changes
# ---------------------------------------------------------------------------


def _locked(zil_brand_id, pk):
    row = (
        ZilBrandKnowledge.objects.select_for_update(of=("self",))
        .select_related("created_by", "updated_by", "ended_by")
        .filter(zil_brand_id=zil_brand_id, pk=pk)
        .first()
    )
    if row is None:
        raise KnowledgeError("Not found", "knowledge_missing", 404)
    return row


def _open(row):
    if row.status != ZilBrandKnowledge.CURRENT:
        raise KnowledgeError("It was already closed", "knowledge_closed", 409)


def _by_a_person(row):
    """Whether a person wrote it, corrected it, brought it back or closed it: from then on it is theirs."""
    return not is_agent(row.created_by) or any(
        user is not None and not is_agent(user) for user in (row.updated_by, row.ended_by)
    )


def _not_a_persons(row, user):
    if is_agent(user) and _by_a_person(row):
        raise KnowledgeError("A person wrote it: only people change it", "written_by_person", 403)


def _save(row, user, *fields):
    row.updated_by = user
    row.save(update_fields=[*fields, "updated_by", "updated_at"], disable_auto_set_user=True)


def _close(row, status, user, reason):
    row.status, row.ended_at, row.ended_by, row.ended_reason = status, timezone.now(), user, reason
    _save(row, user, "status", "replaced_by", "ended_at", "ended_by", "ended_reason")


def correct(zil_brand_id, pk, data, user):
    """Its wording: the quote and where it came from never change. `was`: how what changes read for whoever
    corrects it. Another person's correction made meanwhile isn't written over."""
    fields = _wording(data, required=False)
    was = data.get("was") if isinstance(data, dict) else None
    with transaction.atomic():
        row = _locked(zil_brand_id, pk)
        _open(row)
        _not_a_persons(row, user)
        if isinstance(was, dict) and any(key in was and getattr(row, key) != was[key] for key in fields):
            raise KnowledgeError("Someone corrected it meanwhile", "knowledge_closed", 409)
        for key, value in fields.items():
            setattr(row, key, value)
        if fields:
            _save(row, user, *fields)
    return row


def replace(zil_brand_id, pk, data, user):
    """(the new fact, whether it is new): what is known now, in place of what was."""
    new_id, reason = _new_id(data), _text(data, "reason")
    with transaction.atomic():
        old = _locked(zil_brand_id, pk)
        if old.replaced_by_id == new_id:
            return old.replaced_by, False
        _open(old)
        if _already(zil_brand_id, new_id) is not None:
            raise KnowledgeError("That id is taken", "id_taken", 409)
        fields, by_client = _fields(zil_brand_id, data, user)
        if is_agent(user) and _by_a_person(old):
            # the one thing that takes over what a person wrote: the client saying something else after it
            since = old.said_on or timezone.localdate(old.created_at, timezone=TZ)
            if old.updated_by is not None and not is_agent(old.updated_by):
                # they corrected it, or brought it back, knowing what had been said until then
                since = max(since, timezone.localdate(old.updated_at, timezone=TZ))
            if not by_client or fields["said_on"] is None or fields["said_on"] < since:
                raise KnowledgeError(
                    f"A person wrote or corrected it: only something the client said on {since} or later replaces it",
                    "written_by_person",
                    403,
                )
        row = ZilBrandKnowledge(id=new_id, zil_brand_id=zil_brand_id, created_by=user, **fields)
        try:
            _insert(row)
        except IntegrityError as exc:
            raise KnowledgeError("That id is taken", "id_taken", 409) from exc
        old.replaced_by = row
        _close(old, ZilBrandKnowledge.REPLACED, user, reason)
    return row, True


def retire(zil_brand_id, pk, data, user):
    reason = _text(data, "reason")
    with transaction.atomic():
        row = _locked(zil_brand_id, pk)
        _open(row)
        _not_a_persons(row, user)
        _close(row, ZilBrandKnowledge.RETIRED, user, reason)
    return row


def restore(zil_brand_id, pk, user):
    """Bring back a retired one. Only people do."""
    with transaction.atomic():
        row = _locked(zil_brand_id, pk)
        if is_agent(user):
            raise KnowledgeError("Only a person brings it back", "written_by_person", 403)
        if row.status == ZilBrandKnowledge.REPLACED:
            raise KnowledgeError("Another one took its place", "knowledge_closed", 409)
        if row.status == ZilBrandKnowledge.RETIRED:
            row.status, row.ended_at, row.ended_by, row.ended_reason = ZilBrandKnowledge.CURRENT, None, None, ""
            _save(row, user, "status", "ended_at", "ended_by", "ended_reason")
    return row


def backing(zil_brand_id, ids):
    """The facts a comment says it rests on: current ones of this brand."""
    if not isinstance(ids, (list, type(None))):
        raise KnowledgeError("knowledge must be a list of ids", "invalid")
    wanted = {str(value) for value in ids or []}
    rows = list(
        ZilBrandKnowledge.objects.filter(
            zil_brand_id=zil_brand_id,
            status=ZilBrandKnowledge.CURRENT,
            pk__in=[pk for pk in map(uuid_of, wanted) if pk],
        )
    )
    if len(rows) != len(wanted):
        raise KnowledgeError("Only current knowledge of this brand backs a comment", "knowledge_not_current", 422)
    return rows


# ---------------------------------------------------------------------------
# How it is read
# ---------------------------------------------------------------------------


def _iso(value):
    return value.isoformat() if value else None


def _paths(rows, user):
    """{source_ref: where it opens in Ops} for what `user` can open: the brand is in several workspaces,
    and nobody gets a link into one they aren't in."""
    refs, files = {}, []
    for row in rows:
        kind, _, key = row.source_ref.partition(":")
        if row.source == ZilBrandKnowledge.FILE:
            files.append(row)
        if kind in ("comment", "script") and uuid_of(key):
            refs.setdefault(kind, {})[uuid_of(key)] = row.source_ref
    if not refs and not files:
        return {}
    mine = ProjectMember.objects.filter(member=user, is_active=True, role__gte=ROLE.MEMBER.value).values("project_id")
    comments, out = refs.get("comment", {}), {}
    for script in ZilScript.objects.filter(
        pk__in=refs.get("script", {}), project__in=mine, issue__deleted_at__isnull=True
    ).select_related("project__workspace"):
        out[refs["script"][script.id]] = scripts_path(script.project, script)
    for comment in ZilScriptComment.objects.filter(
        pk__in=comments, script__project__in=mine, script__issue__deleted_at__isnull=True
    ).select_related("script__project__workspace"):
        out[comments[comment.id]] = scripts_path(comment.script.project, comment.script)
    for comment in IssueComment.objects.filter(
        pk__in=comments, project__in=mine, issue__deleted_at__isnull=True
    ).select_related("issue", "project__workspace"):
        out[comments[comment.id]] = issue_path(comment.project, comment.issue)
    if files:
        brand = ZilBrandProject.objects.filter(
            zil_brand_id=files[0].zil_brand_id, kind=ZilBrandProject.BRAND_KIND, project__in=mine
        )
        found = brand.select_related("project__workspace").first()
        if found is not None:
            path = f"/{found.project.workspace.slug}/projects/{found.project_id}/brand/assets"
            out |= {row.source_ref: path for row in files}
    return out


def issue_path(project, issue):
    return f"/{project.workspace.slug}/browse/{project.identifier}-{issue.sequence_id}/"


def _before(row, replaced):
    """The chain a fact took the place of, newest first."""
    out = []
    while (row := replaced.get(row.id)) is not None:
        out.append(
            {
                "id": str(row.id),
                "text": row.text,
                "quote": row.quote,
                "said_by": row.said_by,
                "said_on": _iso(row.said_on),
                "source": row.source,
                "source_label": row.source_label,
                "ended_at": _iso(row.ended_at),
                "ended_by": name_of(row.ended_by) or None,
                "ended_reason": row.ended_reason,
            }
        )
    return out


def items_of(zil_brand_id, user):
    """{fact id: item} of everything the brand has, replaced ones included."""
    rows = list(ZilBrandKnowledge.objects.filter(zil_brand_id=zil_brand_id).select_related("created_by", "ended_by"))
    replaced = {row.replaced_by_id: row for row in rows if row.replaced_by_id}
    paths = _paths(rows, user)
    return {
        row.id: {
            "id": str(row.id),
            "topic": row.topic,
            "text": row.text,
            "fixed": row.fixed,
            "side": row.side,
            "said_by": row.said_by,
            "said_on": _iso(row.said_on),
            "quote": row.quote,
            "source": row.source,
            "source_label": row.source_label,
            "source_ref": row.source_ref,
            "source_path": paths.get(row.source_ref),
            "status": row.status,
            "author": {
                "id": str(row.created_by_id) if row.created_by_id else None,
                "name": name_of(row.created_by),
                "agent": is_agent(row.created_by),
            },
            # wrote it, corrected it or brought it back: an agent only changes it with something said later
            "by_person": _by_a_person(row),
            "created_at": row.created_at.isoformat(),
            "previous": _before(row, replaced),
            "ended_at": _iso(row.ended_at),
            "ended_by": name_of(row.ended_by) or None,
            "ended_reason": row.ended_reason,
        }
        for row in rows
    }


def knowledge_of(zil_brand_id, user):
    items = items_of(zil_brand_id, user).values()
    return {
        "items": [item for item in items if item["status"] == ZilBrandKnowledge.CURRENT],
        "retired": sorted(
            (item for item in items if item["status"] == ZilBrandKnowledge.RETIRED),
            key=lambda item: item["ended_at"],
            reverse=True,
        ),
        "pass": pass_json(pass_of(zil_brand_id)),
        "can_edit": True,
    }


# ---------------------------------------------------------------------------
# How far the agent has read
# ---------------------------------------------------------------------------


def pass_of(zil_brand_id):
    return ZilBrandPass.objects.filter(zil_brand_id=zil_brand_id).select_related("by").first()


def pass_json(row):
    return {"read_until": row.read_until.isoformat(), "by": name_of(row.by), "note": row.note} if row else None


def moment(value, key):
    """An ISO moment someone sent, or refused."""
    try:
        at = parse_datetime(str(value))
    except ValueError:
        at = None
    if at is None:
        raise KnowledgeError(f"{key} must be a date and time in ISO 8601", "invalid")
    return at if timezone.is_aware(at) else at.replace(tzinfo=utc_timezone.utc)


def move_pass(zil_brand_id, data, user):
    """The brand was read until a moment. It never goes back: an older one leaves it where it is."""
    until, note = moment(data.get("read_until"), "read_until"), _text(data, "note")
    if until > timezone.now():
        raise KnowledgeError("read_until is still to come", "invalid")
    with transaction.atomic():
        row, created = ZilBrandPass.objects.select_for_update(of=("self",)).get_or_create(
            zil_brand_id=zil_brand_id, defaults={"read_until": until, "note": note, "by": user}
        )
        if not created and until >= row.read_until:
            row.read_until, row.note, row.by = until, note, user
            row.save(update_fields=["read_until", "note", "by", "updated_by", "updated_at"])
    return row
