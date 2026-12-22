# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The month of each brand for "Mis marcas": its scripts, its calendar in Ops and what Metricool has."""

# Python imports
from collections import Counter
from datetime import date, datetime, time, timedelta

# Django imports
from django.utils import timezone

# Module imports
from plane.db.models import (
    Issue,
    IssueComment,
    ZilBrandClient,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPostReview,
    ZilPublicationAlert,
    ZilPublicationTarget,
    ZilScript,
)
from plane.utils.zil_client_portal import (
    STATUS_APPROVED,
    STATUS_PREPARING,
    STATUS_REVIEW,
    STATUS_SCHEDULED,
    media_issue_ids,
    simple_status,
)
from plane.utils.zil_portal_activity import last_visits
from plane.utils.zil_publications import TZ, network_state

STORY = "historia"
# comments older than this without an answer are history, not something pending
UNANSWERED_DAYS = 60


def month_bounds(value):
    """The first day of "2026-12" and of the next month; None when it isn't a month."""
    try:
        year, month = (int(part) for part in str(value or "").split("-"))
        first = date(year, month, 1)
        return first, (first + timedelta(days=32)).replace(day=1)
    except (TypeError, ValueError, OverflowError):
        return None


def _spoke_last(project_id, clients, since):
    """The items where a client's comment is the last word between them and the team, with how many
    of their comments wait for an answer."""
    waiting = Counter()
    for issue_id, actor_id in (
        IssueComment.objects.filter(
            project_id=project_id,
            access="EXTERNAL",
            created_at__gte=since,
            issue__deleted_at__isnull=True,
            issue__archived_at__isnull=True,
        )
        .order_by("created_at")
        .values_list("issue_id", "actor_id")
    ):
        if actor_id in clients:
            waiting[issue_id] += 1
        else:
            waiting.pop(issue_id, None)
    return waiting


def _metricool(account, first, last, now):
    """({scheduled, published, failed} of the month's publications, {day: those that aren't stories}).
    What Ops scheduled is one post per network, and together they are one publication."""
    counts, days, together = Counter(scheduled=0, published=0, failed=0), Counter(), {}
    posts = ZilMetricoolPost.objects.filter(
        account=account,
        removed_at__isnull=True,
        publish_at__gte=datetime.combine(first, time.min, tzinfo=TZ),
        publish_at__lt=datetime.combine(last, time.min, tzinfo=TZ),
    )
    ours = {
        uuid: (publication, state)
        for uuid, publication, state in ZilPublicationTarget.objects.filter(account=account)
        .exclude(post_uuid="")
        .values_list("post_uuid", "publication_id", "state")
    }
    for post in posts:
        publication, state = ours.get(post.post_uuid, (post.pk, ""))
        states, _ = together.setdefault(publication, (set(), post))
        # what Ops stopped there is a draft in Metricool, and a failure for the team
        failed = state == ZilPublicationTarget.FAILED
        states |= {"failed"} if failed else {network_state(post, row, now) for row in post.networks}
    for states, post in together.values():
        if states & {"failed", "not_published"}:
            counts["failed"] += 1
        elif states <= {"published", "published_no_link"}:
            counts["published"] += 1
        elif states <= {"draft"}:
            continue
        else:
            counts["scheduled"] += 1
        if post.kind != "STORY":
            days[post.publish_at.astimezone(TZ).date()] += 1
    return dict(counts), days


def brand_board(mapping, first, last, now=None):
    """The month (`first` to the day before `last`) of a brand's project."""
    now = now or timezone.now()
    project = mapping.project
    clients = set(
        ZilBrandClient.objects.filter(brand_project=mapping, user__isnull=False).values_list("user_id", flat=True)
    )
    scripts = Counter(
        ZilScript.objects.filter(
            project=project,
            issue__deleted_at__isnull=True,
            issue__archived_at__isnull=True,
            issue__target_date__gte=first,
            issue__target_date__lt=last,
        ).values_list("status", flat=True)
    )
    issues = list(
        Issue.issue_objects.filter(
            project=project, target_date__gte=first, target_date__lt=last, zil_shoot__isnull=True
        )
        .exclude(state__group="cancelled")
        .select_related("state")
        .prefetch_related("labels")
    )
    waiting_answer = _spoke_last(project.id, clients, now - timedelta(days=UNANSWERED_DAYS))
    asked = set(ZilPostReview.objects.filter(project=project, rounds_used__gt=0).values_list("issue_id", flat=True))
    with_media = media_issue_ids([issue.id for issue in issues])
    calendar = Counter(unsent=0, waiting=0, changes=0, approved=0, missing_media=0)
    approved_days = Counter()
    changes = set()
    today = now.astimezone(TZ).date()
    for issue in issues:
        status = simple_status(issue.state)
        if status == STATUS_PREPARING:
            calendar["unsent"] += 1
        elif status == STATUS_REVIEW:
            if issue.id in asked and issue.id in waiting_answer:
                calendar["changes"] += 1
                changes.add(issue.id)
            else:
                calendar["waiting"] += 1
        else:
            calendar["approved"] += 1
            is_story = any(label.name.strip().lower() == STORY for label in issue.labels.all())
            if status in (STATUS_APPROVED, STATUS_SCHEDULED) and issue.target_date >= today and not is_story:
                approved_days[issue.target_date] += 1
        if status in (STATUS_REVIEW, STATUS_APPROVED, STATUS_SCHEDULED) and issue.id not in with_media:
            calendar["missing_media"] += 1

    account = ZilMetricoolAccount.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
    metricool, unscheduled = None, 0
    if account is not None and account.checked_at is not None:
        metricool, days = _metricool(account, first, last, now)
        # by day: which post is which isn't known until they are linked, but a day short of posts is
        unscheduled = sum(max(0, count - days[day]) for day, count in approved_days.items())
    visits = [seen for user_id, seen in last_visits(project).items() if user_id in clients]
    return {
        "scripts": {
            "draft": scripts[ZilScript.DRAFT],
            "with_client": scripts[ZilScript.REVIEW],
            "changes": scripts[ZilScript.CHANGES],
            "approved": scripts[ZilScript.APPROVED],
        },
        "calendar": dict(calendar),
        "metricool": metricool,
        # the open alerts, not the month's failures: those a person already dealt with aren't pending
        "attention": ZilPublicationAlert.objects.filter(account=account, resolved_at__isnull=True).count()
        if account
        else 0,
        "paused": account is not None and account.paused_at is not None,
        "unscheduled": unscheduled,
        "unanswered_comments": sum(count for issue_id, count in waiting_answer.items() if issue_id not in changes),
        "last_client_visit_days": (today - max(visits).astimezone(TZ).date()).days if visits else None,
    }
