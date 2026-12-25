/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useCallback } from "react";
import { orderBy } from "lodash-es";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import {
  CyclesOutline,
  IntakeOutline,
  ModuleOutline,
  PagesOutline,
  ViewsOutline,
  WorkItemsOutline,
} from "@makeplane/propel/icons";
import type { EUserProjectRoles, IPartialProject } from "@plane/types";
import { CalendarCheck, CalendarDays, FileText, Store } from "lucide-react";
import type { TNavigationItem } from "@/components/navigation/tab-navigation-root";
import { useZilContentCalendar, useZilProjectBrandProject } from "@/hooks/use-zil-brands";

type UseNavigationItemsProps = {
  workspaceSlug: string;
  projectId: string;
  project?: IPartialProject;
  allowPermissions: (
    access: EUserPermissions[] | EUserProjectRoles[],
    level: EUserPermissionsLevel,
    workspaceSlug: string,
    projectId: string
  ) => boolean;
};

export const useNavigationItems = ({
  workspaceSlug,
  projectId,
  project,
  allowPermissions,
}: UseNavigationItemsProps): TNavigationItem[] => {
  const isBrandProject = !!useZilProjectBrandProject(workspaceSlug, projectId);
  const { viewId: calendarViewId, showsViews } = useZilContentCalendar(workspaceSlug, projectId);
  // Base navigation items
  const baseNavigation = useCallback(
    (slug: string, id: string): TNavigationItem[] => [
      {
        i18n_key: "sidebar.work_items",
        key: "work_items",
        name: "Work items",
        href: `/${slug}/projects/${id}/issues`,
        icon: WorkItemsOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: true,
        sortOrder: 1,
      },
      {
        i18n_key: "sidebar.calendar",
        key: "calendar",
        name: "Calendar",
        href: `/${slug}/projects/${id}/views/${calendarViewId}`,
        icon: CalendarDays,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: !!calendarViewId,
        sortOrder: 1.5,
      },
      {
        i18n_key: "sidebar.cycles",
        key: "cycles",
        name: "Cycles",
        href: `/${slug}/projects/${id}/cycles`,
        icon: CyclesOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        shouldRender: !!project?.cycle_view,
        sortOrder: 2,
      },
      {
        i18n_key: "sidebar.modules",
        key: "modules",
        name: "Modules",
        href: `/${slug}/projects/${id}/modules`,
        icon: ModuleOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        shouldRender: !!project?.module_view,
        sortOrder: 3,
      },
      {
        i18n_key: "sidebar.views",
        key: "views",
        name: "Views",
        href: `/${slug}/projects/${id}/views`,
        icon: ViewsOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: showsViews,
        sortOrder: 4,
      },
      {
        i18n_key: "sidebar.pages",
        key: "pages",
        name: "Pages",
        href: `/${slug}/projects/${id}/pages`,
        icon: PagesOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: !!project?.page_view,
        sortOrder: 5,
      },
      {
        i18n_key: "sidebar.intake",
        key: "intake",
        name: "Intake",
        href: `/${slug}/projects/${id}/intake`,
        icon: IntakeOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: !!project?.inbox_view,
        sortOrder: 6,
      },
      {
        i18n_key: "sidebar.scripts",
        key: "scripts",
        name: "Scripts",
        href: `/${slug}/projects/${id}/scripts`,
        icon: FileText,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        // a Zil brand's scripts, reviewed by its clients in the portal
        shouldRender: isBrandProject,
        sortOrder: 7,
      },
      {
        i18n_key: "sidebar.publications",
        key: "publications",
        name: "Publications",
        href: `/${slug}/projects/${id}/publications`,
        icon: CalendarCheck,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        // what Metricool has scheduled for a Zil brand
        shouldRender: isBrandProject,
        sortOrder: 8,
      },
      {
        i18n_key: "sidebar.brand",
        key: "brand",
        name: "Brand",
        href: `/${slug}/projects/${id}/brand`,
        icon: Store,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        // only a Zil brand's project has a brand sheet
        shouldRender: isBrandProject,
        sortOrder: 9,
      },
    ],
    [project, isBrandProject, calendarViewId, showsViews]
  );

  // Combine, filter, and sort navigation items
  const navigationItems = useMemo(() => {
    const navItems = baseNavigation(workspaceSlug, projectId);

    // Filter by permissions and shouldRender
    const filteredItems = navItems.filter((item) => {
      if (!item.shouldRender) return false;
      const hasAccess = allowPermissions(item.access, EUserPermissionsLevel.PROJECT, workspaceSlug, project?.id ?? "");
      return hasAccess;
    });

    // Sort by sortOrder
    // orderBy (not .sort/.toSorted) keeps oxlint + tsc lib happy
    return orderBy(filteredItems, (item) => item.sortOrder || 0);
  }, [workspaceSlug, projectId, baseNavigation, allowPermissions, project?.id]);

  return navigationItems;
};
