/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React, { useCallback, useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { observer } from "mobx-react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import useSWR from "swr";
import { EUserPermissionsLevel, EUserPermissions, PROJECT_VIEWS } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import {
  ChevronRightOutline,
  CyclesOutline,
  IntakeOutline,
  ModuleOutline,
  MoreHorizontalOutline,
  PagesOutline,
  ViewsOutline,
  WorkItemsOutline,
} from "@makeplane/propel/icons";
import type { EUserProjectRoles } from "@plane/types";
import { cn } from "@plane/utils";
import { CalendarCheck, CalendarDays, FileText, Store } from "lucide-react";
// plane ui
// components
import { ListItem, ListItemLabel } from "@makeplane/propel/components/list";
import { ListItemButton, ListItemLink } from "@makeplane/propel/elements/list";
// hooks
import { useAppTheme } from "@/hooks/store/use-app-theme";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProject } from "@/hooks/store/use-project";
import { useProjectView } from "@/hooks/store/use-project-view";
import { useUserPermissions } from "@/hooks/store/user";
import useLocalStorage from "@/hooks/use-local-storage";
import { useZilContentCalendar, useZilProjectBrandProject } from "@/hooks/use-zil-brands";

export type TNavigationItem = {
  name: string;
  href: string;
  icon: React.ElementType;
  access: EUserPermissions[] | EUserProjectRoles[];
  shouldRender: boolean;
  sortOrder: number;
  i18n_key: string;
  key: string;
};

// what a brand is worked from, in order; the rest of its menu is in "Más"
const BRAND_MENU = ["calendar", "scripts", "publications", "pages", "brand"];

type TProjectItemsProps = {
  workspaceSlug: string;
  projectId: string;
  additionalNavigationItems?: (workspaceSlug: string, projectId: string) => TNavigationItem[];
};

