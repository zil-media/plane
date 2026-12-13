# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a brand's clients do in their portal, for the team: when they come in, which posts they
open and how much of each video they watch. Approvals are on `ZilPostReview` already.

Only clients are recorded: the team previewing the portal never is (the endpoints check that)."""

# Python imports
from datetime import timedelta

# Django imports
from django.db import IntegrityError, transaction
from django.utils import timezone

# Module imports
from plane.db.models import ZilBrandClient, ZilPortalVisit, ZilPostView, ZilVideoWatch

# a video's longest stretch the portal reports in one go, and how many stretches a row keeps
MAX_DURATION = 6 * 60 * 60
MAX_RANGES = 500


def record_visit(project, user, now=None):
    """The client is in the portal now: extend their current stretch or start a new one."""
    now = now or timezone.now()
    since = now - timedelta(minutes=ZilPortalVisit.STRETCH)
    updated = ZilPortalVisit.objects.filter(
        pk__in=ZilPortalVisit.objects.filter(project=project, user=user, last_seen_at__gte=since)
        .order_by("-last_seen_at")
        .values("pk")[:1]
    ).update(last_seen_at=now, updated_at=now)
    if not updated:
        ZilPortalVisit.objects.create(
            project=project, user=user, started_at=now, last_seen_at=now, created_by=user, updated_by=user
        )


def record_post_view(project, issue, user, now=None):
    """The client opened a post: count it unless they had it open a moment ago."""
    now = now or timezone.now()
    record_visit(project, user, now)
    since = now - timedelta(minutes=ZilPostView.STRETCH)
    try:
        with transaction.atomic():
            view, created = ZilPostView.objects.select_for_update().get_or_create(
                issue=issue,
                user=user,
                defaults={
                    "project": project,
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "created_by": user,
                    "updated_by": user,
                },
            )
            if not created:
                if view.last_seen_at < since:
                    view.views += 1
                view.last_seen_at = now
                view.save(update_fields=["views", "last_seen_at", "updated_at"])
    except IntegrityError:
        # the same opening reported twice at once: the other request counted it
        pass


def clean_ranges(raw, duration):
    """The stretches the portal reports, as whole seconds [[start, end]] within the video, or None
    when they aren't a list of pairs of numbers."""
    if not isinstance(raw, list) or len(raw) > MAX_RANGES:
        return None
    out = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return None
        start, end = pair
        if isinstance(start, bool) or isinstance(end, bool):
            return None
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            return None
        start, end = max(0, int(start)), min(duration, int(round(end)))
        if end > start:
            out.append([start, end])
    return out


def merge_ranges(ranges):
    """[[start, end]] sorted and merged where they touch or overlap, and the seconds they cover."""
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    merged = merged[:MAX_RANGES]
    return merged, sum(end - start for start, end in merged)


def record_watch(project, issue, user, media, name, ranges, duration, now=None, retry=True):
    """Add the seconds of a video the client just played to what they had watched of it."""
    now = now or timezone.now()
    try:
        with transaction.atomic():
            watch, _ = ZilVideoWatch.objects.select_for_update().get_or_create(
                issue=issue,
                user=user,
                media=media,
                defaults={"project": project, "last_watched_at": now, "created_by": user, "updated_by": user},
            )
            watch.seen, watch.watched = merge_ranges([*watch.seen, *ranges])
            watch.duration = max(watch.duration, duration)
            watch.name = name[:255] or watch.name
            watch.last_watched_at = now
            watch.save(update_fields=["seen", "watched", "duration", "name", "last_watched_at", "updated_at"])
    except IntegrityError:
        if not retry:
            raise
        # the first report of this video arrived twice at once: add it to the row the other one made
        return record_watch(project, issue, user, media, name, ranges, duration, now, retry=False)
    return watch


def last_visits(project):
    """{user id: when they were last in the portal} for the brand's clients."""
    out = {}
    for user_id, seen in (
        ZilPortalVisit.objects.filter(project=project)
        .order_by("user_id", "-last_seen_at")
        .values_list("user_id", "last_seen_at")
    ):
        out.setdefault(user_id, seen)
    return out


def _full_name(user):
    """A client's name as the team knows it, or "" (their display name is made up from their email)."""
    return f"{user.first_name or ''} {user.last_name or ''}".strip()


def post_activity(issue):
    """What the brand's clients did on a post, for its work item in Ops: who opened it (when, how many
    times) and how much of each video they watched, and who approved it. None when it was never
    published to them."""
    review = getattr(issue, "zil_review", None)
    if review is None or review.deleted_at is not None:
        return None
    clients = {
        client.user_id: client
        for client in ZilBrandClient.objects.filter(
            brand_project__project_id=issue.project_id, user__isnull=False, kind=ZilBrandClient.CLIENT_KIND
        ).select_related("user")
    }
    views = {view.user_id: view for view in ZilPostView.objects.filter(issue=issue)}
    watches = {}
    for watch in ZilVideoWatch.objects.filter(issue=issue).order_by("created_at"):
        watches.setdefault(watch.user_id, []).append(watch)
    people = []
    for user_id in {*views, *watches}:
        client = clients.get(user_id)
        if client is None:
            continue
        view = views.get(user_id)
        people.append(
            {
                "email": client.email,
                "name": _full_name(client.user),
                "first_seen_at": view.first_seen_at if view else None,
                "last_seen_at": view.last_seen_at if view else None,
                "views": view.views if view else 0,
                "videos": [
                    {
                        "media": watch.media,
                        "name": watch.name,
                        "watched": watch.watched,
                        "duration": watch.duration,
                        "last_watched_at": watch.last_watched_at,
                    }
                    for watch in watches.get(user_id, [])
                ],
            }
        )
    # most recent first: by their last opening of the post or of a video
    people.sort(
        key=lambda person: max(
            [when.timestamp() for when in [person["last_seen_at"]] if when]
            + [video["last_watched_at"].timestamp() for video in person["videos"]]
            or [0]
        ),
        reverse=True,
    )
    approver = clients.get(review.approved_by_id) if review.approved_by_id else None
    return {
        "published_at": review.started_at,
        "clients": people,
        "approved_at": review.approved_at,
        "approved_by": ((_full_name(approver.user) or approver.email) if approver else None)
        if review.approved_at
        else None,
    }
