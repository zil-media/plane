# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from plane.authentication.views.zil_brand_people import ZilBrandPeopleEndpoint
from plane.authentication.views.zil_brand_projects import ZilBrandProjectsSyncEndpoint
from plane.authentication.views.zil_client_folders import ZilClientFoldersSyncEndpoint
from plane.authentication.views.zil_metrics import ZilMetricsEndpoint, ZilPersonMetricsEndpoint
from plane.authentication.views.zil_version import ZilVersionEndpoint
from plane.authentication.views.zil_sync import (
    ZilWorkspaceSyncEndpoint,
    ZilUserSyncEndpoint,
    ZilAgentSyncEndpoint,
    ZilUserLogoutEndpoint,
    ZilReconcileEndpoint,
    ZilEntityLinkEndpoint,
    ZilAssetUrlEndpoint,
    ZilDocAttachEndpoint,
    ZilEntityCheckEndpoint,
    ZilErpAssetRedirectEndpoint,
    ZilErpLinksEndpoint,
    ZilErpOptionsEndpoint,
    ZilIssueErpRefsEndpoint,
    ZilIssueErpTargetsEndpoint,
    ZilIssueErpDocsEndpoint,
    ZilSearchEndpoint,
    ZilMembershipsEndpoint,
    ZilProjectMembersEndpoint,
)

urlpatterns = [
    path("sync/workspace/", ZilWorkspaceSyncEndpoint.as_view(), name="zil-sync-workspace"),
    path("sync/user/", ZilUserSyncEndpoint.as_view(), name="zil-sync-user"),
    path("sync/agent/", ZilAgentSyncEndpoint.as_view(), name="zil-sync-agent"),
    path("sync/logout/", ZilUserLogoutEndpoint.as_view(), name="zil-sync-logout"),
    path("sync/reconcile/", ZilReconcileEndpoint.as_view(), name="zil-sync-reconcile"),
    path("sync/entity-link/", ZilEntityLinkEndpoint.as_view(), name="zil-sync-entity-link"),
    # service-key (Zil server → Plane): a workspace's client roster → one folder per client
    path("sync/client-folders/", ZilClientFoldersSyncEndpoint.as_view(), name="zil-sync-client-folders"),
    # service-key (Zil server → Plane): a workspace's brand roster → one private project per brand
    path("sync/brand-projects/", ZilBrandProjectsSyncEndpoint.as_view(), name="zil-sync-brand-projects"),
    # service-key (Zil server → Plane): presigned-URL resolver + doc-attach chip
    path("sync/asset-url/", ZilAssetUrlEndpoint.as_view(), name="zil-sync-asset-url"),
    path("sync/doc-attach/", ZilDocAttachEndpoint.as_view(), name="zil-sync-doc-attach"),
    path("sync/entity-check/", ZilEntityCheckEndpoint.as_view(), name="zil-sync-entity-check"),
    # service-key (ERP pickers / drift monitor): read-only
    path("sync/search/", ZilSearchEndpoint.as_view(), name="zil-sync-search"),
    path("sync/memberships/", ZilMembershipsEndpoint.as_view(), name="zil-sync-memberships"),
    # service-key (Gestión Ops metrics): usage, interactions and timing of a workspace
    path("sync/metrics/", ZilMetricsEndpoint.as_view(), name="zil-sync-metrics"),
    path("sync/metrics/person/", ZilPersonMetricsEndpoint.as_view(), name="zil-sync-metrics-person"),
    # service-key: the commit this Ops build runs (Zil checks the NAS is not behind preview)
    path("sync/version/", ZilVersionEndpoint.as_view(), name="zil-sync-version"),
    # service-key (Relaciones in Zil): each brand's Responsable per unit and CMs, read-only
    path("sync/brand-people/", ZilBrandPeopleEndpoint.as_view(), name="zil-sync-brand-people"),
    # service-key (Gestión Ops): project-level roles, read + change
    path("sync/project-members/", ZilProjectMembersEndpoint.as_view(), name="zil-sync-project-members"),
    # per-user session (Plane member → Zil doc): membership-gated 302
    path("erp-asset/", ZilErpAssetRedirectEndpoint.as_view(), name="zil-erp-asset"),
    # per-user session (web chip): ERP entities linked to a project/page
    path("erp-links/", ZilErpLinksEndpoint.as_view(), name="zil-erp-links"),
    # per-user session (work item "Cliente"/"Proyecto" properties): ERP-owned link, relayed
    path("erp-options/", ZilErpOptionsEndpoint.as_view(), name="zil-erp-options"),
    path("issue-erp-refs/", ZilIssueErpRefsEndpoint.as_view(), name="zil-issue-erp-refs"),
    # per-user session ("Guardar en Zil" on work item attachments): relayed to the ERP
    path("issue-erp-targets/", ZilIssueErpTargetsEndpoint.as_view(), name="zil-issue-erp-targets"),
    path("issue-erp-docs/", ZilIssueErpDocsEndpoint.as_view(), name="zil-issue-erp-docs"),
]
