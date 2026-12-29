# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a brand's client hears by email: one a day, with everything new in all their brands.

What the team shares, sends or answers is kept as an EmailNotificationLog and goes in the email of the
next working morning (plane.bgtasks.email_notification_task). Only what would be late by then doesn't
wait: a post that goes out, or whose time for changes ends, by that day. The email is written from how
things are when it leaves, so what was hidden, approved or deleted in between isn't in it.
"""

# Python imports
from collections import defaultdict
from datetime import datetime, time, timedelta

# Module imports
from plane.db.models import (
    EmailNotificationLog,
    IssueComment,
    Page,
    ZilBrandClient,
    ZilClientPortal,
    ZilPageComment,
    ZilScript,
)
from plane.utils.zil_publications import TZ

# EmailNotificationLog.entity of what is for a client; the team's is empty
CLIENT = "client_portal"
# EmailNotificationLog.entity_name, and what its entity_identifier is
POST = "client_post"  # the item
SCRIPT = "client_script"  # the script
REPLY = "client_reply"  # the comment
PAGE_REPLY = "client_page_reply"  # the comment

# when the daily email leaves, Monday to Friday ("zil-daily-email" in plane.celery)
MORNING = time(9)

MAX_LISTED = 30
MAX_REPLIES = 10
EXCERPT = 600


def next_email_day(now):
    """The day of the first daily email after `now`."""
    here = now.astimezone(TZ)
    day = here.date() if here.time() < MORNING else here.date() + timedelta(days=1)
    while day.weekday() > 4:
        day += timedelta(days=1)
    return day


def cannot_wait(now, target_date=None, deadline=None):
    """Whether the next daily email would be too late for something that goes out on `target_date`, or
    that the client can change until `deadline` (as review_status gives it)."""
    day = next_email_day(now)
    if target_date is not None and now.astimezone(TZ).date() <= target_date <= day:
        return True
    return deadline is not None and datetime.fromisoformat(deadline).astimezone(TZ).date() <= day


def tell_clients(mapping, kind, ids, actor_id, urgent=False):
    """Keep the news `ids` for the email of each of the brand's clients. `urgent`: it leaves in minutes."""
    from plane.bgtasks.email_notification_task import send_client_email_soon
    from plane.utils.zil_client_portal import client_accounts

    users = list(client_accounts(mapping).values_list("user_id", flat=True))
    EmailNotificationLog.objects.bulk_create(
        EmailNotificationLog(
            receiver_id=user_id,
            triggered_by_id=actor_id,
            entity=CLIENT,
            entity_name=kind,
            entity_identifier=pk,
            data={"project": str(mapping.project_id)},
        )
        for user_id in users
        for pk in ids
    )
    if urgent:
        for user_id in users:
            send_client_email_soon(user_id)


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _and(words):
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} y {words[-1]}"


def _line(text):
    return " ".join(str(text or "").split())


def _listed(names):
    lines = [f"• {_line(name)}" for name in names[:MAX_LISTED]]
    return lines if len(names) <= MAX_LISTED else [*lines, f"Y {len(names) - MAX_LISTED} más."]


def _terms(portal, windows, what):
    """The rounds of changes they have for each one, and until when (the first that ends)."""
    from plane.utils.zil_client_portal import _brand_timezone

    terms = []
    if portal.change_rounds:
        terms.append(f"{_count(portal.change_rounds, 'ronda', 'rondas')} de cambios por {what}")
    ends = [datetime.fromisoformat(window["deadline"]) for window in windows if window["deadline"]]
    if ends:
        terms.append(f"tiempo hasta el {min(ends).astimezone(_brand_timezone(portal)):%d/%m}")
    return f"Tenés {_and(terms)}." if terms else "Contanos qué te parece."


