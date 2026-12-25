# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a Zil agent may write on a brand's project through the public API. What a client reads comes out of
that project, so there an agent writes only what stays inside; the brand's own endpoints
(`plane.api.views.zil_brand`) have their rules."""

import uuid

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS

from plane.db.models import FileAsset, Issue, IssueComment, ZilBrandProject
from plane.utils.zil_agents import is_agent


def _is_uuid(value):
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


class AgentOnBrandMixin:
    """For the base views of the public API: on a brand's project an agent writes nothing, whatever the
    route, except the methods a view opens in `agent_brand_methods`. People, and agents on any other
    project, are not affected."""

    agent_brand_methods = ()

    def check_permissions(self, request):
        if (
            request.method not in SAFE_METHODS
            and request.user.is_authenticated
            and is_agent(request.user)
            and self._touches_a_brand(request)
        ):
            if request.method not in self.agent_brand_methods:
                self.refuse_agent("On a brand's project an agent only reads and writes internal comments")
            self.check_agent_on_brand(request)
        super().check_permissions(request)

    def check_agent_on_brand(self, request):
        """What a method opened to agents still refuses them."""

    def refuse_agent(self, message):
        raise PermissionDenied({"error": message, "code": "agent_on_brand"})

    def _touches_a_brand(self, request):
        """Whether it writes on a brand: the project of the URL or, from another one, the project, the work
        items or the asset it names."""
        data = request.data if isinstance(request.data, dict) else {}
        projects = [self.project_id, data.get("project_id")]
        # a form sends a list as the same key many times
        items = data.getlist("issues") if hasattr(data, "getlist") else data.get("issues")
        items = [pk for pk in (*(items if isinstance(items, list) else []), data.get("parent")) if _is_uuid(pk)]
        if items:
            projects += Issue.objects.filter(pk__in=items).values_list("project_id", flat=True)
        if self.kwargs.get("asset_id"):
            projects += FileAsset.objects.filter(pk=self.kwargs["asset_id"]).values_list("project_id", flat=True)
        return ZilBrandProject.objects.filter(
            project_id__in=[pk for pk in projects if _is_uuid(pk)], kind=ZilBrandProject.BRAND_KIND
        ).exists()


class AgentCommentMixin:
    """The comments of a work item: on a brand an agent writes internal ones and edits its own."""

    def check_agent_on_brand(self, request):
        if isinstance(request.data, dict) and request.data.get("access", "INTERNAL") != "INTERNAL":
            self.refuse_agent(
                "On a brand's project an agent only writes internal comments: the client reads the others"
            )
        if (
            self.kwargs.get("pk")
            and not IssueComment.objects.filter(
                pk=self.kwargs["pk"], created_by=request.user, access="INTERNAL"
            ).exists()
        ):
            self.refuse_agent("On a brand's project an agent only edits its own internal comments")
