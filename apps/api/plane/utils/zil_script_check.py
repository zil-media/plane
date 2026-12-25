# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The review of a script inside the team, before the client gets it: the brand's agent reads it and then a
person approves it, whichever of the two the brand has (they are chosen in the "Marca" tab).

It always ends. The agent reads a script only when someone hands it over, `script_rounds` times at most; the
last one never comes back: it goes on to the person with whatever is left. Once a person has it, or the
client does, it isn't the agent's any more. A script returned goes back to whoever returned it."""

import uuid
from collections import Counter, namedtuple

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.html import escape

from plane.app.permissions import ROLE
from plane.db.models import (
    Issue,
    Notification,
    ProjectMember,
    User,
    ZilClientPortal,
    ZilScript,
    ZilScriptCheck,
    ZilScriptComment,
)
from plane.utils.zil_agents import project_agents
from plane.utils.zil_script_comments import name_of, settle_comment, uuid_of, waiting_for_fixes
from plane.utils.zil_script_text import script_text

MAX_ROUNDS = 5

Reviewers = namedtuple("Reviewers", ["agent", "rounds", "approver"])


def agent_of(project_id):
    return project_agents(project_id).order_by("display_name", "id").first()


def approvers(project_id):
    """Who can approve: someone who works on the brand, neither its client nor an agent."""
    members = ProjectMember.objects.filter(project_id=project_id, is_active=True, role__gte=ROLE.MEMBER.value)
    return User.objects.filter(pk__in=members.values("member_id"), is_active=True, is_bot=False).order_by(
        "display_name", "id"
    )


def can_approve(project_id, user_id):
    return approvers(project_id).filter(pk=user_id).exists()


def reviewers_of(project_id):
    """Who reads the brand's scripts. Someone who is no longer on the brand holds nothing back."""
    portal = (
        ZilClientPortal.objects.filter(project_id=project_id).select_related("script_agent", "script_approver").first()
    )
    if portal is None:
        return Reviewers(None, 0, None)
    agent, approver = portal.script_agent, portal.script_approver
    return Reviewers(
        agent if agent is not None and project_agents(project_id).filter(pk=agent.pk).exists() else None,
        portal.script_rounds,
        approver if approver is not None and can_approve(project_id, approver.id) else None,
    )


def last_checks(scripts):
    """{script id: its last time in review}."""
    rows = (
        ZilScriptCheck.objects.filter(script__in=scripts)
        .select_related("reader", "answered_by")
        .order_by("script_id", "-created_at")
        .distinct("script_id")
    )
    return {row.script_id: row for row in rows}


def _reviewed(content):
    """What a review is about: everything the client gets of the script, less what Claude fills in by itself."""
    content = content or {}
    filled, boxes = content.get("auto_details") or {}, content.get("boxes") or {}
    sheet = {**(content.get("details") or {}), "objective": content.get("objective")}
    return (
        content.get("title") or "",
        # one Claude filled and someone emptied does change
        {field: value for field, value in sheet.items() if (value or field in filled) and filled.get(field) != value},
        content.get("parts") or [],
        [question.get("text") for question in content.get("questions") or []],
        {
            box: (value["text"], value.get("client_visible", True))
            for box, value in boxes.items()
            if str(value.get("text") or "").strip()
        },
    )


def _same(before, after):
    return _reviewed(before) == _reviewed(after)


def _stage(script, row, who):
    """Where the script is, with the people the brand has now; None when its review is still to be asked for."""
    if row is None or (script.sent_at is not None and row.created_at <= script.sent_at):
        # what the client already has went through its own review: the next text starts another
        return None
    stage = row.stage
    if stage == ZilScriptCheck.AGENT and (who.agent is None or row.reader_id != who.agent.id):
        stage = ZilScriptCheck.APPROVER
    if stage == ZilScriptCheck.APPROVED:
        # they approved a text: another one is still to be approved
        return stage if _same(row.content, script.content) else None
    if stage == ZilScriptCheck.APPROVER and who.approver is None:
        return "read" if row.read_at and _same(row.content, script.content) else None
    return stage


