# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The "Programación" tab of a brand, its Metricool account and the board of "Mis marcas"."""

# Python imports
from datetime import datetime, time, timedelta

# Django imports
from django.db import IntegrityError, transaction
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.db.models import (
    User,
    WorkspaceMember,
    ZilBrandOps,
    ZilBrandProject,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPublicationAlert,
    ZilPublicationTarget,
)
from plane.utils.zil_cm_board import brand_board, month_bounds
from plane.utils.zil_metricool import MetricoolError, list_accounts, metricool_enabled, sending_enabled
from plane.utils.zil_publications import (
    NETWORK_NAMES,
    STALE,
    TZ,
    AccountInUse,
    last_beat,
    link_account,
    network_state,
    unlink_account,
)
from ..base import BaseAPIView
from .zil_brand import brand_mapping, serialize_brand_project

# everything ahead is read once an hour
ACCOUNT_STALE = timedelta(minutes=90)
PLANNER_URL = "https://app.metricool.com/planner/calendar?blogId="


def _iso(moment):
    """In the brands' time (Argentina), so its digits are the ones to show wherever it is read."""
    return moment.astimezone(TZ).isoformat() if moment else None


def _person(user):
    return {"id": str(user.id), "name": user.display_name or user.first_name or user.email} if user else None


def serialize_post(post, now, ours=None):
    issue_id, cover, kind, title = (ours or {}).get(post.post_uuid) or (None, "", "", "")
    return {
        "id": str(post.id),
        "publish_at": _iso(post.publish_at),
        "text": post.text,
        # what the item is called: a story has no text to tell it by
        "title": title,
        # Metricool names the format only on Instagram and Facebook, and a carousel is a post there
        "kind": kind or post.kind,
        "files": post.files,
        # Metricool gives none for a video whose cover is one of its frames: the one chosen here
        "thumbnail": post.thumbnail or cover,
        # the item it was scheduled from, or None when someone loaded it straight in Metricool
        "issue_id": issue_id,
        "paused": post.paused,
        "networks": [
            {
                "network": row["network"],
                "state": network_state(post, row, now),
                "url": row["url"] or None,
                "detail": row["detail"] if row["status"] == "ERROR" else "",
            }
            for row in post.networks
        ],
    }


def client_message(alert):
    """What to send the client so they connect the account again, in their language: Spanish."""
    if alert.kind != ZilPublicationAlert.CONNECTION:
        return None
    network = NETWORK_NAMES.get(alert.network, alert.network)
    handle = alert.account.handles.get(alert.network, "")
    account = f"{network} (@{handle})" if handle and not handle.isdigit() and alert.network != "youtube" else network
    risk = {0: "", 1: " Hay 1 publicación programada que no va a salir hasta resolverlo."}.get(
        alert.at_risk, f" Hay {alert.at_risk} publicaciones programadas que no van a salir hasta resolverlo."
    )
    return (
        f"¡Hola! La cuenta de {account} se desconectó de la herramienta con la que programamos las publicaciones."
        f"{risk} Necesitamos que la vuelvas a conectar con el usuario administrador; son dos minutos. "
        "¿Cuándo podés y te paso los pasos?"
    )


def serialize_alert(alert, now):
    about = alert.publication
    ours = (
        {alert.post.post_uuid: (str(about.issue_id), about.cover_preview, about.kind, about.title)}
        if about and alert.post
        else None
    )
    return {
        "id": str(alert.id),
        "kind": alert.kind,
        "network": alert.network,
        "cause": alert.cause,
        "detail": alert.detail,
        "at_risk": alert.at_risk,
        "opened_at": _iso(alert.opened_at),
        "taken_by": _person(alert.taken_by),
        # a connection's is only the one that gave it away
        "post": serialize_post(alert.post, now, ours)
        if alert.post and alert.kind != ZilPublicationAlert.CONNECTION
        else None,
        "metricool_url": f"{PLANNER_URL}{alert.account.blog_id}" if alert.account else None,
        "client_message": client_message(alert),
        # the post scheduled from Ops it is about
        "publication": {
            "issue_id": str(alert.publication.issue_id),
            "title": alert.publication.title,
            "target": alert.key.split(":")[1] if alert.network else None,
        }
        if alert.publication
        else None,
    }


def _due(alert):
    """An account's own trouble before any post's, then by the date of the post."""
    of_a_post = alert.post is not None and alert.kind != ZilPublicationAlert.CONNECTION
    return (of_a_post, alert.post.publish_at if of_a_post else alert.opened_at)


def open_alerts(accounts):
    """The open alerts of these accounts, plus Metricool's own."""
    alerts = ZilPublicationAlert.objects.filter(resolved_at__isnull=True).select_related(
        "account", "post", "publication", "taken_by"
    )
    return sorted([a for a in alerts if a.account is None or a.account_id in accounts], key=_due)