export const ProjectNavigation = observer(function ProjectNavigation(props: TProjectItemsProps) {
  const { workspaceSlug, projectId, additionalNavigationItems } = props;
  const { workItem: workItemIdentifierFromRoute } = useParams();
  // store hooks
  const { t } = useTranslation();
  const { isExtendedProjectSidebarOpened, toggleExtendedProjectSidebar, toggleSidebar } = useAppTheme();
  const { getPartialProjectById } = useProject();
  const isBrandProject = !!useZilProjectBrandProject(workspaceSlug, projectId);
  const { allowPermissions, getProjectRoleByWorkspaceSlugAndProjectId } = useUserPermissions();
  const { fetchViews } = useProjectView();
  const {
    canHaveOne: showsCalendar,
    viewId: calendarViewId,
    showsViews,
  } = useZilContentCalendar(workspaceSlug, projectId);
  const {
    issue: { getIssueIdByIdentifier, getIssueById },
  } = useIssueDetail();
  // pathname
  const pathname = usePathname();
  // derived values
  const workItemId = workItemIdentifierFromRoute
    ? getIssueIdByIdentifier(workItemIdentifierFromRoute?.toString())
    : undefined;
  const workItem = workItemId ? getIssueById(workItemId) : undefined;
  const project = getPartialProjectById(projectId);
  // the open project's views, asked for by its page, are the same request
  useSWR(
    showsCalendar
      ? PROJECT_VIEWS(projectId, getProjectRoleByWorkspaceSlugAndProjectId(workspaceSlug, projectId))
      : null,
    () => fetchViews(workspaceSlug, projectId),
    { revalidateIfStale: false, revalidateOnFocus: false }
  );
  // handlers
  const handleProjectClick = () => {
    if (window.innerWidth < 768) {
      toggleSidebar();
    }
    // close the extended sidebar if it is open
    if (isExtendedProjectSidebarOpened) {
      toggleExtendedProjectSidebar(false);
    }
  };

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
        shouldRender: project?.cycle_view ?? false,
        sortOrder: 2,
      },
      {
        i18n_key: "sidebar.modules",
        key: "modules",
        name: "Modules",
        href: `/${slug}/projects/${id}/modules`,
        icon: ModuleOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
        shouldRender: project?.module_view ?? false,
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
        shouldRender: project?.page_view ?? false,
        sortOrder: 5,
      },
      {
        i18n_key: "sidebar.intake",
        key: "intake",
        name: "Intake",
        href: `/${slug}/projects/${id}/intake`,
        icon: IntakeOutline,
        access: [EUserPermissions.ADMIN, EUserPermissions.MEMBER, EUserPermissions.GUEST],
        shouldRender: project?.inbox_view ?? false,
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

  // memoized navigation items and adding additional navigation items
  const navigationItemsMemo = useMemo(() => {
    const navigationItems = (slug: string, id: string): TNavigationItem[] => {
      const navItems = baseNavigation(slug, id);

      if (additionalNavigationItems) {
        navItems.push(...additionalNavigationItems(slug, id));
      }

      return navItems;
    };

    // sort navigation items by sortOrder
    // orderBy (not .sort/.toSorted) keeps oxlint + tsc lib happy
    const sortedNavigationItems = orderBy(navigationItems(workspaceSlug, projectId), (item) => item.sortOrder || 0);

    return sortedNavigationItems;
  }, [workspaceSlug, projectId, baseNavigation, additionalNavigationItems]);

  const isActive = useCallback(
    (item: TNavigationItem) => {
      // work item condition
      const workItemCondition = workItemId && workItem && !workItem?.is_epic && workItem?.project_id === projectId;
      // epic condition
      const epicCondition = workItemId && workItem && workItem?.is_epic && workItem?.project_id === projectId;
      // is active
      const isWorkItemActive = item.key === "work_items" && workItemCondition;
      const isEpicActive = item.key === "epics" && epicCondition;
      // pathname condition
      const isPathnameActive = pathname.includes(item.href);
      // the calendar is a view of its own: Views stays unlit while it is open
      const isCalendarOpen = !!calendarViewId && pathname.includes(`/views/${calendarViewId}`);
      if (item.key === "views" && isCalendarOpen) return false;
      // return
      return isWorkItemActive || isEpicActive || isPathnameActive;
    },
    [pathname, workItem, workItemId, projectId, calendarViewId]
  );

  // each person's choice, for every brand
  const { storedValue: keepsMoreOpen, setValue: setKeepsMoreOpen } = useLocalStorage<boolean>(
    "is_brand_menu_more_open",
    false
  );
  // the page of "Más" it was closed on: being on one of them opens it otherwise
  const [closedOn, setClosedOn] = useState<string | null>(null);

  if (!project) return null;

  const items = navigationItemsMemo.filter(
    (item) =>
      item.shouldRender && allowPermissions(item.access, EUserPermissionsLevel.PROJECT, workspaceSlug, project.id)
  );
  const mainItems = isBrandProject ? BRAND_MENU.flatMap((key) => items.filter((item) => item.key === key)) : items;
  const moreItems = isBrandProject ? items.filter((item) => !BRAND_MENU.includes(item.key)) : [];
  const activeInMore = moreItems.find((item) => isActive(item))?.key;
  const isMoreOpen = !!keepsMoreOpen || (!!activeInMore && closedOn !== activeInMore);

  const handleMoreToggle = () => {
    setKeepsMoreOpen(!isMoreOpen);
    setClosedOn(isMoreOpen ? (activeInMore ?? null) : null);
  };

  const renderItem = (item: TNavigationItem) => (
    <ListItem key={item.key} density="compact">
      <ListItemLink
        href={item.href}
        render={<Link href={item.href} />}
        onClick={handleProjectClick}
        aria-current={isActive(item) ? "page" : undefined}
      >
        <item.icon className={`size-4 flex-shrink-0 ${item.name === "Intake" ? "stroke-1" : "stroke-[1.5]"}`} />
        <ListItemLabel>{t(item.i18n_key)}</ListItemLabel>
      </ListItemLink>
    </ListItem>
  );

  return (
    <>
      {mainItems.map(renderItem)}
      {moreItems.length > 0 && (
        <>
          <ListItem density="compact">
            <ListItemButton type="button" onClick={handleMoreToggle} aria-expanded={isMoreOpen}>
              <MoreHorizontalOutline className="size-4 flex-shrink-0" />
              <ListItemLabel>{t("sidebar.more")}</ListItemLabel>
              <ChevronRightOutline
                className={cn("size-3.5 flex-shrink-0 text-placeholder transition-transform", {
                  "rotate-90": isMoreOpen,
                })}
              />
            </ListItemButton>
          </ListItem>
          {isMoreOpen && <div className="flex flex-col gap-px pl-4">{moreItems.map(renderItem)}</div>}
        </>
      )}
    </>
  );
});
