# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What an agent reads of a brand to do its work (its scripts, its calendar, what came in since the last
time) and the only thing it writes on a script: a comment beside it. What it writes of the brand itself is
in `plane.utils.zil_brand_knowledge`."""

from datetime import date, timedelta

from django.db.models import Count, Exists, F, OuterRef, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from plane.app.permissions import ROLE
from plane.db.models import (
    BotTypeEnum,
    Issue,
    IssueComment,
    ProjectMember,
    ZilBrandClient,
    ZilBrandKnowledge,
    ZilBrandPass,
    ZilBrandProject,
    ZilPublicationAlert,
    ZilScript,
    ZilScriptComment,
    ZilScriptVersion,
)
from plane.utils.zil_agents import agent_names, is_agent, names_agent
from plane.utils.zil_brand_knowledge import KnowledgeError, backing, issue_path, pass_of
from plane.utils.zil_client import ZilUnavailable, get_zil_brand, get_zil_brand_material, zil_enabled
from plane.utils.zil_client_portal import CONTENT_LABELS, comment_text
from plane.utils.zil_publications import alert_lines
from plane.utils.zil_script_check import reading, to_read
from plane.utils.zil_script_comments import MAX_QUOTE, add_comment, comments_of, name_of, uuid_of
from plane.utils.zil_script_text import blocks_of, html_text, places_of, script_text
from plane.utils.zil_scripts import (
    FORMAT_NAMES,
    HISTORY_SOURCE,
    NETWORK_NAMES,
    approved_copies,
    history,
    outcome,
    script_title,
    team_script,
)

SCOPES = ("draft", "open", "history", "all")
# a brand nobody read yet starts here
FIRST_PASS = timedelta(days=30)
# a review leaves its comments on the post right after it is kept on the copy, in one go
SAME_REVIEW = timedelta(minutes=1)
# what was written this long ago may still be on its way in (a review is kept in one go): it is read now if
# it is there, and again the next time
STILL_COMING = timedelta(seconds=30)
CALL_FIELDS = ("id", "title", "date", "purpose", "summary")

# its post went out, was dropped, or is from a month before Ops kept the scripts
FINISHED = (
    Q(status=ZilScript.DISCARDED)
    | Q(issue__state__group__in=("completed", "cancelled"))
    | Q(issue__external_source=HISTORY_SOURCE)
    | Q(issue__archived_at__isnull=False)
)


# ---------------------------------------------------------------------------
# Scripts
# ---------------------------------------------------------------------------


def _scripts(projects):
    return (
        ZilScript.objects.filter(project__in=projects, issue__deleted_at__isnull=True)
        .select_related("batch", "issue__state", "project__workspace")
        .annotate(
            comments_open=Count(
                "comments",
                filter=Q(
                    comments__parent__isnull=True,
                    comments__resolved_at__isnull=True,
                    comments__deleted_at__isnull=True,
                ),
            )
        )
        .order_by(F("issue__target_date").desc(nulls_first=True), "batch__created_at", "position")
    )


def _row(script):
    return {
        "id": str(script.id),
        "workspace_slug": script.project.workspace.slug,
        "project_id": str(script.project_id),
        "batch": script.batch.title,
        "code": script.code,
        "title": script_title(script),
        "status": script.status,
        "outcome": outcome(script.issue),
        "historical": script.issue.external_source == HISTORY_SOURCE,
        "publish_date": script.issue.target_date.isoformat() if script.issue.target_date else None,
        "updated_at": script.updated_at.isoformat(),
        "version": script.version,
        "comments_open": script.comments_open,
    }


def scripts_of(project, scope="all", updated_since=None):
    """The brand's scripts: "draft" (the team is writing them, also after the client asked for changes),
    "open" (not finished), "history" (finished) or "all"."""
    if scope not in SCOPES:
        raise KnowledgeError(f"scope must be one of {', '.join(SCOPES)}", "invalid")
    scripts = _scripts([project.id])
    if scope == "history":
        scripts = scripts.filter(FINISHED)
    elif scope != "all":
        scripts = scripts.exclude(pk__in=ZilScript.objects.filter(FINISHED, project=project).values("pk"))
    if scope == "draft":
        scripts = scripts.filter(status__in=(ZilScript.DRAFT, ZilScript.CHANGES))
    if updated_since:
        scripts = scripts.filter(updated_at__gt=updated_since)
    return [_row(script) for script in scripts]


def find_script(project, script_id):
    return _scripts([project.id]).filter(pk=script_id).first()


def script_detail(script):
    """A script as people read it: its text, what was said beside it and every text it had."""
    comments = comments_of([script])
    shown = team_script(script, comments=comments)
    return {
        **_row(script),
        "details": shown["details"],
        "objective": shown["objective"],
        "text": script_text(script.content),
        "questions": shown["questions"],
        "comments": shown["comments"],
        "versions": [
            {
                **{key: row[key] for key in ("kind", "number", "author", "created_at", "feedback")},
                "text": script_text(row["content"]),
            }
            for row in history(script)
            # what someone was writing when another save got in never was the script's text
            if row["kind"] != ZilScriptVersion.ASIDE
        ],
        "issue_path": shown["issue_path"],
    }


def _ambiguous(count, way_out):
    return KnowledgeError(f"Those words read {count} times: {way_out}", "quote_ambiguous", 422, count=count)


def comment_script(script, zil_brand_id, data, user):
    """A comment on a passage, with the knowledge that backs it and what would read there instead (if any), or a
    reply. The words say which passage it is: it has to be only one, or the caller says which (`nth`, from 0).
    An agent comments only on what it was asked to read, while it reads it."""
    # a retry of one already kept, whatever happened to the text since
    kept = ZilScriptComment.objects.filter(pk=uuid_of(data.get("id")), script=script).exists()
    if data.get("parent") or kept:
        return add_comment(script, data, user)
    if is_agent(user) and reading(script, user) is None:
        raise KnowledgeError(
            "Nobody asked you to read this script: you only comment on those handed to you", "not_in_review", 409
        )
    facts = backing(zil_brand_id, data.get("knowledge"))
    quote, nth = data.get("quote"), data.get("nth")
    if not isinstance(quote, str) or not quote.strip():
        raise KnowledgeError("Quote the passage the comment is about", "quote_missing", 422)
    words, places = places_of(script.content, quote)
    if not places:
        raise KnowledgeError("Those words don't read in the script", "quote_not_found", 422)
    if nth is not None and (type(nth) is not int or not 0 <= nth < len(places)):
        raise _ambiguous(len(places), f"nth goes from 0 to {len(places) - 1}")
    if nth is None and len(places) > 1:
        raise _ambiguous(len(places), "quote more of the passage, or say which with nth (from 0)")
    place = places[nth or 0]
    if place is None:
        raise _ambiguous(len(places), "quote more of the passage")
    suggestion = data.get("suggestion") or ""
    if not isinstance(suggestion, str) or len(suggestion) > MAX_QUOTE:
        raise KnowledgeError("suggestion is what would read in place of the passage", "invalid")
    if suggestion.strip() and not any(words in block.text for block in blocks_of(script.content)):
        raise KnowledgeError("A suggestion takes the place of words of one paragraph", "suggestion_spans", 422)
    fields = {"id": data.get("id"), "text": data.get("text"), "quote": words, **place._asdict()}
    return add_comment(script, fields, user, facts, suggestion.strip())


# ---------------------------------------------------------------------------
# The calendar and the calls
# ---------------------------------------------------------------------------


def calendar_of(project, month):
    """The posts of a month ("2026-12"), by date: the items with a script or with a content label."""
    try:
        start = date.fromisoformat(f"{month}-01")
    except ValueError as exc:
        raise KnowledgeError("month must be YYYY-MM", "invalid") from exc
    end = (start + timedelta(days=32)).replace(day=1)
    posts = list(
        Issue.issue_objects.filter(project=project, target_date__gte=start, target_date__lt=end)
        .filter(
            Q(zil_script__isnull=False)
            | Q(
                label_issue__label__name__in=[label["name"] for label in CONTENT_LABELS],
                label_issue__deleted_at__isnull=True,
            )
        )
        .select_related("state", "zil_script")
        .prefetch_related("label_issue__label")
        .distinct()
        .order_by("target_date", "sequence_id")
    )
    copies = approved_copies([post.id for post in posts])
    out = []
    for post in posts:
        labels = [row.label.name for row in post.label_issue.all() if row.deleted_at is None]
        script = getattr(post, "zil_script", None)
        out.append(
            {
                "issue_id": str(post.id),
                "date": post.target_date.isoformat(),
                "title": post.name,
                "networks": sorted(name for name in labels if name in NETWORK_NAMES),
                "format": next((name for name in labels if name in FORMAT_NAMES), None),
                "state": post.state.name if post.state else None,
                # its own copy, or the one the client approved with the script
                "text": html_text(post.description_html) or copies.get(post.id, ""),
                "script_id": str(script.id) if script is not None else None,
                "issue_path": issue_path(project, post),
            }
        )
    return out


def calls_of(slug, zil_brand_id, user):
    """{calls, unavailable}: the brand's calls as Workspace has them. Without an answer it says so."""
    try:
        sheet = get_zil_brand(slug, zil_brand_id, user.email) if zil_enabled() else None
    except ZilUnavailable:
        sheet = None
    if sheet is None:
        return {"calls": [], "unavailable": True}
    rows = [row for row in sheet.get("calls") or [] if isinstance(row, dict)]
    return {"calls": [{key: row.get(key) for key in CALL_FIELDS} for row in rows], "unavailable": False}


