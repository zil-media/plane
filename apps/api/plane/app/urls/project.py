# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from plane.app.views import (
    ProjectViewSet,
    DeployBoardViewSet,
    ProjectInvitationsViewset,
    ProjectMemberViewSet,
    ProjectMemberUserEndpoint,
    ProjectJoinEndpoint,
    ProjectUserViewsEndpoint,
    ProjectIdentifierEndpoint,
    ProjectFavoritesViewSet,
    UserProjectInvitationsViewset,
    UserProjectRolesEndpoint,
    ProjectArchiveUnarchiveEndpoint,
    ProjectMemberPreferenceEndpoint,
)
from plane.app.views.project.zil_brand import (
    ZilProjectPostShareEndpoint,
    ZilProjectPublishEndpoint,
    ZilProjectVideoAlertsEndpoint,
    ZilMyBrandsEndpoint,
    ZilProjectBrandAssetDetailEndpoint,
    ZilProjectBrandAssetsEndpoint,
    ZilProjectBrandEndpoint,
    ZilProjectPortalEndpoint,
    ZilProjectPostActivityEndpoint,
    ZilProjectPortalInviteEndpoint,
    ZilProjectClientAccessEndpoint,
    ZilProjectClientAccessDetailEndpoint,
    ZilPageClientCommentsEndpoint,
    ZilPageClientCommentDetailEndpoint,
)
from plane.app.views.project.zil_brand_knowledge import (
    ZilBrandKnowledgeDetailEndpoint,
    ZilBrandKnowledgeEndpoint,
    ZilBrandKnowledgeReplaceEndpoint,
    ZilBrandKnowledgeRestoreEndpoint,
    ZilBrandKnowledgeRetireEndpoint,
)
from plane.app.views.project.zil_publications import (
    ZilCmBoardEndpoint,
    ZilProjectMetricoolEndpoint,
    ZilProjectPublicationsEndpoint,
    ZilPublicationAlertEndpoint,
)
from plane.app.views.project.zil_publication_sheets import (
    ZilPublicationActionEndpoint,
    ZilPublicationLinkEndpoint,
    ZilPublicationMediaEndpoint,
    ZilPublicationMoveEndpoint,
    ZilPublicationPauseAllEndpoint,
    ZilPublicationPlanEndpoint,
    ZilPublicationReviewEndpoint,
    ZilPublicationSendEndpoint,
    ZilPublicationSettingsEndpoint,
    ZilPublicationSheetEndpoint,
    ZilPublicationStatesEndpoint,
    ZilPublicationStoriesEndpoint,
)
from plane.app.views.project.zil_shoot import ZilIssueShootEndpoint
from plane.app.views.project.zil_scripts import (
    ZilScriptBatchDetailEndpoint,
    ZilScriptBatchesEndpoint,
    ZilScriptByIssueEndpoint,
    ZilScriptCommentsEndpoint,
    ZilScriptImportDetailEndpoint,
    ZilScriptImportEndpoint,
    ZilScriptImportTemplateEndpoint,
    ZilScriptBatchScriptsEndpoint,
    ZilScriptBatchReviewEndpoint,
    ZilScriptBatchSendEndpoint,
    ZilScriptBatchShootEndpoint,
    ZilScriptDetailEndpoint,
    ZilScriptReviewEndpoint,
    ZilScriptVersionsEndpoint,
    VideoCoverEndpoint,
)