def check_json(script, row, who):
    """What the panel shows of it: where it is, who has it (or who returned or approved it) and the comments
    it was returned for, or that the agent leaves open."""
    stage = _stage(script, row, who)
    if stage is None:
        return None
    by = {
        ZilScriptCheck.AGENT: who.agent,
        ZilScriptCheck.RETURNED: row.answered_by or row.reader,
        ZilScriptCheck.APPROVER: who.approver,
        ZilScriptCheck.APPROVED: row.answered_by,
    }.get(stage, row.reader)
    return {
        "state": stage,
        "by": name_of(by),
        # the agent that read it: this very text, or one it left marks on
        "read_by": name_of(row.reader) if row.read_at and (row.marks or _same(row.content, script.content)) else None,
        "marks": row.marks,
        "at": (row.answered_at or row.read_at or row.created_at).isoformat(),
    }


def checks_of(scripts, who=None):
    """{script id: {now: what the panel shows of its review, next: who would get it if it were asked for}}."""
    if not scripts:
        return {}
    who = who or reviewers_of(scripts[0].project_id)
    rows, readers = last_checks(scripts), next_readers(scripts, who)
    return {
        script.id: {"now": check_json(script, rows.get(script.id), who), "next": readers[script.id]}
        for script in scripts
    }


def is_approved(script, row, who):
    return _stage(script, row, who) == ZilScriptCheck.APPROVED


def _open(ids):
    """Those of these comments nobody took care of yet, in the order they were written."""
    rows = ZilScriptComment.objects.filter(pk__in=ids, resolved_at__isnull=True)
    return [str(row.id) for row in rows.order_by("created_at", "id")]


def _is_ours(script):
    from plane.utils.zil_scripts import unsent_changes

    return script.status == ZilScript.DRAFT or unsent_changes(script)


def _locked(**which):
    return (
        ZilScript.objects.select_for_update(of=("self",))
        .filter(issue__deleted_at__isnull=True, **which)
        .select_related("issue", "batch", "project__workspace")
        .order_by("position", "created_at")
    )


def _rounds_used(script):
    return ZilScriptCheck.objects.filter(script=script, reader__isnull=False).count()


def next_readers(scripts, who):
    """{script id: who gets it if its review is asked for: "agent", "approver" or None}. The agent, while it only
    went back and forth between them, or nobody else looks at it, and it has rounds left."""
    rounds, others = Counter(), set()
    if who.agent is not None:
        for pk, reader, stage, answered in ZilScriptCheck.objects.filter(script__in=scripts).values_list(
            "script_id", "reader_id", "stage", "answered_by_id"
        ):
            rounds[pk] += reader is not None
            alone = stage == ZilScriptCheck.APPROVER and reader is not None and who.approver is None
            if answered is not None or not (stage == ZilScriptCheck.RETURNED or alone):
                others.add(pk)
    after = ZilScriptCheck.APPROVER if who.approver is not None else None
    return {
        script.id: ZilScriptCheck.AGENT
        if who.agent is not None
        and script.status == ZilScript.DRAFT
        and rounds[script.id] < who.rounds
        and script.id not in others
        else after
        for script in scripts
    }


# ---------------------------------------------------------------------------
# Handing over, reading and answering
# ---------------------------------------------------------------------------


