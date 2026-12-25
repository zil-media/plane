# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The comments beside a script in the "Guiones" tab: the client's, one per thing they asked for in the
review they sent, and the team's own. Only the team reads them; the portal never does."""

import uuid

from django.db import transaction
from django.utils import timezone

from plane.db.models import ZilScriptComment
from plane.utils.zil_agents import is_agent

MAX_TEXT = 5000
MAX_QUOTE = 5000


def name_of(user):
    if user is None:
        return ""
    return (user.display_name or f"{user.first_name} {user.last_name}".strip() or user.email).strip()


def _backed_by(row):
    return [
        {
            "id": str(fact.id),
            "text": fact.text,
            "quote": fact.quote,
            "said_by": fact.said_by,
            "said_on": fact.said_on.isoformat() if fact.said_on else None,
            "source_label": fact.source_label,
            "fixed": fact.fixed,
            "status": fact.status,
        }
        for fact in row.knowledge.all()
    ]


def comments_of(scripts):
    """{script id: [comment]} for the panel, oldest first, each with its replies and what backs it."""
    rows = list(
        ZilScriptComment.objects.filter(script__in=scripts)
        .select_related("author", "resolved_by")
        .prefetch_related("knowledge")
        .order_by("created_at", "id")
    )
    replies = {}
    for row in rows:
        if row.parent_id:
            replies.setdefault(row.parent_id, []).append(
                {
                    "id": str(row.id),
                    "author": name_of(row.author),
                    "agent": is_agent(row.author),
                    "created_at": row.created_at.isoformat(),
                    "text": row.text,
                }
            )
    out = {}
    for row in rows:
        if row.parent_id:
            continue
        out.setdefault(row.script_id, []).append(
            {
                "id": str(row.id),
                "from": "client" if row.from_client else "team",
                "author": name_of(row.author),
                "agent": is_agent(row.author),
                "created_at": row.created_at.isoformat(),
                "text": row.text,
                "quote": row.quote,
                "part_id": row.part_id,
                "block": row.block,
                "nth": row.nth,
                "version": row.version,
                "knowledge": _backed_by(row),
                "suggestion": row.suggestion or None,
                "replies": replies.get(row.id, []),
                "resolved": {
                    "by": name_of(row.resolved_by),
                    "at": row.resolved_at.isoformat(),
                    "quote": row.resolved_quote,
                }
                if row.resolved_at
                else None,
            }
        )
    return out


def uuid_of(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _fields(data):
    from plane.utils.zil_scripts import ScriptError

    if not isinstance(data, dict):
        raise ScriptError("Invalid comment")
    return data


def _whole(value, limit):
    """A text as the person wrote it: whole, or refused."""
    from plane.utils.zil_scripts import ScriptError, _text

    text = _text(value, limit + 1)
    if len(text) > limit:
        raise ScriptError("The comment is too long", code="comment_too_long")
    return text


def nth_of(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10_000 else 0


def add_comment(script, data, user, knowledge=(), suggestion=""):
    """A comment of the team on a passage, or a reply (`parent`) to one. Its id comes from the panel, which
    already tied the passage to it; the same one sent twice (a retry) is kept once. `knowledge`: the facts
    that back it, and `suggestion` what would read in place of the passage. The agents it is for hear of it,
    once."""
    from plane.bgtasks.zil_agent_events_task import dispatch_script_reply
    from plane.utils.zil_script_check import marked_too
    from plane.utils.zil_scripts import ScriptError, _text

    data = _fields(data)
    pk, text = uuid_of(data.get("id")), _whole(data.get("text"), MAX_TEXT)
    if pk is None or not text:
        raise ScriptError("Write the comment")
    parent = None
    if data.get("parent"):
        parent = ZilScriptComment.objects.filter(
            script=script, parent__isnull=True, pk=uuid_of(data.get("parent"))
        ).first()
        if parent is None:
            raise ScriptError("Comment not found", code="comment_missing")
    with transaction.atomic():
        row, created = ZilScriptComment.objects.get_or_create(
            pk=pk,
            defaults={
                "script": script,
                "parent": parent,
                "author": user,
                "text": text,
                "quote": "" if parent else _text(data.get("quote"), MAX_QUOTE),
                "block": "" if parent else _text(data.get("block"), 64),
                "part_id": "" if parent else _text(data.get("part_id"), 64),
                "nth": nth_of(data.get("nth")),
                "suggestion": suggestion,
                "created_by": user,
                "updated_by": user,
            },
        )
        if created and knowledge:
            row.knowledge.set(knowledge)
    if not created and row.script_id != script.id:
        raise ScriptError("Comment not found", code="comment_missing")
    if created:
        if parent is None and not is_agent(user):
            marked_too(script, row, user)
        dispatch_script_reply(row)
    return row


def settle_comment(script, comment_id, data, user):
    """Resolve a comment, with how its passage reads now (`quote`, null when it was taken out), or open it
    again. One already resolved keeps who did it and how it ended."""
    from plane.utils.zil_scripts import ScriptError, _text

    data = _fields(data)
    if not isinstance(data.get("resolved"), bool):
        raise ScriptError("Say whether it is resolved")
    with transaction.atomic():
        row = (
            ZilScriptComment.objects.select_for_update(of=("self",))
            .filter(script=script, parent__isnull=True, pk=comment_id)
            .first()
        )
        if row is None:
            raise ScriptError("Comment not found", code="comment_missing")
        if data["resolved"] == bool(row.resolved_at):
            return row
        quote = data.get("quote")
        row.resolved_at = timezone.now() if data["resolved"] else None
        row.resolved_by = user if data["resolved"] else None
        row.resolved_quote = _text(quote, MAX_QUOTE) if data["resolved"] and quote is not None else None
        row.updated_by = user
        row.save(update_fields=["resolved_at", "resolved_by", "resolved_quote", "updated_by", "updated_at"])
    return row


def keep_client_comments(script, sent, user):
    """What the client asked for on the copy they reviewed (`sent.feedback`), one comment per thing: each
    passage they marked and, unless they approved it, each question they answered."""
    feedback = sent.feedback or {}
    asked = [
        (c.get("part_id") or "", c.get("quote") or "", nth_of(c.get("nth")), c.get("text"))
        for c in feedback.get("comments") or []
    ]
    if feedback.get("decision") != "approved":
        asked += [("", a.get("question") or "", 0, a.get("answer")) for a in feedback.get("answers") or []]
    for part_id, quote, nth, text in asked:
        # one by one: each has its own moment, so they keep the order the client wrote them in
        ZilScriptComment.objects.create(
            script=script,
            author=user,
            from_client=True,
            version=sent.number,
            part_id=str(part_id)[:64],
            quote=quote,
            nth=nth,
            text=text or "",
            created_by=user,
            updated_by=user,
        )


def waiting_for_fixes(scripts):
    """The client's comments on these scripts that nobody took care of yet (or that were opened again)."""
    return ZilScriptComment.objects.filter(
        script__in=scripts, from_client=True, parent__isnull=True, resolved_at__isnull=True
    )
