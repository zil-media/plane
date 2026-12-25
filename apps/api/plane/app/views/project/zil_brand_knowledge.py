# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The "Conocimiento" page of a brand: what is known of it, for the team. Never the client nor a guest."""

from functools import wraps

from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ROLE, allow_permission
from plane.utils.zil_brand_knowledge import (
    KnowledgeError,
    add,
    correct,
    items_of,
    knowledge_of,
    replace,
    restore,
    retire,
)

from ..base import BaseAPIView
from .zil_brand import brand_mapping


def on_brand(view):
    """For the active members of the project of a brand (admin or member), handing the view the brand; what
    the rules refuse is answered with its code."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    @wraps(view)
    def wrapped(self, request, slug, project_id, **kwargs):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        if not isinstance(request.data, dict):
            return Response({"error": "Send an object", "code": "invalid"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            return view(self, request, mapping, **kwargs)
        except KnowledgeError as exc:
            return Response(exc.body, status=exc.status)

    return wrapped


def item_response(mapping, row, user, created=False):
    item = items_of(mapping.zil_brand_id, user)[row.id]
    return Response(item, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ZilBrandKnowledgeEndpoint(BaseAPIView):
    """GET → {items, retired, pass, can_edit}. POST {id, topic, text, fixed, quote?, said_by?, said_on?, side?}
    → the new one; the same id sent again answers with the one there is."""

    @on_brand
    def get(self, request, mapping):
        return Response(knowledge_of(mapping.zil_brand_id, request.user))

    @on_brand
    def post(self, request, mapping):
        row, created = add(mapping.zil_brand_id, request.data, request.user)
        return item_response(mapping, row, request.user, created)


class ZilBrandKnowledgeDetailEndpoint(BaseAPIView):
    """PATCH {topic?, text?, fixed?} → corrects how it is written."""

    @on_brand
    def patch(self, request, mapping, pk):
        return item_response(mapping, correct(mapping.zil_brand_id, pk, request.data, request.user), request.user)


class ZilBrandKnowledgeReplaceEndpoint(BaseAPIView):
    """POST, as a new one plus `reason?` → the new one, in place of this."""

    @on_brand
    def post(self, request, mapping, pk):
        row, created = replace(mapping.zil_brand_id, pk, request.data, request.user)
        return item_response(mapping, row, request.user, created)


class ZilBrandKnowledgeRetireEndpoint(BaseAPIView):
    """POST {reason?} → it doesn't hold any more, and nothing takes its place."""

    @on_brand
    def post(self, request, mapping, pk):
        return item_response(mapping, retire(mapping.zil_brand_id, pk, request.data, request.user), request.user)


class ZilBrandKnowledgeRestoreEndpoint(BaseAPIView):
    """POST → a retired one holds again."""

    @on_brand
    def post(self, request, mapping, pk):
        return item_response(mapping, restore(mapping.zil_brand_id, pk, request.user), request.user)