def ask_review(batch, script_ids, user, straight=False):
    """Hand these scripts over: to the agent while it has rounds left, else to who approves. Those that can't be
    (incomplete, already with someone, with something marked still open) stay as they are. `straight`: to who
    approves without waiting for the agent, or without doing what it marked. Returns how many went."""
    from plane.bgtasks.zil_agent_events_task import dispatch_script_check
    from plane.utils.zil_scripts import ScriptError, missing

    who = reviewers_of(batch.project_id)
    if (who.approver is None) if straight else (who.agent is None and who.approver is None):
        raise ScriptError("Nobody reviews this brand's scripts", code="no_reviewer")
    asked = uuid.uuid4()
    read, wait, taken = [], [], set()
    with transaction.atomic():
        scripts = list(_locked(batch=batch, pk__in=[pk for pk in map(uuid_of, script_ids) if pk]))
        rows, readers = last_checks(scripts), next_readers(scripts, who)
        to_fix = set(waiting_for_fixes(scripts).values_list("script_id", flat=True))
        for script in scripts:
            if script.id in to_fix or not _is_ours(script) or missing(script.content or {}, True):
                continue
            row = rows.get(script.id)
            stage = _stage(script, row, who)
            if straight:
                if stage in (ZilScriptCheck.APPROVER, ZilScriptCheck.APPROVED):
                    continue
                if stage == ZilScriptCheck.AGENT:
                    _take(row)
                    taken.add(row.asked)
                    wait.append(script)
                    continue
            elif stage is not None and (stage != ZilScriptCheck.RETURNED or _open(row.marks)):
                continue
            to_agent = not straight and readers[script.id] == ZilScriptCheck.AGENT
            if not to_agent and who.approver is None:
                continue
            ZilScriptCheck.objects.create(
                script=script,
                asked=asked,
                asked_by=user,
                stage=ZilScriptCheck.AGENT if to_agent else ZilScriptCheck.APPROVER,
                content=script.content or {},
                reader=who.agent if to_agent else None,
                # what was marked and nobody did goes on with it
                marks=_open(row.marks) if row is not None else [],
                created_by=user,
                updated_by=user,
            )
            (read if to_agent else wait).append(script)
    if read:
        dispatch_script_check(user, batch, read, who.agent, asked)
    if wait:
        _tell_approver(batch, wait, user, who)
    for group in taken:
        _tell_read(group, who)
    return len(read) + len(wait)


def _take(row):
    """The agent doesn't finish this one: it goes on to who approves, with what it had marked so far."""
    fresh = ZilScriptComment.objects.filter(
        script=row.script_id, author=row.reader_id, parent__isnull=True, created_at__gte=row.created_at
    )
    row.marks = _open([*row.marks, *fresh.values_list("pk", flat=True)])
    row.stage = ZilScriptCheck.APPROVER
    row.save(update_fields=["marks", "stage", "updated_at"])


def reviewers_changed(project, before, user):
    """Someone changed who reads the brand's scripts (`before`: who did). What an agent that doesn't read them any
    more still had goes on, and whoever approves now hears of everything that waits for them."""
    who = reviewers_of(project.id)
    left, batches = set(), {}
    with transaction.atomic():
        scripts = list(_locked(project=project, checks__stage__in=(ZilScriptCheck.AGENT, ZilScriptCheck.APPROVER)))
        rows, scripts = last_checks(scripts), list({script.id: script for script in scripts}.values())
        for script in scripts:
            row = rows[script.id]
            if row.stage == ZilScriptCheck.AGENT and _stage(script, row, who) != ZilScriptCheck.AGENT:
                _take(row)
                left.add(row.asked)
        for script in scripts:
            row = rows[script.id]
            # with those it had read already: nobody had heard of them while it still had others
            if _stage(script, row, who) == ZilScriptCheck.APPROVER and (
                row.asked in left or who.approver != before.approver
            ):
                batches.setdefault(script.batch, []).append(script)
    for asked in left:
        # who approves hears of all of it below
        _tell_read(asked, who, approver_too=False)
    for batch, waiting in batches.items():
        _tell_approver(batch, waiting, user, who)


def take_sent(rows):
    """Of the scripts just sent, those the agent was still on aren't its any more. Returns what was handed over
    with them, for `rest_of`."""
    taken = [row for row in rows if row.stage == ZilScriptCheck.AGENT]
    for row in taken:
        _take(row)
    return {row.asked for row in taken}