# ---------------------------------------------------------------------------
# What came in
# ---------------------------------------------------------------------------


def my_projects(user, zil_brand_id, only_workspace=None):
    """The projects of the brand this user is on, in every workspace: how far a brand was read is one for
    all of them, so what is new is read in all of them too. `only_workspace`: the slug of the one the
    caller's connection was granted for."""
    return list(
        ProjectMember.objects.filter(
            **({"workspace__slug": only_workspace} if only_workspace else {}),
            member=user,
            is_active=True,
            role__gte=ROLE.MEMBER.value,
            project__zil_brand__zil_brand_id=zil_brand_id,
            project__zil_brand__kind=ZilBrandProject.BRAND_KIND,
            project__zil_brand__deleted_at__isnull=True,
            project__deleted_at__isnull=True,
            project__archived_at__isnull=True,
            workspace__deleted_at__isnull=True,
        ).values_list("project_id", flat=True)
    )


def _naming(comments, user):
    """The comments that name this agent, as the ones that wake it."""
    if not is_agent(user):
        return []
    named = Q(pk__in=[])
    for name in agent_names(user):
        named |= Q(text__icontains=f"@{name}")
    rows = comments.filter(named, from_client=False, author__isnull=False).order_by().values_list("pk", "text")
    return [pk for pk, text in rows if names_agent(user, text)]