def watch_health(now, account=None):
    """When Metricool was last read; for a brand, its account's own reading when that is what is late."""
    if account is not None and account.checked_at is not None and now - account.checked_at > ACCOUNT_STALE:
        return {"checked_at": _iso(account.checked_at), "stale": True}
    beat = last_beat()
    return {"checked_at": _iso(beat), "stale": beat is None or now - beat > STALE}


def serialize_account(account):
    return {
        "blog_id": account.blog_id,
        "name": account.name,
        "handles": account.handles,
        "checked_at": _iso(account.checked_at),
        "url": f"{PLANNER_URL}{account.blog_id}",
        "from_ops": account.from_ops,
        "paused_at": _iso(account.paused_at),
        "paused_by": _person(account.paused_by),
    }


def _is_workspace_admin(user, slug):
    return WorkspaceMember.objects.filter(
        workspace__slug=slug, member=user, role=ROLE.ADMIN.value, is_active=True
    ).exists()


class ZilProjectMetricoolEndpoint(BaseAPIView):
    """The brand's Metricool account, in the "Marca" tab. GET → which one it is; an admin of the
    workspace also gets every account to choose from (`options=1`). PUT {blog_id} links it and DELETE
    unlinks it, admins of the workspace only: one key opens every client's account."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        account = ZilMetricoolAccount.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
        can_link = metricool_enabled() and _is_workspace_admin(request.user, slug)
        data = {
            "enabled": metricool_enabled(),
            "can_link": can_link,
            "account": serialize_account(account) if account else None,
        }
        if can_link and request.query_params.get("options") == "1":
            try:
                profiles = list_accounts()
            except MetricoolError as exc:
                return Response({"error": "Metricool", "code": exc.code}, status=status.HTTP_502_BAD_GATEWAY)
            taken = dict(ZilMetricoolAccount.objects.values_list("blog_id", "zil_brand_id"))
            names = dict(
                ZilBrandProject.objects.filter(zil_brand_id__in=taken.values()).values_list(
                    "zil_brand_id", "project__name"
                )
            )
            data["options"] = sorted(
                (
                    {
                        "blog_id": blog_id,
                        "name": profile["name"],
                        "picture": profile["picture"],
                        "handles": profile["handles"],
                        "taken_by": names.get(taken[blog_id], "")
                        if blog_id in taken and taken[blog_id] != mapping.zil_brand_id
                        else None,
                    }
                    for blog_id, profile in profiles.items()
                ),
                key=lambda option: option["name"].lower(),
            )
        return Response(data, status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN], level="WORKSPACE")
    def put(self, request, slug, project_id):
        from plane.bgtasks.zil_publication_task import watch_publications

        mapping = brand_mapping(slug, project_id)
        if mapping is None or not metricool_enabled():
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        blog_id = str(request.data.get("blog_id") or "")
        try:
            profile = list_accounts().get(blog_id)
        except MetricoolError as exc:
            return Response({"error": "Metricool", "code": exc.code}, status=status.HTTP_502_BAD_GATEWAY)
        if profile is None:
            return Response({"error": "No such account", "code": "unknown"}, status=status.HTTP_400_BAD_REQUEST)
        if ZilMetricoolAccount.objects.filter(blog_id=blog_id).exclude(zil_brand_id=mapping.zil_brand_id).exists():
            return Response({"error": "Already another brand's", "code": "taken"}, status=status.HTTP_409_CONFLICT)
        try:
            account = link_account(mapping.zil_brand_id, blog_id, profile)
        except AccountInUse:
            return Response({"error": "Posts still scheduled", "code": "in_use"}, status=status.HTTP_409_CONFLICT)
        except IntegrityError:
            return Response({"error": "Already another brand's", "code": "taken"}, status=status.HTTP_409_CONFLICT)
        watch_publications.delay()
        return Response(
            {"enabled": True, "can_link": True, "account": serialize_account(account)}, status=status.HTTP_200_OK
        )

    @allow_permission([ROLE.ADMIN], level="WORKSPACE")
    def delete(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        try:
            with transaction.atomic():
                unlink_account(mapping.zil_brand_id)
                # or the next watch would link it again
                ZilBrandOps.objects.update_or_create(
                    zil_brand_id=mapping.zil_brand_id, defaults={"metricool_by_hand": True}
                )
        except AccountInUse:
            return Response({"error": "Posts still scheduled", "code": "in_use"}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ZilProjectPublicationsEndpoint(BaseAPIView):
    """GET ?month=2026-12 → what Metricool has for the brand that month, what needs someone's
    attention (whatever its month) and when it was last checked."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        bounds = month_bounds(request.query_params.get("month"))
        if bounds is None:
            return Response({"error": "Not a month"}, status=status.HTTP_400_BAD_REQUEST)
        now = timezone.now()
        account = ZilMetricoolAccount.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
        first, last = (datetime.combine(day, time.min, tzinfo=TZ) for day in bounds)
        posts = list(
            ZilMetricoolPost.objects.filter(
                account=account, removed_at__isnull=True, publish_at__gte=first, publish_at__lt=last
            ).order_by("publish_at")
        )
        ours = {
            uuid: (str(issue_id), cover, kind, title)
            for uuid, issue_id, cover, kind, title in ZilPublicationTarget.objects.filter(
                account=account, post_uuid__in=[post.post_uuid for post in posts]
            ).values_list(
                "post_uuid",
                "publication__issue_id",
                "publication__cover_preview",
                "publication__kind",
                "publication__title",
            )
        }
        return Response(
            {
                "enabled": metricool_enabled(),
                "sending": sending_enabled(),
                "account": serialize_account(account) if account else None,
                "watch": watch_health(now, account),
                "alerts": [serialize_alert(a, now) for a in open_alerts({account.pk})] if account else [],
                "posts": [serialize_post(post, now, ours) for post in posts] if account else [],
            },
            status=status.HTTP_200_OK,
        )