def rest_of(asked, project_id):
    """Some of what was handed over together isn't waited for any more: whoever waited for all of it hears of the
    rest."""
    _tell_read(asked, reviewers_of(project_id))
    _tell_approved(asked)


def left_out(row, project_id):
    """This script, handed over with others, was deleted: whoever waited for all of them hears of the rest."""
    who = reviewers_of(project_id)
    if row.stage == ZilScriptCheck.AGENT:
        _tell_read(row.asked, who)
    if row.stage in (ZilScriptCheck.AGENT, ZilScriptCheck.APPROVER):
        _tell_approved(row.asked)


def reading(script, agent):
    """The review this agent has open on the script, or None."""
    row = last_checks([script]).get(script.id)
    who = reviewers_of(script.project_id)
    return row if _stage(script, row, who) == ZilScriptCheck.AGENT and row.reader_id == agent.id else None


def to_read(project, agent, opening=False):
    """What this agent was asked to read of the brand and didn't yet: each script as it reads now and, when it
    already read it, how it read then and what it marked. `opening`: it is reading them now, so this is the text
    it answers for, whatever changed since it was handed over or changes before it finishes."""
    from plane.utils.zil_script_comments import comments_of
    from plane.utils.zil_scripts import script_title

    who = reviewers_of(project.id)
    scripts = list(
        ZilScript.objects.filter(project=project, issue__deleted_at__isnull=True)
        .filter(checks__stage=ZilScriptCheck.AGENT, checks__reader=agent, checks__deleted_at__isnull=True)
        .select_related("issue", "batch")
        .distinct()
        .order_by("batch__created_at", "position", "created_at")
    )
    rows, comments = last_checks(scripts), comments_of(scripts)
    out = []
    for script in scripts:
        row = rows[script.id]
        if row.reader_id != agent.id or _stage(script, row, who) != ZilScriptCheck.AGENT:
            continue
        if opening and row.content != script.content:
            row.content = script.content
            ZilScriptCheck.objects.filter(pk=row.pk, read_at__isnull=True).update(content=script.content)
        before = (
            ZilScriptCheck.objects.filter(script=script, reader=agent, read_at__isnull=False)
            .order_by("-created_at")
            .first()
        )
        used = _rounds_used(script)
        mine = {item["id"]: item for item in comments.get(script.id, [])}
        out.append(
            {
                "id": str(script.id),
                "batch": script.batch.title,
                "code": script.code,
                "title": script_title(script),
                "round": used,
                "last": used >= who.rounds,
                "text": script_text(script.content),
                "before": {
                    "text": script_text(before.content),
                    "marked": [mine[pk] for pk in before.marks if pk in mine],
                }
                if before is not None
                else None,
            }
        )
    return out