class _Brand:
    """What is new for a client in one brand."""

    def __init__(self, user, project_id, logs):
        from plane.utils.zil_client_portal import (
            _portal_mapping,
            comment_text,
            folder_pages,
            portal_url,
            post_review_status,
            visible_issues,
        )
        from plane.utils.zil_scripts import window

        self.posts, self.scripts, self.replies, self.links, self.lines = [], [], [], set(), []
        mapping = _portal_mapping(project_id)
        # the portal was turned off, the brand paused or they aren't its client any more
        if (
            mapping is None
            or not ZilBrandClient.objects.filter(
                brand_project=mapping, user=user, kind=ZilBrandClient.CLIENT_KIND
            ).exists()
        ):
            return
        project = mapping.project
        self.name = _line(project.name)
        self.link = portal_url(str(project.id))
        portal = ZilClientPortal.objects.select_related("project__workspace").get(project=project)
        ids = defaultdict(list)
        for log in logs:
            ids[log.entity_name].append(log.entity_identifier)

        windows = []
        for issue in (
            visible_issues(project)
            .filter(pk__in=ids[POST], zil_review__approved_at__isnull=True)
            .select_related("state", "zil_review")
            .order_by("target_date", "sequence_id")
        ):
            status = post_review_status(portal, issue, getattr(issue, "zil_review", None))
            if status["reason"] == "published":
                continue
            self.posts.append(issue)
            windows.append(status)
            self.links.add((portal_url(f"{project.id}?post={issue.id}"), "Ver la publicación"))
        if self.posts:
            self.lines += [
                f"Para revisar en el calendario de {self.name}:",
                *_listed([issue.name for issue in self.posts]),
                _terms(portal, windows, "publicación"),
            ]

        self.scripts = list(
            ZilScript.objects.filter(pk__in=ids[SCRIPT], status=ZilScript.REVIEW, issue__deleted_at__isnull=True)
            .select_related("issue", "batch")
            .order_by("batch__created_at", "position", "created_at")
        )
        by_batch = defaultdict(list)
        for script in self.scripts:
            by_batch[script.batch].append(script)
        for batch, scripts in by_batch.items():
            self.links.add((portal_url(f"{project.id}?scripts={batch.id}"), "Revisar los guiones"))
            self.lines += [
                f"Guiones para revisar de «{_line(batch.title)}», de {self.name}:",
                *_listed([script.issue.name for script in scripts]),
                _terms(portal, [window(portal, script) for script in scripts], "guion"),
            ]

        for comment in IssueComment.objects.filter(
            pk__in=ids[REPLY], access="EXTERNAL", issue__in=visible_issues(project)
        ).select_related("issue"):
            self._answered(comment, comment.issue.name, portal_url(f"{project.id}?post={comment.issue_id}"))
        pages = folder_pages(portal) if ids[PAGE_REPLY] else Page.objects.none()
        for comment in ZilPageComment.objects.filter(pk__in=ids[PAGE_REPLY], page__in=pages).select_related("page"):
            self._answered(comment, comment.page.name, portal_url(f"{project.id}?tab=documents&doc={comment.page_id}"))
        if self.replies:
            self.replies.sort(key=lambda reply: reply[0].created_at)
            self.lines.append(f"El equipo de {self.name} te respondió:")
            self.lines += [
                f"• «{_line(where) or 'Sin título'}»: {_line(comment_text(comment))[:EXCERPT] or '(sin texto)'}"
                for comment, where in self.replies[:MAX_REPLIES]
            ]
            if len(self.replies) > MAX_REPLIES:
                self.lines.append(f"Y {_count(len(self.replies) - MAX_REPLIES, 'respuesta', 'respuestas')} más.")

    def _answered(self, comment, where, link):
        self.replies.append((comment, where))
        self.links.add((link, "Ver la respuesta"))


def compose_client(user, logs):
    """The email of a client with everything in `logs` that is still so, or None when nothing is."""
    from plane.utils.zil_client_portal import portal_url

    by_project = defaultdict(list)
    for log in logs:
        by_project[(log.data or {}).get("project")].append(log)
    brands = [_Brand(user, project_id, of_project) for project_id, of_project in by_project.items()]
    brands = [brand for brand in brands if brand.lines]
    if not brands:
        return None

    posts, scripts, replies = (
        sum(len(getattr(brand, what)) for brand in brands) for what in ("posts", "scripts", "replies")
    )
    to_review = [_count(posts, "publicación", "publicaciones")] if posts else []
    to_review += [_count(scripts, "guion", "guiones")] if scripts else []
    names = [brand.name for brand in brands]
    where = _and(names) if len(names) < 4 else f"{len(names)} marcas"
    if to_review:
        answers = f", y {_count(replies, 'respuesta', 'respuestas')} del equipo" if replies else ""
        subject = f"Tenés {_and(to_review)} para revisar en {where}{answers}"
    else:
        subject = f"Te respondieron en {where}"

    links = set().union(*(brand.links for brand in brands))
    urls = {url for url, _ in links}
    if len(urls) == 1:
        link, button = min(links)
    elif len(brands) == 1:
        link, button = brands[0].link, "Ver el calendario"
    else:
        link, button = portal_url(), "Ver mis marcas"
    return {
        "subject": subject,
        "paragraphs": ["Hola,", *(line for brand in brands for line in brand.lines)],
        "button": button,
        "link": link,
        "signature": f"Equipo de {_and(names)}",
    }
