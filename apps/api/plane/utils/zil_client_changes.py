# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The email of what a brand's client asked to change in what goes out today or tomorrow.

Everything a client says is in Ops' notifications. By email goes only what can't wait for somebody to open
them, to whoever answers for the brand, and all of it together: each change is kept as an
EmailNotificationLog and they leave in one email per brand once the client stops
(plane.bgtasks.email_notification_task.send_client_changes).
"""

# Python imports
from collections import defaultdict
from datetime import datetime, timedelta

# Django imports
from django.utils import timezone

# Module imports
from plane.db.models import EmailNotificationLog, Issue, IssueComment, Project
from plane.utils.zil_publications import TZ

# EmailNotificationLog.entity of these; entity_identifier is the post
CHANGES = "client_changes"

# the client is done when they stop for this long
QUIET = timedelta(hours=1)
# with a post about to go out there is no time for that
SOON = timedelta(hours=3)
QUIET_SOON = timedelta(minutes=10)
# somebody who doesn't stop doesn't hold it forever
AT_MOST = timedelta(hours=3)

MAX_LINES = 20
EXCERPT = 300


def _today(moment):
    return moment.astimezone(TZ).date()


def _still_ahead(issue):
    from plane.utils.zil_client_portal import STATUS_PUBLISHED, simple_status

    group = issue.state.group if issue.state else None
    return simple_status(issue.state) != STATUS_PUBLISHED and group not in ("completed", "cancelled")


def tell_changes(issue, author, comments=(), undo=False, now=None):
    """The client asked for `comments` on a post, or to take their approval back (`undo`). When it goes out
    today or tomorrow, it goes in the next email to whoever answers for the brand."""
    from plane.utils.zil_client_portal import _portal_mapping
    from plane.utils.zil_publications import who_answers

    now = now or timezone.now()
    if issue.target_date is None or not _today(now) <= issue.target_date <= _today(now) + timedelta(days=1):
        return
    mapping = _portal_mapping(issue.project_id)
    if mapping is None or not _still_ahead(issue):
        return
    EmailNotificationLog.objects.bulk_create(
        EmailNotificationLog(
            receiver=user,
            triggered_by=author,
            entity=CHANGES,
            entity_name="issue",
            entity_identifier=issue.id,
            data={
                "project": str(issue.project_id),
                "comments": [str(comment.id) for comment in comments],
                "undo": undo,
            },
        )
        for user, _ in who_answers(mapping.zil_brand_id, now, strategist=True)
    )


def waiting():
    """{(user id, project id): logs, oldest first} of what hasn't left yet."""
    batches = defaultdict(list)
    for log in (
        EmailNotificationLog.objects.filter(entity=CHANGES, processed_at__isnull=True)
        .select_related("receiver", "triggered_by")
        .order_by("created_at")
    ):
        batches[(log.receiver_id, log.data["project"])].append(log)
    return batches


def _posts(logs, now):
    """The posts of a batch that still go out and still matter, in order. One the team moved to another day,
    dropped or published since isn't in it."""
    issues = (
        Issue.issue_objects.filter(
            pk__in={log.entity_identifier for log in logs},
            target_date__gte=_today(logs[0].created_at),
            target_date__lte=_today(now) + timedelta(days=1),
        )
        .select_related("state", "project__workspace")
        .order_by("target_date", "target_time", "sequence_id")
    )
    return [issue for issue in issues if _still_ahead(issue)]


def is_time(logs, now):
    """Whether the client is done, or a post goes out before they would be."""
    if now - logs[0].created_at >= AT_MOST:
        return True
    quiet = now - logs[-1].created_at
    soon = any(
        issue.target_time and datetime.combine(issue.target_date, issue.target_time, tzinfo=TZ) - now <= SOON
        for issue in _posts(logs, now)
    )
    return quiet >= (QUIET_SOON if soon else QUIET)


def _name(user):
    return (user.display_name or user.first_name or user.email).strip()


def _day(issue, now):
    days = (issue.target_date - _today(now)).days
    day = {0: "hoy", 1: "mañana"}.get(days, f"el {issue.target_date:%d/%m}")
    return f"{day} a las {issue.target_time:%H:%M}" if issue.target_time else day


def compose_changes(user, logs, now):
    """The email of one brand's batch, or None when nothing in it matters any more."""
    from plane.utils.agent_pipeline import notify
    from plane.utils.zil_client_portal import _web_issue_url, comment_text

    posts = _posts(logs, now)
    if not posts:
        return None
    of_post = defaultdict(list)
    for log in logs:
        of_post[str(log.entity_identifier)].append(log)
    told = {
        str(comment.id): comment_text(comment)[:EXCERPT] or "(sin texto)"
        for comment in IssueComment.objects.filter(pk__in=[pk for log in logs for pk in log.data["comments"]])
    }
    project = Project.objects.select_related("workspace").get(pk=posts[0].project_id)
    lines = []
    for issue in posts:
        asked = of_post[str(issue.id)]
        said = [told[pk] for log in asked for pk in log.data["comments"] if pk in told]
        if any(log.data["undo"] for log in asked):
            said.append("Quiere retirar su aprobación, y ya está programada.")
        lines.append(f"«{' '.join(issue.name.split())}», sale {_day(issue, now)}:")
        lines += [f"• {line}" for line in said[:MAX_LINES]]
        if len(said) > MAX_LINES:
            lines.append(f"Y {len(said) - MAX_LINES} más, en Ops.")
    lines.append("Respondele desde Zil Ops con un comentario Público (el globo, no el candado), así le llega.")
    ids = {str(issue.id) for issue in posts}
    who = list(dict.fromkeys(_name(log.triggered_by) for log in logs if str(log.entity_identifier) in ids))
    asked_by = who[0] if len(who) == 1 else "el cliente"
    if len(posts) == 1:
        what = f"«{' '.join(posts[0].name.split())}», que sale {_day(posts[0], now)}"
        button, link = "Ver la publicación", _web_issue_url(project, posts[0])
    else:
        what = f"{len(posts)} publicaciones que salen hoy o mañana"
        base = _web_issue_url(project, posts[0]).split("/browse/")[0]
        button, link = "Ver mis notificaciones", f"{base}/notifications/"
    return {
        "subject": f"{project.name}: {asked_by} pidió cambios en {what}"[:200],
        "heading": f"Cambios del cliente en {project.name}",
        "paragraphs": [notify.greeting(user), *lines],
        "button": button,
        "link": link,
    }