def _news(projects, user, since, until):
    """{kind: queryset} of what people and clients did in (since, until]. What was loaded from the documents
    of past months is never news."""
    period = {"gt": since, "lte": until}

    def within(field):
        return {f"{field}__{key}": value for key, value in period.items()}

    comments = ZilScriptComment.objects.filter(
        **within("created_at"), script__project__in=projects, script__issue__deleted_at__isnull=True
    ).exclude(script__issue__external_source=HISTORY_SOURCE)
    mine = ZilScriptComment.objects.filter(parent=OuterRef("parent"), author=user)
    agent = Q(author__is_bot=True, author__bot_type=BotTypeEnum.ZIL_AGENT)
    their_review = ZilScriptVersion.objects.filter(
        script__issue=OuterRef("issue"),
        kind=ZilScriptVersion.SENT,
        feedback__has_key="decision",
        updated_at__lte=OuterRef("created_at"),
        updated_at__gte=OuterRef("created_at") - SAME_REVIEW,
    )
    edits = ZilScriptVersion.objects.filter(**within("updated_at"), script=OuterRef("pk"), kind=ZilScriptVersion.EDIT)
    client = ZilBrandClient.objects.filter(
        brand_project__project=OuterRef("project"), user=OuterRef("actor"), kind=ZilBrandClient.CLIENT_KIND
    )
    return {
        "client_comments": comments.filter(from_client=True, parent__isnull=True),
        "reviews": ZilScriptVersion.objects.filter(
            **within("updated_at"),
            kind=ZilScriptVersion.SENT,
            feedback__has_key="decision",
            script__project__in=projects,
            script__issue__deleted_at__isnull=True,
        ).exclude(script__issue__external_source=HISTORY_SOURCE),
        # a review also leaves what it says as comments on the post: those are already above
        "publication_comments": IssueComment.objects.filter(
            Exists(client),
            ~Exists(their_review),
            **within("created_at"),
            access="EXTERNAL",
            project__in=projects,
            issue__deleted_at__isnull=True,
        ).exclude(issue__external_source=HISTORY_SOURCE),
        "replies": comments.filter(
            Q(parent__isnull=False) & (Q(parent__author=user) | Exists(mine)) | Q(pk__in=_naming(comments, user))
        )
        .exclude(author=user)
        .exclude(pk__in=ZilScriptComment.objects.filter(agent).values("pk")),
        # by the text: a comment or a review touches the script, not what it says
        "drafts": _scripts(projects)
        .filter(Exists(edits))
        .exclude(pk__in=ZilScript.objects.filter(FINISHED, project__in=projects).values("pk")),
    }