class ZilPublicationAlertEndpoint(BaseAPIView):
    """POST {action}: "take" (I'm on it: it won't go up to the admins), "release" or "resolve" (it's
    done). Answers 404 once it closed by itself."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, alert_id):
        mapping = brand_mapping(slug, project_id)
        alert = (
            mapping
            and ZilPublicationAlert.objects.filter(
                pk=alert_id, account__zil_brand_id=mapping.zil_brand_id, resolved_at__isnull=True
            )
            .select_related("account", "post", "publication", "taken_by")
            .first()
        )
        if not alert:
            return Response({"error": "Not open"}, status=status.HTTP_404_NOT_FOUND)
        now = timezone.now()
        action = request.data.get("action")
        if action == "take":
            alert.taken_by, alert.taken_at = request.user, now
        elif action == "release":
            alert.taken_by, alert.taken_at = None, None
        elif action == "resolve":
            alert.resolved_by, alert.resolved_at = request.user, now
            if alert.kind == ZilPublicationAlert.ACCOUNT_CHANGED:
                # they looked at the new account and it is the brand's
                alert.account.handles = {**alert.account.handles, alert.network: alert.evidence}
                alert.account.save(update_fields=["handles", "updated_at"])
        else:
            return Response({"error": "Unknown action"}, status=status.HTTP_400_BAD_REQUEST)
        alert.save(update_fields=["taken_by", "taken_at", "resolved_by", "resolved_at", "updated_at"])
        return Response(serialize_alert(alert, now), status=status.HTTP_200_OK)


class ZilCmBoardEndpoint(BaseAPIView):
    """GET ?month=2026-12 → the person's brands in the workspace, each with its month in numbers and
    what needs attention ("Mis marcas")."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], level="WORKSPACE")
    def get(self, request, slug):
        bounds = month_bounds(request.query_params.get("month"))
        if bounds is None:
            return Response({"error": "Not a month"}, status=status.HTTP_400_BAD_REQUEST)
        now = timezone.now()
        mappings = list(
            ZilBrandProject.objects.filter(
                workspace__slug=slug,
                kind=ZilBrandProject.BRAND_KIND,
                project__deleted_at__isnull=True,
                project__archived_at__isnull=True,
                project__project_projectmember__member=request.user,
                project__project_projectmember__role__gte=ROLE.MEMBER.value,
                project__project_projectmember__is_active=True,
                project__project_projectmember__deleted_at__isnull=True,
            )
            .select_related("project")
            .distinct()
        )
        brand_ids = [mapping.zil_brand_id for mapping in mappings]
        accounts = {a.pk: a.zil_brand_id for a in ZilMetricoolAccount.objects.filter(zil_brand_id__in=brand_ids)}
        cms = {ops.zil_brand_id: ops for ops in ZilBrandOps.objects.filter(zil_brand_id__in=brand_ids)}
        project_of = {mapping.zil_brand_id: mapping for mapping in mappings}
        alerts = []
        for alert in open_alerts(accounts):
            mapping = project_of[accounts[alert.account_id]] if alert.account_id else None
            alerts.append(
                {
                    **serialize_alert(alert, now),
                    "project_id": str(mapping.project_id) if mapping else None,
                    "brand_name": mapping.project.name if mapping else None,
                }
            )
        return Response(
            {
                "enabled": metricool_enabled(),
                "watch": watch_health(now) if accounts else None,
                "alerts": alerts,
                "brands": [
                    {
                        **serialize_brand_project(mapping),
                        "cms": self._names(cms.get(mapping.zil_brand_id)),
                        **brand_board(mapping, *bounds, now=now),
                    }
                    for mapping in mappings
                ],
            },
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _names(ops):
        if ops is None:
            return []
        people = User.objects.filter(zil_brand_ops_as_cm=ops, is_active=True).order_by("display_name")
        return [person.first_name or person.display_name for person in people]
