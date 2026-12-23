# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The emails of what happened in the work items a person follows (plane.bgtasks.notification_task).

One email per person and workspace every fifteen minutes, with everything new in it. It used to be one
per work item every five: whoever moved the dates of twenty posts sent twenty emails to each follower."""

# Python imports
import logging
import re
from collections import defaultdict

# Third party imports
from bs4 import BeautifulSoup
from celery import shared_task

# Django imports
from django.conf import settings
from django.utils import timezone

# Module imports
from plane.bgtasks.agent_pipeline_task import SUPPORT_MAIL_RETRIES, nothing_was_sent, support_message
from plane.db.models import EmailNotificationLog, Issue, User
from plane.utils.exception_logger import log_exception

logger = logging.getLogger("plane.worker")

# the rest is in the inbox, one click away
MAX_ITEMS = 25
EXCERPT = 200
WHERE_TO_CHOOSE = "Qué te llega por mail se elige en Ops, en Configuración › Notificaciones."

CHANGED = {
    "name": "el nombre",
    "target_date": "la fecha",
    "start_date": "la fecha de inicio",
    "priority": "la prioridad",
    "labels": "las etiquetas",
    "assignees": "los asignados",
    "link": "los enlaces",
    "attachment": "los archivos",
    "parent": "el elemento padre",
    "cycles": "el ciclo",
    "modules": "el módulo",
}


@shared_task
def stack_email_notification():
    """Hand each person's pending notices to one email per workspace."""
    pending = list(
        EmailNotificationLog.objects.filter(processed_at__isnull=True)
        .order_by("created_at")
        .values_list("id", "receiver_id", "entity_identifier")
    )
    # what is about an item somebody deleted since then is not news any more
    workspaces = dict(
        Issue.objects.filter(pk__in={issue_id for _, _, issue_id in pending}).values_list("id", "workspace_id")
    )
    emails = defaultdict(list)
    for log_id, receiver_id, issue_id in pending:
        if issue_id in workspaces:
            emails[(receiver_id, workspaces[issue_id])].append(str(log_id))

    # Mark the logs processed before dispatching, so this update never races the
    # send tasks' `sent_at` updates on the same rows
    EmailNotificationLog.objects.filter(pk__in=[log_id for log_id, _, _ in pending]).update(processed_at=timezone.now())
    for (receiver_id, _), log_ids in emails.items():
        send_notifications_email.delay(str(receiver_id), log_ids)


def _name(user):
    return (user.display_name or user.first_name or user.email).strip() if user else "Alguien"


def _short(text):
    # joining the pieces of a text leaves a space before its commas
    text = re.sub(r" ([,.;:!?)])", r"\1", " ".join(text.split()))
    return text if len(text) <= EXCERPT else f"{text[:EXCERPT].rstrip()}…"


def _said(html, names, around=None):
    """What a comment says, with its mentions by name. `around` (a user id): only the block that
    mentions them, since a mention in a description comes with the whole description."""
    if not html or html == "None":
        return ""
    soup = BeautifulSoup(html, "html.parser")
    block = soup
    for mention in soup.find_all("mention-component"):
        who = mention.get("entity_identifier")
        if around and who == around:
            block = mention.parent
            around = None
        mention.replace_with(f"@{names.get(who, 'alguien')}")
    return _short(block.get_text(" "))


def _and(words):
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} y {words[-1]}"


