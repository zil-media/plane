# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The production portal ("Mis tandas"): the tandas a collaborator is the filmmaker of.

A collaborator (`ZilBrandClient` with a collaborator kind) is never a project member: what they see
is what leaves here, and only for the tandas they were put on. A tanda in a brand they no longer
collaborate with, archived or deleted, is a 404. What leaves is a whitelist: the tanda's date, place
and pieces (title, script, reference links), its internal comments, and "Grabado".
"""

# Python imports
from datetime import timedelta

# Django imports
from django.http import HttpResponseRedirect
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.db.models import FileAsset, IssueComment, IssueLink
from plane.settings.storage import S3Storage
from plane.utils.zil_client_portal import portal_unit
from plane.utils.zil_shoots import (
    MAX_SHOOTS,
    ShootError,
    drop_piece,
    internal_comment,
    pieces,
    record_shoot,
    shoot_for,
    shoots_of,
)

from .base import BaseAPIView
from .zil_portal import MAX_COMMENT, MAX_COMMENTS, _text_to_html

# a tanda recorded this long ago leaves "Grabadas" (the list stays short)
RECORDED_DAYS = 60


def _brand(mapping):
    project = mapping.project
    image = (project.logo_props or {}).get("image") or {}
    return {
        "id": str(project.id),
        "name": project.name,
        "logo_url": mapping.logo_url or image.get("url") or None,
        "color": mapping.color or None,
        "unit": portal_unit(mapping.workspace.slug),
    }


def _summary(shoot):
    tanda = shoot.issue
    mapping = shoot.filmmaker.brand_project
    return {
        "id": str(shoot.id),
        "name": tanda.name,
        "shoot_date": shoot.shoot_date.isoformat() if shoot.shoot_date else None,
        "location": shoot.location,
        "recorded_at": shoot.recorded_at.isoformat() if shoot.recorded_at else None,
        "pieces": pieces(tanda).count(),
        "brand": _brand(mapping),
    }


def _links(issue_ids):
    out = {}
    for link in IssueLink.objects.filter(issue_id__in=issue_ids).order_by("created_at"):
        if str(link.url or "").startswith(("https://", "http://")):
            out.setdefault(link.issue_id, []).append({"title": link.title or link.url, "url": link.url})
    return out


def _comment(comment, user):
    actor = comment.actor
    return {
        "id": str(comment.id),
        "html": comment.comment_html or "",
        "created_at": comment.created_at.isoformat(),
        "author": (actor.display_name or actor.first_name or actor.email.split("@")[0]) if actor else "",
        "avatar_url": actor.avatar_url if actor else None,
        "is_mine": bool(actor and actor.id == user.id),
    }


def _detail(shoot, user):
    tanda = shoot.issue
    rows = list(pieces(tanda))
    links = _links([tanda.id, *[piece.id for piece in rows]])
    comments = (
        IssueComment.objects.filter(issue_id=tanda.id, access="INTERNAL", parent__isnull=True)
        .select_related("actor")
        .order_by("created_at")[:MAX_COMMENTS]
    )
    return {
        **_summary(shoot),
        "description_html": tanda.description_html or "<p></p>",
        "recorded_link": shoot.recorded_link or None,
        # where the raw footage goes (JORNADAS/<date>): "Grabado" starts with it
        "drive_folder_url": shoot.drive_folder_url or None,
        "links": links.get(tanda.id, []),
        "pieces": [
            {
                "id": str(piece.id),
                "name": piece.name,
                "description_html": piece.description_html or "<p></p>",
                "links": links.get(piece.id, []),
            }
            for piece in rows
        ],
        "comments": [_comment(comment, user) for comment in comments],
    }


def _not_found():
    return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)


class PortalShootsEndpoint(BaseAPIView):
    """GET: the signed-in collaborator's tandas: upcoming (and undated) first, then recently recorded."""

    def get(self, request):
        since = timezone.now() - timedelta(days=RECORDED_DAYS)
        rows = [
            shoot
            for shoot in shoots_of(request.user)[:MAX_SHOOTS]
            if shoot.recorded_at is None or shoot.recorded_at >= since
        ]
        return Response({"shoots": [_summary(shoot) for shoot in rows]})


class PortalShootEndpoint(BaseAPIView):
    """GET: one tanda with its pieces, references and internal comments."""

    def get(self, request, shoot_id):
        shoot = shoot_for(request.user, shoot_id)
        if shoot is None:
            return _not_found()
        return Response(_detail(shoot, request.user))


class PortalShootRecordedEndpoint(BaseAPIView):
    """POST {link}: "Grabado". The tanda moves to "Edición" with its pieces; the team hears it."""

    def post(self, request, shoot_id):
        shoot = shoot_for(request.user, shoot_id)
        if shoot is None:
            return _not_found()
        try:
            record_shoot(shoot, (request.data or {}).get("link"), request.user)
        except ShootError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_detail(shoot, request.user))


class PortalShootCommentsEndpoint(BaseAPIView):
    """POST {text}: an internal comment on the tanda (the team reads it in Ops; the client never)."""

    def post(self, request, shoot_id):
        shoot = shoot_for(request.user, shoot_id)
        if shoot is None:
            return _not_found()
        text = str((request.data or {}).get("text") or "").strip()[:MAX_COMMENT]
        if not text:
            return Response({"error": "empty"}, status=status.HTTP_400_BAD_REQUEST)
        comment = internal_comment(shoot.issue, request.user, _text_to_html(text))
        return Response(_comment(comment, request.user), status=status.HTTP_201_CREATED)


class PortalShootPieceEndpoint(BaseAPIView):
    """DELETE: a piece that wasn't shot leaves the tanda (it stays in its state, for the next one)."""

    def delete(self, request, shoot_id, piece_id):
        shoot = shoot_for(request.user, shoot_id)
        if shoot is None or shoot.recorded_at is not None:
            return _not_found()
        if drop_piece(shoot, piece_id, request.user) is None:
            return _not_found()
        return Response(_detail(shoot, request.user))


class PortalShootAssetEndpoint(BaseAPIView):
    """GET: redirect to an image in the copy of the tanda or one of its pieces (the scripts)."""

    def get(self, request, shoot_id, asset_id):
        shoot = shoot_for(request.user, shoot_id)
        if shoot is None:
            return _not_found()
        issue_ids = [shoot.issue_id, *pieces(shoot.issue).values_list("id", flat=True)]
        asset = FileAsset.objects.filter(
            pk=asset_id,
            issue_id__in=issue_ids,
            entity_type__in=(
                FileAsset.EntityTypeContext.ISSUE_DESCRIPTION,
                FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
            ),
            is_uploaded=True,
            is_deleted=False,
        ).first()
        if asset is None:
            return _not_found()
        attributes = asset.attributes or {}
        url = S3Storage(request=request).generate_presigned_url(
            object_name=asset.asset.name,
            disposition="inline",
            filename=attributes.get("name"),
            content_type=attributes.get("type"),
        )
        return HttpResponseRedirect(url)