def _of_script(script):
    return {
        "script": str(script.id),
        "script_title": script_title(script),
        "workspace_slug": script.project.workspace.slug,
        "project_id": str(script.project_id),
    }


def _publishing_of(zil_brand_id):
    """What is wrong right now with the brand's posts in Metricool: the alerts its team is told of, open
    ones only, however long ago they started."""
    alerts = ZilPublicationAlert.objects.filter(account__zil_brand_id=zil_brand_id, resolved_at__isnull=True)
    out = []
    for alert in alerts.select_related("post", "publication", "taken_by").order_by("opened_at"):
        what, todo = alert_lines(alert)
        out.append(
            {
                "id": str(alert.id),
                "what": what,
                "todo": todo,
                "since": alert.opened_at.isoformat(),
                "taken_by": name_of(alert.taken_by) if alert.taken_by else None,
            }
        )
    return out


def news_of(slug, zil_brand_id, user, since=None, only_workspace=None):
    """What came in on the brand since a moment: by default, since it was last read."""
    # before reading: what lands meanwhile is for the next time
    now = timezone.now()
    if since is None:
        read = pass_of(zil_brand_id)
        since = read.read_until if read else now - FIRST_PASS
    until = min(now, max(now - STILL_COMING, since))
    found = _news(my_projects(user, zil_brand_id, only_workspace), user, since, now)
    beside = ("author", "parent__author", "script__issue", "script__project__workspace")
    try:
        material = get_zil_brand_material(slug, zil_brand_id, user.email, since) if zil_enabled() else None
    except ZilUnavailable:
        material = None
    # Workspace hands it over up to a moment of its own (what it is still keeping, or what didn't fit): the next
    # time goes on from there
    handed_over = parse_datetime((material or {}).get("until") or "")
    if handed_over is not None:
        until = max(since, min(until, handed_over))
    return {
        "since": since.isoformat(),
        "until": until.isoformat(),
        "client_comments": [
            {
                "id": str(row.id),
                **_of_script(row.script),
                "quote": row.quote,
                "text": row.text,
                "author": name_of(row.author),
                "created_at": row.created_at.isoformat(),
            }
            for row in found["client_comments"].select_related(*beside).order_by("created_at")
        ],
        "reviews": [
            {
                **_of_script(row.script),
                "decision": row.feedback["decision"],
                # why they discarded it, which is in no comment
                "reason": row.feedback.get("reason") or "",
                "number": row.number,
                "created_at": row.updated_at.isoformat(),
            }
            for row in found["reviews"]
            .select_related("script__issue", "script__project__workspace")
            .order_by("updated_at")
        ],
        "publication_comments": [
            {
                "id": str(row.id),
                "issue_id": str(row.issue_id),
                "title": row.issue.name,
                "workspace_slug": row.project.workspace.slug,
                "project_id": str(row.project_id),
                "issue_path": issue_path(row.project, row.issue),
                "text": comment_text(row),
                "author": name_of(row.actor),
                "created_at": row.created_at.isoformat(),
            }
            for row in found["publication_comments"]
            .select_related("actor", "issue", "project__workspace")
            .order_by("created_at")
        ],
        "replies": [
            {
                "id": str(row.id),
                # the comment that opens the thread, where an answer goes: itself when it names the agent there
                "parent": str(row.parent_id or row.id),
                **_of_script(row.script),
                "quote": (row.parent or row).quote,
                "comment": row.parent.text if row.parent else "",
                "text": row.text,
                "author": name_of(row.author),
                "created_at": row.created_at.isoformat(),
            }
            for row in found["replies"].select_related(*beside).order_by("created_at")
        ],
        "drafts": [_row(script) for script in found["drafts"]],
        "material": material["items"] if material else [],
        "material_unavailable": material is None,
        "publishing": _publishing_of(zil_brand_id),
    }


