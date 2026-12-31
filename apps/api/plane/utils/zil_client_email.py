# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a brand's client hears by email. Never of one post at a time.

- The calendar of a month (tell_month): "ya tenés el calendario de enero listo para revisar", the first time
  the team notifies them of it. What is added or corrected later says nothing by itself: when the team chooses
  to notify them again, the email says what changed since the last one.
- Scripts and answers (tell_clients): one email per batch. Each is kept as an EmailNotificationLog, and all of
  them leave together, of whatever brand, once the team stops for a few minutes
  (plane.bgtasks.email_notification_task). It is written from how things are when it leaves, so what was
  hidden, approved or deleted in between isn't in it.
"""

# Python imports
import hashlib
import json
from collections import defaultdict
from datetime import datetime

# Django imports
from django.db import transaction
from django.utils import timezone

# Module imports
from plane.db.models import (
    EmailNotificationLog,
    FileAsset,
    IssueComment,
    IssueLink,
    Page,
    ZilBrandClient,
    ZilClientPortal,
    ZilPageComment,
    ZilScript,
)

# EmailNotificationLog.entity of what is for a client; the team's is empty
CLIENT = "client_portal"
# EmailNotificationLog.entity_name, and what its entity_identifier is
SCRIPT = "client_script"  # the script
REPLY = "client_reply"  # the comment
PAGE_REPLY = "client_page_reply"  # the comment

MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

MAX_LISTED = 30
MAX_REPLIES = 10
EXCERPT = 600


def tell_clients(mapping, kind, ids, actor_id):
    """The news `ids` go in the next email of each of the brand's clients, with the rest of the batch."""
    from plane.bgtasks.email_notification_task import CLIENT_WAIT, send_client_email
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
    for user_id in users:
        send_client_email.apply_async(args=[str(user_id)], countdown=CLIENT_WAIT)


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
            visible_issues,
        )
        from plane.utils.zil_scripts import window

        self.scripts, self.replies, self.links, self.lines = [], [], set(), []
        mapping = _portal_mapping(project_id)
        # the portal was turned off, the brand paused or they aren't its client any more
        if (
            mapping is None
            or not ZilBrandClient.objects.filter(
                brand_project=mapping, user=user, kind=ZilBrandClient.CLIENT_KIND
            ).exists()
        ):
            return
        self.mapping = mapping
        project = mapping.project
        self.name = _line(project.name)
        self.link = portal_url(str(project.id))
        portal = ZilClientPortal.objects.select_related("project__workspace").get(project=project)
        ids = defaultdict(list)
        for log in logs:
            ids[log.entity_name].append(log.entity_identifier)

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
    from plane.utils.zil_client_portal import portal_url, reply_addresses

    by_project = defaultdict(list)
    for log in logs:
        by_project[(log.data or {}).get("project")].append(log)
    brands = [_Brand(user, project_id, of_project) for project_id, of_project in by_project.items()]
    brands = [brand for brand in brands if brand.lines]
    if not brands:
        return None

    scripts, replies = (sum(len(getattr(brand, what)) for brand in brands) for what in ("scripts", "replies"))
    names = [brand.name for brand in brands]
    where = _and(names) if len(names) < 4 else f"{len(names)} marcas"
    if scripts:
        answers = f", y {_count(replies, 'respuesta', 'respuestas')} del equipo" if replies else ""
        subject = f"Tenés {_count(scripts, 'guion', 'guiones')} para revisar en {where}{answers}"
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
        "reply_to": reply_addresses(*(brand.mapping for brand in brands)),
    }


# --- the calendar of a month ----------------------------------------------------------------------


def _prints(issues):
    """{id: print} of what the client sees of each post: a different one is a change to tell them."""
    from plane.utils.zil_publication_sheet import client_copy, client_files

    ids = [issue.id for issue in issues]
    of_ficha = client_files(ids)
    files = defaultdict(list)
    for issue_id, pk in FileAsset.objects.filter(
        issue_id__in=ids,
        entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        is_uploaded=True,
        is_deleted=False,
    ).values_list("issue_id", "id"):
        files[issue_id].append(str(pk))
    for issue_id, url in IssueLink.objects.filter(issue_id__in=ids).values_list("issue_id", "url"):
        files[issue_id].append(url)
    prints = {}
    for issue in issues:
        copy = client_copy(issue)
        shown = [
            issue.name,
            str(issue.target_date),
            str(issue.target_time),
            issue.description_html if copy is None else copy,
            of_ficha[issue.id] if issue.id in of_ficha else sorted(files[issue.id]),
        ]
        prints[str(issue.id)] = hashlib.sha256(json.dumps(shown, sort_keys=True, default=str).encode()).hexdigest()
    return prints


def tell_month(mapping, month):
    """Email the brand's clients about the calendar of `month` (its first day): that it is ready the first
    time, what changed since they were last told the others. Returns who it went to; nobody when no client
    signed in yet, nothing of that month is shared (and then it doesn't count as told) or nothing changed."""
    from plane.utils.agent_pipeline import notify
    from plane.utils.zil_client_portal import (
        _clients_of,
        portal_url,
        post_review_status,
        reply_addresses,
        visible_issues,
    )

    clients = _clients_of(mapping)
    project = mapping.project
    issues = list(
        visible_issues(project)
        .filter(target_date__year=month.year, target_date__month=month.month)
        .select_related("state", "zil_review")
        .order_by("target_date", "target_time", "sequence_id")
    )
    if not clients or not issues:
        return []
    key = f"{month:%Y-%m}"
    prints = _prints(issues)
    seen = {}
    with transaction.atomic():
        portal = ZilClientPortal.objects.select_for_update().get(project=project)
        before = portal.told_months.get(key)
        if before is not None:
            seen = before["posts"]
            if all(seen.get(pk) == shown for pk, shown in prints.items()):
                return []
        portal.told_months = {**portal.told_months, key: {"at": timezone.now().isoformat(), "posts": prints}}
        portal.save(update_fields=["told_months", "updated_at"])

    new = [issue for issue in issues if str(issue.id) not in seen]
    changed = [issue for issue in issues if seen.get(str(issue.id), prints[str(issue.id)]) != prints[str(issue.id)]]
    calendar = f"el calendario de {MONTHS[month.month - 1]} de {_line(project.name)}"
    lines = []
    if before is None:
        subject = f"Ya tenés {calendar} listo para revisar"
        lines.append(f"Tiene {_count(len(issues), 'publicación', 'publicaciones')}. Entrá y contanos qué te parece.")
    else:
        subject = f"Hay cambios en {calendar}" if changed else f"Hay publicaciones nuevas en {calendar}"
        if changed:
            lines += ["Lo que cambió:", *_listed([issue.name for issue in changed])]
        if new:
            lines += ["Lo que sumamos:", *_listed([issue.name for issue in new])]
    # what they can still do, only of the posts they haven't answered
    windows = [post_review_status(portal, issue, getattr(issue, "zil_review", None)) for issue in new]
    windows = [window for window in windows if window["open"] and not window["used"]]
    if windows and (portal.change_rounds or portal.change_days):
        lines.append(_terms(portal, windows, "publicación"))
    reply_to = reply_addresses(mapping)
    for email in clients:
        notify.send(
            email,
            subject,
            subject,
            ["Hola,", *lines],
            "Ver el calendario",
            portal_url(f"{project.id}?month={key}"),
            signature=f"Equipo de {_line(project.name)}",
            reply_to=reply_to,
        )
    return clients