urlpatterns = [
    # Zil shoots: a work item as a tanda (date, place, filmmaker; its pieces are its sub-items)
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:issue_id>/zil-shoot/",
        ZilIssueShootEndpoint.as_view(),
        name="zil-issue-shoot",
    ),
    # Zil scripts: the "Guiones" tab of a brand (batches written straight in Ops)
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/",
        ZilScriptBatchesEndpoint.as_view(),
        name="zil-script-batches",
    ),
    # "Importar guiones": a pasted or uploaded document becomes a tab of scripts
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/import/",
        ZilScriptImportEndpoint.as_view(),
        name="zil-script-import",
    ),
    path("video-cover/", VideoCoverEndpoint.as_view(), name="video-cover"),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/import/template/",
        ZilScriptImportTemplateEndpoint.as_view(),
        name="zil-script-import-template",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/import/<str:import_id>/",
        ZilScriptImportDetailEndpoint.as_view(),
        name="zil-script-import-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/",
        ZilScriptBatchDetailEndpoint.as_view(),
        name="zil-script-batch-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/by-issue/<uuid:issue_id>/",
        ZilScriptByIssueEndpoint.as_view(),
        name="zil-script-by-issue",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/",
        ZilScriptBatchScriptsEndpoint.as_view(),
        name="zil-script-batch-scripts",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/<uuid:script_id>/",
        ZilScriptDetailEndpoint.as_view(),
        name="zil-script-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/<uuid:script_id>/versions/",
        ZilScriptVersionsEndpoint.as_view(),
        name="zil-script-versions",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/<uuid:script_id>/comments/",
        ZilScriptCommentsEndpoint.as_view(),
        name="zil-script-comments",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/<uuid:script_id>/comments/<uuid:comment_id>/",
        ZilScriptCommentsEndpoint.as_view(),
        name="zil-script-comment",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/send/",
        ZilScriptBatchSendEndpoint.as_view(),
        name="zil-script-batch-send",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/review/",
        ZilScriptBatchReviewEndpoint.as_view(),
        name="zil-script-batch-review",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/scripts/<uuid:script_id>/review/",
        ZilScriptReviewEndpoint.as_view(),
        name="zil-script-review",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-scripts/<uuid:batch_id>/shoot/",
        ZilScriptBatchShootEndpoint.as_view(),
        name="zil-script-batch-shoot",
    ),
    # Zil brands: the person's brand projects ("Mis marcas") and a brand's live sheet ("Marca" tab)
    path("workspaces/<str:slug>/zil-brands/", ZilMyBrandsEndpoint.as_view(), name="zil-my-brands"),
    path("workspaces/<str:slug>/zil-brands/board/", ZilCmBoardEndpoint.as_view(), name="zil-cm-board"),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-metricool/",
        ZilProjectMetricoolEndpoint.as_view(),
        name="zil-project-metricool",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-publications/",
        ZilProjectPublicationsEndpoint.as_view(),
        name="zil-project-publications",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-publications/alerts/<uuid:alert_id>/",
        ZilPublicationAlertEndpoint.as_view(),
        name="zil-publication-alert",
    ),
    path(
        "workspaces/<str:slug>/zil-publications/pause/",
        ZilPublicationPauseAllEndpoint.as_view(),
        name="zil-publications-pause-all",
    ),
    *(
        path(
            f"workspaces/<str:slug>/projects/<uuid:project_id>/zil-publications/{route}/",
            view.as_view(),
            name=f"zil-publications-{name}",
        )
        for route, view, name in (
            ("plan", ZilPublicationPlanEndpoint, "plan"),
            ("send", ZilPublicationSendEndpoint, "send"),
            ("stories", ZilPublicationStoriesEndpoint, "stories"),
            ("states", ZilPublicationStatesEndpoint, "states"),
            ("move", ZilPublicationMoveEndpoint, "move"),
            ("link", ZilPublicationLinkEndpoint, "link"),
            ("settings", ZilPublicationSettingsEndpoint, "settings"),
            ("posts/<uuid:issue_id>", ZilPublicationSheetEndpoint, "sheet"),
            ("posts/<uuid:issue_id>/review", ZilPublicationReviewEndpoint, "review"),
            ("posts/<uuid:issue_id>/action", ZilPublicationActionEndpoint, "action"),
            ("posts/<uuid:issue_id>/media", ZilPublicationMediaEndpoint, "media"),
        )
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/",
        ZilProjectBrandEndpoint.as_view(),
        name="zil-project-brand",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/assets/",
        ZilProjectBrandAssetsEndpoint.as_view(),
        name="zil-project-brand-assets",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/assets/<str:asset_id>/",
        ZilProjectBrandAssetDetailEndpoint.as_view(),
        name="zil-project-brand-asset",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/knowledge/",
        ZilBrandKnowledgeEndpoint.as_view(),
        name="zil-brand-knowledge",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/knowledge/<uuid:pk>/",
        ZilBrandKnowledgeDetailEndpoint.as_view(),
        name="zil-brand-knowledge-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/knowledge/<uuid:pk>/replace/",
        ZilBrandKnowledgeReplaceEndpoint.as_view(),
        name="zil-brand-knowledge-replace",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/knowledge/<uuid:pk>/retire/",
        ZilBrandKnowledgeRetireEndpoint.as_view(),
        name="zil-brand-knowledge-retire",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-brand/knowledge/<uuid:pk>/restore/",
        ZilBrandKnowledgeRestoreEndpoint.as_view(),
        name="zil-brand-knowledge-restore",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/publish/",
        ZilProjectPublishEndpoint.as_view(),
        name="zil-project-portal-publish",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/posts/<uuid:issue_id>/share/",
        ZilProjectPostShareEndpoint.as_view(),
        name="zil-project-post-share",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/video-alerts/",
        ZilProjectVideoAlertsEndpoint.as_view(),
        name="zil-project-video-alerts",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/posts/<uuid:issue_id>/activity/",
        ZilProjectPostActivityEndpoint.as_view(),
        name="zil-project-post-activity",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/",
        ZilProjectPortalEndpoint.as_view(),
        name="zil-project-portal",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/client-access/",
        ZilProjectClientAccessEndpoint.as_view(),
        name="zil-project-client-access",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/client-access/<str:invite_id>/",
        ZilProjectClientAccessDetailEndpoint.as_view(),
        name="zil-project-client-access-detail",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/zil-portal/clients/<uuid:client_id>/invite/",
        ZilProjectPortalInviteEndpoint.as_view(),
        name="zil-project-portal-invite",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/zil-client-comments/",
        ZilPageClientCommentsEndpoint.as_view(),
        name="zil-page-client-comments",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/zil-client-comments/<uuid:pk>/",
        ZilPageClientCommentDetailEndpoint.as_view(),
        name="zil-page-client-comment",
    ),
    path(
        "workspaces/<str:slug>/projects/",
        ProjectViewSet.as_view({"get": "list", "post": "create"}),
        name="project",
    ),
    path(
        "workspaces/<str:slug>/projects/details/",
        ProjectViewSet.as_view({"get": "list_detail"}),
        name="project",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:pk>/",
        ProjectViewSet.as_view(
            {
                "get": "retrieve",
                "put": "update",
                "patch": "partial_update",
                "delete": "destroy",
            }
        ),
        name="project",
    ),
    path(
        "workspaces/<str:slug>/project-identifiers/",
        ProjectIdentifierEndpoint.as_view(),
        name="project-identifiers",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/invitations/",
        ProjectInvitationsViewset.as_view({"get": "list", "post": "create"}),
        name="project-member-invite",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/invitations/<uuid:pk>/",
        ProjectInvitationsViewset.as_view({"get": "retrieve", "delete": "destroy"}),
        name="project-member-invite",
    ),
    path(
        "users/me/workspaces/<str:slug>/projects/invitations/",
        UserProjectInvitationsViewset.as_view({"get": "list", "post": "create"}),
        name="user-project-invitations",
    ),
    path(
        "users/me/workspaces/<str:slug>/project-roles/",
        UserProjectRolesEndpoint.as_view(),
        name="user-project-roles",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/join/<uuid:pk>/",
        ProjectJoinEndpoint.as_view(),
        name="project-join",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/members/",
        ProjectMemberViewSet.as_view({"get": "list", "post": "create"}),
        name="project-member",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/members/<uuid:pk>/",
        ProjectMemberViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}),
        name="project-member",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/members/leave/",
        ProjectMemberViewSet.as_view({"post": "leave"}),
        name="project-member",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/project-views/",
        ProjectUserViewsEndpoint.as_view(),
        name="project-view",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/project-members/me/",
        ProjectMemberUserEndpoint.as_view(),
        name="project-member-view",
    ),
    path(
        "workspaces/<str:slug>/user-favorite-projects/",
        ProjectFavoritesViewSet.as_view({"get": "list", "post": "create"}),
        name="project-favorite",
    ),
    path(
        "workspaces/<str:slug>/user-favorite-projects/<uuid:project_id>/",
        ProjectFavoritesViewSet.as_view({"delete": "destroy"}),
        name="project-favorite",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/project-deploy-boards/",
        DeployBoardViewSet.as_view({"get": "list", "post": "create"}),
        name="project-deploy-board",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/project-deploy-boards/<uuid:pk>/",
        DeployBoardViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}),
        name="project-deploy-board",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/archive/",
        ProjectArchiveUnarchiveEndpoint.as_view(),
        name="project-archive-unarchive",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/preferences/member/<uuid:member_id>/",
        ProjectMemberPreferenceEndpoint.as_view(),
        name="project-member-preference",
    ),
]
