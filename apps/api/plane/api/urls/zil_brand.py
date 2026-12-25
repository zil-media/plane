# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from plane.api.views.zil_brand import (
    ApiBrandCalendarEndpoint,
    ApiBrandCallsEndpoint,
    ApiBrandFileEndpoint,
    ApiBrandFilesEndpoint,
    ApiBrandKnowledgeDetailEndpoint,
    ApiBrandKnowledgeEndpoint,
    ApiBrandKnowledgeReplaceEndpoint,
    ApiBrandKnowledgeRetireEndpoint,
    ApiBrandNewsEndpoint,
    ApiBrandPassEndpoint,
    ApiBrandReviewsEndpoint,
    ApiBrandScriptCommentsEndpoint,
    ApiBrandScriptEndpoint,
    ApiBrandScriptReviewEndpoint,
    ApiBrandScriptsEndpoint,
    ApiZilBrandsEndpoint,
)

BRAND = "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand"

urlpatterns = [
    path("workspaces/<str:slug>/zil-brands/", ApiZilBrandsEndpoint.as_view(), name="api-zil-brands"),
    path(f"{BRAND}/knowledge/", ApiBrandKnowledgeEndpoint.as_view(), name="api-brand-knowledge"),
    path(
        f"{BRAND}/knowledge/<uuid:pk>/",
        ApiBrandKnowledgeDetailEndpoint.as_view(),
        name="api-brand-knowledge-detail",
    ),
    path(
        f"{BRAND}/knowledge/<uuid:pk>/replace/",
        ApiBrandKnowledgeReplaceEndpoint.as_view(),
        name="api-brand-knowledge-replace",
    ),
    path(
        f"{BRAND}/knowledge/<uuid:pk>/retire/",
        ApiBrandKnowledgeRetireEndpoint.as_view(),
        name="api-brand-knowledge-retire",
    ),
    path(f"{BRAND}/scripts/", ApiBrandScriptsEndpoint.as_view(), name="api-brand-scripts"),
    path(f"{BRAND}/scripts/<uuid:script_id>/", ApiBrandScriptEndpoint.as_view(), name="api-brand-script"),
    path(
        f"{BRAND}/scripts/<uuid:script_id>/comments/",
        ApiBrandScriptCommentsEndpoint.as_view(),
        name="api-brand-script-comments",
    ),
    path(
        f"{BRAND}/scripts/<uuid:script_id>/review/",
        ApiBrandScriptReviewEndpoint.as_view(),
        name="api-brand-script-review",
    ),
    path(f"{BRAND}/reviews/", ApiBrandReviewsEndpoint.as_view(), name="api-brand-reviews"),
    path(f"{BRAND}/calendar/", ApiBrandCalendarEndpoint.as_view(), name="api-brand-calendar"),
    path(f"{BRAND}/calls/", ApiBrandCallsEndpoint.as_view(), name="api-brand-calls"),
    path(f"{BRAND}/files/", ApiBrandFilesEndpoint.as_view(), name="api-brand-files"),
    path(f"{BRAND}/files/<str:ref>/", ApiBrandFileEndpoint.as_view(), name="api-brand-file"),
    path(f"{BRAND}/news/", ApiBrandNewsEndpoint.as_view(), name="api-brand-news"),
    path(f"{BRAND}/pass/", ApiBrandPassEndpoint.as_view(), name="api-brand-pass"),
]
