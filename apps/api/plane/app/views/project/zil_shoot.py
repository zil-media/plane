# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A work item as a tanda (plane.utils.zil_shoots): its shoot date, place and filmmaker."""

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.db.models import Issue, ZilShoot
from plane.utils.zil_shoots import (
    ShootError,
    brand_mapping_of,
    collaborators_of,
    save_shoot,
    serialize_shoot,
)
from plane.utils.zil_shoots import _person as person
from ..base import BaseAPIView


class ZilIssueShootEndpoint(BaseAPIView):
    """GET: the work item's tanda (null when it is none) and the brand's collaborators to pick the
    filmmaker from. PUT {shoot_date?, location?, filmmaker_id?}: make it a tanda or change it.
    DELETE: it stops being a tanda (its pieces stay its sub-items)."""

    def _issue(self, slug, project_id, issue_id):
        return (
            Issue.issue_objects.filter(workspace__slug=slug, project_id=project_id, pk=issue_id)
            .select_related("state")
            .first()
        )

    def _answer(self, issue):
        mapping = brand_mapping_of(issue.project_id)
        shoot = ZilShoot.objects.filter(issue=issue).select_related("filmmaker__user").first()
        return Response(
            {
                "is_brand": mapping is not None,
                "shoot": serialize_shoot(shoot, issue) if shoot else None,
                "collaborators": [person(row) for row in collaborators_of(mapping)],
            }
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, issue_id):
        issue = self._issue(slug, project_id, issue_id)
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return self._answer(issue)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def put(self, request, slug, project_id, issue_id):
        issue = self._issue(slug, project_id, issue_id)
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if issue.parent_id is not None and not ZilShoot.objects.filter(issue=issue).exists():
            # a piece of a tanda is never a tanda itself
            return Response({"error": "is_piece"}, status=status.HTTP_400_BAD_REQUEST)
        data = request.data if isinstance(request.data, dict) else {}
        try:
            save_shoot(
                issue, {k: data[k] for k in ("shoot_date", "location", "filmmaker_id") if k in data}, request.user
            )
        except ShootError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return self._answer(issue)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, issue_id):
        issue = self._issue(slug, project_id, issue_id)
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        ZilShoot.objects.filter(issue=issue).delete(soft=False)
        return self._answer(issue)