def _news(logs, receiver_id, names):
    """What happened in one item, a sentence each. Whatever ended as it was before isn't told."""
    lines, state, changed = [], None, defaultdict(list)
    for log in logs:
        activity = (log.data or {}).get("issue_activity") or {}
        field, verb = activity.get("field"), activity.get("verb")
        who = names.get(str(log.triggered_by_id), "Alguien")
        if field == "state":
            state = (who, state[1] if state else activity.get("old_value"), activity.get("new_value"))
        elif field == "mention":
            said = _said(activity.get("new_value"), names, around=receiver_id)
            lines.append(f"{who} te mencionó: «{said}»" if said else f"{who} te mencionó")
        elif field == "comment":
            said = _said(activity.get("new_value"), names)
            if verb != "deleted" and said:
                lines.append(f"{who} {'editó su comentario' if verb == 'updated' else 'comentó'}: «{said}»")
        elif field == "assignees" and activity.get("new_identifier") == receiver_id:
            lines.append(f"{who} te lo asignó")
        else:
            what = CHANGED.get(field, "otros datos")
            if what not in changed[who]:
                changed[who].append(what)
    if state and state[1] != state[2]:
        lines.append(f"{state[0]} lo pasó de «{state[1]}» a «{state[2]}»")
    lines += [f"{who} cambió {_and(what)}" for who, what in changed.items()]
    # the same thing twice in a row is one piece of news
    return list(dict.fromkeys(lines))


def _names(logs):
    ids = {str(log.triggered_by_id) for log in logs}
    for log in logs:
        value = ((log.data or {}).get("issue_activity") or {}).get("new_value") or ""
        if "<mention-component" in value:
            soup = BeautifulSoup(value, "html.parser")
            ids |= {mention.get("entity_identifier") for mention in soup.find_all("mention-component")}
    return {str(user.id): _name(user) for user in User.objects.filter(pk__in=ids - {None, ""})}


def compose(receiver_id, logs):
    """(subject, paragraphs, button, link) of one person's email, or None when there is nothing to tell."""
    names = _names(logs)
    by_issue = defaultdict(list)
    for log in logs:
        by_issue[log.entity_identifier].append(log)
    issues = Issue.objects.filter(pk__in=by_issue).select_related("project", "workspace").in_bulk()
    news = [
        (issues[issue_id], lines)
        for issue_id, of_issue in by_issue.items()
        if issue_id in issues and (lines := _news(of_issue, str(receiver_id), names))
    ]
    if not news:
        return None

    base = (settings.WEB_URL or "").rstrip("/")
    first = news[0][0]
    if len(news) == 1:
        # control characters can't go in a subject
        subject = " ".join(f"{first.project.identifier}-{first.sequence_id} {first.name}".split())
        link = f"{base}/{first.workspace.slug}/browse/{first.project.identifier}-{first.sequence_id}/"
        return subject, [f"{line}." for line in news[0][1]], "Abrir", link

    projects = {issue.project_id for issue, _ in news}
    where = f" de {first.project.name}" if len(projects) == 1 else ""
    paragraphs = [
        f"{issue.project.identifier}-{issue.sequence_id} {' '.join(issue.name.split())}: {'. '.join(lines)}."
        for issue, lines in news[:MAX_ITEMS]
    ]
    if len(news) > MAX_ITEMS:
        paragraphs.append(f"Y {len(news) - MAX_ITEMS} más en tus notificaciones.")
    subject = " ".join(f"Novedades en {len(news)} elementos{where}".split())
    return subject, paragraphs, "Ver mis notificaciones", f"{base}/{first.workspace.slug}/notifications/"


@shared_task(bind=True, max_retries=SUPPORT_MAIL_RETRIES)
def send_notifications_email(self, receiver_id, email_notification_ids):
    logs = EmailNotificationLog.objects.filter(pk__in=email_notification_ids, sent_at__isnull=True)
    try:
        receiver = User.objects.filter(pk=receiver_id, is_active=True).first()
        email = compose(receiver_id, list(logs.order_by("created_at"))) if receiver else None
        if email is None:
            return
        subject, paragraphs, button, link = email
        message = support_message(
            receiver.email, subject, subject, [*paragraphs, WHERE_TO_CHOOSE], button, link, "Zil Ops"
        )
    except Exception as e:
        log_exception(e)
        return
    try:
        message.send()
    except Exception as e:
        if nothing_was_sent(e) and self.request.retries < SUPPORT_MAIL_RETRIES:
            logger.warning("notifications mail not sent (%s), will retry", e)
            raise self.retry(countdown=60 * (self.request.retries + 1))
        log_exception(e)
        return
    logs.update(sent_at=timezone.now())