def finish_reading(script, data, agent):
    """The agent is done with a script. What it marked while reading, and `standing` (what it had marked before
    and is still there), sends it back to who writes it, unless this was its last round: then it goes on to
    the person with that. Answers {went, approver, mail}: `mail` is what to write to the team about once
    everything handed over together was read (None: nothing)."""
    from plane.utils.zil_scripts import ScriptError

    standing = data.get("standing") if isinstance(data, dict) else None
    if not isinstance(standing, (list, type(None))):
        raise ScriptError("standing must be a list of comment ids")
    standing = {pk for pk in map(uuid_of, standing or []) if pk}
    who = reviewers_of(script.project_id)
    finished = False
    with transaction.atomic():
        script = _locked(pk=script.pk).get()
        # its own last time: a person may have gone on with the script since
        row = ZilScriptCheck.objects.filter(script=script, reader=agent).order_by("-created_at").first()
        if row is None:
            raise ScriptError("Nobody asked you to read this script", code="not_in_review")
        # two of them finished at once: the second waits, and is the one that leaves nothing to read
        list(ZilScriptCheck.objects.select_for_update().filter(asked=row.asked).order_by("pk"))
        if row.read_at is None and _stage(script, row, who) == ZilScriptCheck.AGENT:
            mine = ZilScriptComment.objects.filter(script=script, author=agent, parent__isnull=True)
            back = list(mine.filter(pk__in=standing))
            if len(back) != len(standing):
                raise ScriptError("standing names comments of yours on this script", code="comment_missing")
            for comment in back:
                settle_comment(script, comment.pk, {"resolved": False}, agent)
            fresh = mine.filter(created_at__gte=row.created_at).values_list("pk", flat=True)
            row.marks = _open([*standing, *fresh])
            back_to_team = bool(row.marks) and _rounds_used(script) < who.rounds
            row.stage = ZilScriptCheck.RETURNED if back_to_team else ZilScriptCheck.APPROVER
            row.read_at = timezone.now()
            row.updated_by = agent
            row.save(update_fields=["marks", "stage", "read_at", "updated_by", "updated_at"])
            finished = True
        rest = [item for item in _group(row.asked) if item.pk != row.pk]
        # asked again (the answer got lost), only the one that was read last says it again
        last = not any(
            item.stage == ZilScriptCheck.AGENT or (item.read_at and row.read_at and item.read_at > row.read_at)
            for item in rest
        )
    if finished and last:
        _tell_read(row.asked, who)
        # the person may have answered the others while it read this one
        _tell_approved(row.asked)
    went = "taken" if row.read_at is None else "back" if row.stage == ZilScriptCheck.RETURNED else "on"
    return {"went": went, "approver": name_of(who.approver) or None, "mail": _mail(row.asked, who) if last else None}


def _to_answer(script, user, row, stage):
    """The time in review a person's answer goes on: the open one, else one of its own."""
    if stage in (ZilScriptCheck.AGENT, ZilScriptCheck.APPROVER):
        return row
    return ZilScriptCheck(
        script=script,
        asked=uuid.uuid4(),
        asked_by=row.asked_by if row is not None else user,
        content=script.content or {},
        created_by=user,
    )


def marked_too(script, comment, user):
    """The person who gave it back says one more thing about it: that is also to be done."""
    with transaction.atomic():
        script = _locked(pk=script.pk).get()
        row = last_checks([script]).get(script.id)
        if _stage(script, row, reviewers_of(script.project_id)) == ZilScriptCheck.RETURNED and (
            row.answered_by_id == user.id
        ):
            row.marks = [*row.marks, str(comment.pk)]
            row.save(update_fields=["marks", "updated_at"])


def answer_review(script, data, user):
    """The person who approves says "approved", or gives it back ("returned") for what they commented on it."""
    from plane.utils.zil_scripts import ScriptConflict, ScriptError, _seen_before, missing

    answer = data.get("answer") if isinstance(data, dict) else None
    if answer not in ("approved", "returned"):
        raise ScriptError("answer must be approved or returned")
    who = reviewers_of(script.project_id)
    if who.approver is None or who.approver.id != user.id:
        raise ScriptError("Someone else approves this brand's scripts", code="not_approver")
    with transaction.atomic():
        script = _locked(pk=script.pk).get()
        if not _is_ours(script):
            raise ScriptError("The client already has this text", code="already_sent")
        # they approve what they read
        if _seen_before(script, data.get("loaded_at"), user, str(data.get("window") or "")[:64]):
            raise ScriptConflict()
        row = last_checks([script]).get(script.id)
        stage = _stage(script, row, who)
        if answer == "approved":
            if stage == ZilScriptCheck.APPROVED:
                return script
            if missing(script.content or {}, True):
                raise ScriptError("The script isn't complete", code="incomplete")
            row = _to_answer(script, user, row, stage)
            row.stage, row.content = ZilScriptCheck.APPROVED, script.content or {}
        else:
            mine = ZilScriptComment.objects.filter(
                script=script, author=user, parent__isnull=True, resolved_at__isnull=True
            )
            marks = _open([*mine.values_list("pk", flat=True), *(row.marks if row is not None else [])])
            if not marks:
                raise ScriptError("Comment on what has to change", code="say_why")
            if stage == ZilScriptCheck.RETURNED and row.answered_by_id == user.id and row.marks == marks:
                return script
            row = _to_answer(script, user, row, stage)
            row.stage, row.marks = ZilScriptCheck.RETURNED, marks
        row.answered_by, row.answered_at, row.updated_by = user, timezone.now(), user
        row.save()
    _tell_answer(script, row, user)
    if stage == ZilScriptCheck.AGENT:
        _tell_read(row.asked, who)
    return script


