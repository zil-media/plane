# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.authentication.views.zil_client_folders import parse_computed_at
from plane.authentication.views.zil_sync import ZilServiceView
from plane.db.models import Workspace
from plane.utils.zil_brand_projects import apply_brand_roster


class ZilBrandProjectsSyncEndpoint(ZilServiceView):
    """Zil pushes the brands a workspace works and who works on each: one private project per brand.

    POST {workspace_slug, brands: [{brandId, name, logo, color, status, members: [{email, role}],
    membersAuthoritative}], authoritative, computed_at, force?, dry_run?, template?, agents?}. `role` is
    member, guest or client (a brand's client contact: an Ops account and the brand's portal, no
    membership). `agents` are the emails of the Zil agents who carry the workspace's accounts: they are
    on every active brand. No ERP client data travels here. Answers the counters and one
    `{brandId, projectId, identifier, status, error, clients}` per brand, so Zil can link the brand
    to its project and show each client's portal access (`clients: [{email, status: active|invited|
    expired|never, invitedAt, lastLogin}]`). See plane.utils.zil_brand_projects.
    """

    def post(self, request):
        slug = str(request.data.get("workspace_slug") or "").strip().lower()
        brands = request.data.get("brands")
        if not slug or not isinstance(brands, list):
            return Response({"error": "workspace_slug and brands[] required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            computed_at = parse_computed_at(request.data.get("computed_at"))
        except ValueError:
            return Response(
                {"error": "computed_at must be an ISO 8601 time, not in the future"}, status=status.HTTP_400_BAD_REQUEST
            )
        workspace = Workspace.objects.filter(slug=slug).first()
        if workspace is None:
            return Response({"workspace": "missing", "brands": []}, status=status.HTTP_200_OK)
        stats = apply_brand_roster(
            workspace.id,
            brands,
            authoritative=request.data.get("authoritative") is True,
            computed_at=computed_at,
            force=request.data.get("force") is True,
            dry_run=request.data.get("dry_run") is True,
            template=request.data.get("template"),
            agents=request.data.get("agents") if isinstance(request.data.get("agents"), list) else (),
        )
        return Response(stats, status=status.HTTP_200_OK)