def my_brands(slug, user, only_workspace=None):
    """The brands of the workspace this user is on, with how much there is to read on each since the last
    time (without asking Workspace). A changed text counts in `drafts`, not in `news`."""
    until = timezone.now()
    mappings = list(
        ZilBrandProject.objects.filter(
            workspace__slug=slug,
            workspace__deleted_at__isnull=True,
            kind=ZilBrandProject.BRAND_KIND,
            project__deleted_at__isnull=True,
            project__archived_at__isnull=True,
            project__in=ProjectMember.objects.filter(member=user, is_active=True, role__gte=ROLE.MEMBER.value).values(
                "project_id"
            ),
        )
        .select_related("project")
        .order_by("project__name")
    )
    brands = [mapping.zil_brand_id for mapping in mappings]
    passes = dict(ZilBrandPass.objects.filter(zil_brand_id__in=brands).values_list("zil_brand_id", "read_until"))
    known = dict(
        ZilBrandKnowledge.objects.filter(zil_brand_id__in=brands, status=ZilBrandKnowledge.CURRENT)
        .order_by()
        .values_list("zil_brand_id")
        .annotate(Count("id"))
    )
    out = []
    for mapping in mappings:
        read = passes.get(mapping.zil_brand_id)
        projects = my_projects(user, mapping.zil_brand_id, only_workspace)
        found = _news(projects, user, read or until - FIRST_PASS, until)
        out.append(
            {
                "project_id": str(mapping.project_id),
                "name": mapping.project.name,
                "zil_brand_id": mapping.zil_brand_id,
                "read_until": read.isoformat() if read else None,
                "knowledge": known.get(mapping.zil_brand_id, 0),
                "news": sum(rows.count() for kind, rows in found.items() if kind != "drafts"),
                "drafts": found["drafts"].count(),
                # problems with what goes out that started since it was last read: one that stays open
                # doesn't bring the agent back every day
                "publishing": ZilPublicationAlert.objects.filter(
                    account__zil_brand_id=mapping.zil_brand_id,
                    resolved_at__isnull=True,
                    opened_at__gt=read or until - FIRST_PASS,
                ).count(),
                # scripts the team handed over and it didn't read yet, if the notice of that never got here
                "to_read": len(to_read(mapping.project, user)),
            }
        )
    return out