def keep_approval(script, before, user):
    """Who approved a text and goes on writing on it approves what they write, while they are who approves."""
    row = last_checks([script]).get(script.id)
    if (
        row is not None
        and row.stage == ZilScriptCheck.APPROVED
        and row.answered_by_id == getattr(user, "id", None)
        and _same(row.content, before)
        and not _same(row.content, script.content)
        and reviewers_of(script.project_id).approver == user
    ):
        row.content = script.content
        row.save(update_fields=["content", "updated_at"])


# ---------------------------------------------------------------------------
# Who hears of it
# ---------------------------------------------------------------------------


def _count(count, one, many):
    return f"{count} {one if count == 1 else many}"


def _notify(receiver, actor, script, title, summary):
    """One notice in the inbox, which opens the "Guiones" tab on the script."""
    from plane.utils.zil_scripts import scripts_path

    if receiver is None or actor is None or receiver.id == actor.id or not receiver.is_active or receiver.is_bot:
        return
    issue = Issue.objects.select_related("state", "project").get(pk=script.issue_id)
    Notification.objects.create(
        workspace_id=issue.workspace_id,
        project_id=issue.project_id,
        entity_identifier=issue.id,
        entity_name="issue",
        title=title,
        message_html=f"<p>{escape(summary)}</p>",
        message_stripped=summary,
        sender="in_app:issue_activities:comment",
        triggered_by=actor,
        receiver=receiver,
        data={
            "zil_scripts": {
                "batch_id": str(script.batch_id),
                "script_id": str(script.id),
                "path": scripts_path(script.project, script),
            },
            "issue": {
                "id": str(issue.id),
                "name": issue.name,
                "identifier": issue.project.identifier,
                "sequence_id": issue.sequence_id,
                "state_name": issue.state.name if issue.state else None,
                "state_group": issue.state.group if issue.state else None,
            },
            "issue_activity": {
                "id": str(uuid.uuid4()),
                "verb": "created",
                "field": "comment",
                "actor": str(actor.id),
                "new_value": f"<p>{escape(f'{title}. {summary}')}</p>",
                "old_value": None,
            },
        },
    )


def _tell_approver(batch, scripts, actor, who):
    count = _count(len(scripts), "guion espera", "guiones esperan")
    _notify(who.approver, actor, scripts[0], f"{count} tu aprobación", f"«{batch.title}»")


def _group(asked):
    """What was handed over together and is still about that: neither deleted, nor sent since, nor handed over again."""
    rows = (
        ZilScriptCheck.objects.filter(asked=asked, script__issue__deleted_at__isnull=True)
        .exclude(script__sent_at__gte=F("created_at"))
        .select_related(
            "script__issue", "script__batch", "script__project__workspace", "asked_by", "reader", "answered_by"
        )
        .order_by("script__position", "script__created_at")
    )
    last = last_checks([row.script_id for row in rows])
    return [row for row in rows if last[row.script_id].pk == row.pk]


