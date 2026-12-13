# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from plane.space.views.zil_portal import (
    PortalApproveEndpoint,
    PortalAssetEndpoint,
    PortalBrandEndpoint,
    PortalBrandsEndpoint,
    PortalCommentsEndpoint,
    PortalDocumentCommentsEndpoint,
    PortalDocumentEndpoint,
    PortalDocumentsEndpoint,
    PortalDraftEndpoint,
    PortalDraftsEndpoint,
    PortalDriveStreamEndpoint,
    PortalInviteEndpoint,
    PortalPostEndpoint,
    PortalPostsEndpoint,
    PortalPostViewEndpoint,
    PortalSendChangesEndpoint,
    PortalVideoWatchEndpoint,
    PortalVisitEndpoint,
)
from plane.space.views.zil_portal_shoots import (
    PortalShootAssetEndpoint,
    PortalShootCommentsEndpoint,
    PortalShootEndpoint,
    PortalShootPieceEndpoint,
    PortalShootRecordedEndpoint,
    PortalShootsEndpoint,
)
from plane.space.views.zil_portal_scripts import (
    PortalScriptBatchEndpoint,
    PortalScriptBatchesEndpoint,
    PortalScriptSendEndpoint,
    PortalScriptVerdictEndpoint,
)

urlpatterns = [
    path("portal/", PortalBrandsEndpoint.as_view(), name="zil-portal-brands"),
    path("portal/invite/<str:token>/", PortalInviteEndpoint.as_view(), name="zil-portal-invite"),
    # the production portal ("Mis tandas"): before <uuid:project_id>, which would never match "shoots"
    path("portal/shoots/", PortalShootsEndpoint.as_view(), name="zil-portal-shoots"),
    path("portal/shoots/<uuid:shoot_id>/", PortalShootEndpoint.as_view(), name="zil-portal-shoot"),
    path(
        "portal/shoots/<uuid:shoot_id>/recorded/",
        PortalShootRecordedEndpoint.as_view(),
        name="zil-portal-shoot-recorded",
    ),
    path(
        "portal/shoots/<uuid:shoot_id>/comments/",
        PortalShootCommentsEndpoint.as_view(),
        name="zil-portal-shoot-comments",
    ),
    path(
        "portal/shoots/<uuid:shoot_id>/assets/<uuid:asset_id>/",
        PortalShootAssetEndpoint.as_view(),
        name="zil-portal-shoot-asset",
    ),
    path(
        "portal/shoots/<uuid:shoot_id>/pieces/<uuid:piece_id>/",
        PortalShootPieceEndpoint.as_view(),
        name="zil-portal-shoot-piece",
    ),
    path("portal/<uuid:project_id>/", PortalBrandEndpoint.as_view(), name="zil-portal-brand"),
    path("portal/<uuid:project_id>/posts/", PortalPostsEndpoint.as_view(), name="zil-portal-posts"),
    path("portal/<uuid:project_id>/posts/<uuid:issue_id>/", PortalPostEndpoint.as_view(), name="zil-portal-post"),
    path("portal/<uuid:project_id>/visit/", PortalVisitEndpoint.as_view(), name="zil-portal-visit"),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/view/",
        PortalPostViewEndpoint.as_view(),
        name="zil-portal-post-view",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/watch/",
        PortalVideoWatchEndpoint.as_view(),
        name="zil-portal-video-watch",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/comments/",
        PortalCommentsEndpoint.as_view(),
        name="zil-portal-comments",
    ),
    path("portal/<uuid:project_id>/documents/", PortalDocumentsEndpoint.as_view(), name="zil-portal-documents"),
    path(
        "portal/<uuid:project_id>/documents/<uuid:page_id>/",
        PortalDocumentEndpoint.as_view(),
        name="zil-portal-document",
    ),
    path(
        "portal/<uuid:project_id>/documents/<uuid:page_id>/comments/",
        PortalDocumentCommentsEndpoint.as_view(),
        name="zil-portal-document-comments",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/drafts/",
        PortalDraftsEndpoint.as_view(),
        name="zil-portal-drafts",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/drafts/<uuid:draft_id>/",
        PortalDraftEndpoint.as_view(),
        name="zil-portal-draft",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/send-changes/",
        PortalSendChangesEndpoint.as_view(),
        name="zil-portal-send-changes",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/approve/",
        PortalApproveEndpoint.as_view(),
        name="zil-portal-approve",
    ),
    path(
        "portal/<uuid:project_id>/posts/<uuid:issue_id>/drive/<str:file_id>/",
        PortalDriveStreamEndpoint.as_view(),
        name="zil-portal-drive-stream",
    ),
    path(
        "portal/<uuid:project_id>/assets/<uuid:asset_id>/",
        PortalAssetEndpoint.as_view(),
        name="zil-portal-asset",
    ),
    path("portal/<uuid:project_id>/scripts/", PortalScriptBatchesEndpoint.as_view(), name="zil-portal-scripts"),
    path(
        "portal/<uuid:project_id>/scripts/<uuid:batch_id>/",
        PortalScriptBatchEndpoint.as_view(),
        name="zil-portal-script-batch",
    ),
    path(
        "portal/<uuid:project_id>/scripts/<uuid:batch_id>/<uuid:script_id>/verdict/",
        PortalScriptVerdictEndpoint.as_view(),
        name="zil-portal-script-verdict",
    ),
    path(
        "portal/<uuid:project_id>/scripts/<uuid:batch_id>/send/",
        PortalScriptSendEndpoint.as_view(),
        name="zil-portal-script-send",
    ),
]