def _tell_read(asked, who, approver_too=True):
    """The agent has nothing left to read of what was handed over together: who writes hears what came back (or,
    where nobody approves, that it is done) and who approves what reached them, once each."""
    rows = _group(asked)
    if any(row.stage == ZilScriptCheck.AGENT for row in rows):
        return
    read = [row for row in rows if row.read_at and not row.answered_at]
    back = [row for row in read if row.stage == ZilScriptCheck.RETURNED]
    on = [row.script for row in read if row.stage == ZilScriptCheck.APPROVER]
    if back:
        first = back[0]
        title = f"{name_of(first.reader)} te devolvió {_count(len(back), 'guion', 'guiones')}"
        _notify(first.asked_by, first.reader, first.script, title, f"«{first.script.batch.title}»")
    if on and who.approver is not None:
        if approver_too:
            _tell_approver(on[0].batch, on, read[0].reader, who)
    elif on and not back:
        first = read[0]
        title = f"{name_of(first.reader)} terminó de leer {_count(len(on), 'guion', 'guiones')}"
        found = "dejó comentarios" if any(row.marks for row in read) else "no vio nada para cambiar"
        _notify(first.asked_by, first.reader, first.script, title, f"«{first.script.batch.title}»: {found}")


def _mail(asked, who):
    """What the agent leaves open in its last round that the client doesn't negotiate (a fixed fact of the
    brand), for one email to who writes and who approves."""
    from plane.utils.zil_scripts import script_title, scripts_url

    rows = _group(asked)
    if any(row.stage == ZilScriptCheck.AGENT for row in rows):
        return None
    left = [row for row in rows if row.read_at and row.stage == ZilScriptCheck.APPROVER and row.marks]
    marks = {
        str(comment.id): comment
        for comment in ZilScriptComment.objects.filter(
            pk__in=[pk for row in left for pk in row.marks], resolved_at__isnull=True, knowledge__fixed=True
        )
        .prefetch_related("knowledge")
        .distinct()
    }
    scripts = []
    for row in left:
        found = [marks[pk] for pk in row.marks if pk in marks]
        if found:
            scripts.append(
                {
                    "code": row.script.code,
                    "title": script_title(row.script),
                    "url": scripts_url(row.script.project, row.script),
                    "left": [
                        {
                            "quote": comment.quote,
                            "text": comment.text,
                            "said": [
                                {
                                    "quote": fact.quote,
                                    "text": fact.text,
                                    "said_on": fact.said_on.isoformat() if fact.said_on else None,
                                }
                                for fact in comment.knowledge.all()
                                if fact.fixed
                            ],
                        }
                        for comment in found
                    ],
                }
            )
    people = {
        person.id: person
        for person in (left[0].asked_by if left else None, who.approver)
        if person is not None and person.is_active
    }
    if not scripts or not people:
        return None
    return {
        "id": str(asked),
        "to": [person.email for person in people.values()],
        "names": [person.first_name or name_of(person) for person in people.values()],
        "brand": left[0].script.project.name,
        "batch": left[0].script.batch.title,
        "scripts": scripts,
    }


def _tell_answer(script, row, user):
    """Who asked hears at once of one that comes back; of the approved ones, when none is left to answer."""
    if row.stage == ZilScriptCheck.RETURNED:
        _notify(row.asked_by, user, script, f"{name_of(user)} te devolvió un guion", f"«{script.batch.title}»")
    _tell_approved(row.asked)


def _tell_approved(asked):
    """Who asked hears that they can be sent, when none of what they handed over is left to answer."""
    rows = _group(asked)
    # one changed since is to be approved again
    approved = [row for row in rows if row.stage == ZilScriptCheck.APPROVED and _same(row.content, row.script.content)]
    if not approved or any(row.stage in (ZilScriptCheck.AGENT, ZilScriptCheck.APPROVER) for row in rows):
        return
    first = approved[0]
    title = f"{name_of(first.answered_by)} aprobó {_count(len(approved), 'guion', 'guiones')}"
    _notify(
        first.asked_by, first.answered_by, first.script, title, f"«{first.script.batch.title}»: ya se pueden enviar"
    )
