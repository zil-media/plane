/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR, { mutate } from "swr";
// plane imports
import { EIssuesStoreType } from "@plane/types";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useIssues } from "@/hooks/store/use-issues";
import { useZilProjectBrandProject } from "@/hooks/use-zil-brands";
// services
import type { TZilPublicationAlert, TZilPublicationMarks } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";

const zilPublicationsService = new ZilPublicationsService();

const zilSheetKey = (issueId: string) => `ZIL_SHEET_${issueId}`;
const zilMarksKey = (projectId: string) => `ZIL_PUBLICATION_MARKS_${projectId}`;
const NO_MARKS: TZilPublicationMarks = {};

/** Metricool is read every five minutes; the page keeps up with it on its own. While another month loads,
 * the one before isn't shown under its name. */
const LIVE = { refreshInterval: 60_000, shouldRetryOnError: false };

/** Pausing or resuming a brand goes on in Metricool after the answer, and ends by opening or closing the
 * brand's alert: until the two agree it is still under way, and the page looks again sooner. */
const pace = (settled: boolean) => (settled ? LIVE.refreshInterval : 3_000);
const pausedAlerts = (alerts: TZilPublicationAlert[]) =>
  alerts.filter((alert) => alert.kind === "brand_stopped").length;

/** A brand's posts of a month ("2026-12") and what needs attention. */
export function useZilPublications(workspaceSlug: string, projectId: string, month: string) {
  return useSWR(
    `ZIL_PUBLICATIONS_${projectId}_${month}`,
    () => zilPublicationsService.getPublications(workspaceSlug, projectId, month),
    {
      ...LIVE,
      refreshInterval: (latest) => pace(!latest || pausedAlerts(latest.alerts) === (latest.account?.paused_at ? 1 : 0)),
    }
  );
}

/** The month's posts as they would go out, with what stops each one. `fast` while some are on their way. */
export function useZilPlan(workspaceSlug: string, projectId: string, month: string, enabled = true, fast = false) {
  return useSWR(
    enabled ? `ZIL_PLAN_${projectId}_${month}` : null,
    () => zilPublicationsService.getPlan(workspaceSlug, projectId, month),
    { ...LIVE, refreshInterval: fast ? 3_000 : 60_000 }
  );
}

/** One post as it goes out. It is read again on its own only while something of it is on its way. */
export function useZilSheet(workspaceSlug: string, projectId: string, issueId: string | null) {
  return useSWR(
    issueId ? zilSheetKey(issueId) : null,
    issueId ? () => zilPublicationsService.getSheet(workspaceSlug, projectId, issueId) : null,
    {
      revalidateOnFocus: false,
      shouldRetryOnError: false,
      refreshInterval: (latest) => (latest?.pending || latest?.state === "sending" ? 4_000 : 0),
    }
  );
}

/** What each work item of a brand's project has in Metricool; empty for any other project. */
export function useZilPublicationMarks(workspaceSlug: string | undefined, projectId: string | undefined) {
  const brand = useZilProjectBrandProject(workspaceSlug, projectId);
  const { data } = useSWR(
    workspaceSlug && projectId && brand ? zilMarksKey(projectId) : null,
    workspaceSlug && projectId ? () => zilPublicationsService.getMarks(workspaceSlug, projectId) : null,
    { refreshInterval: 60_000, shouldRetryOnError: false }
  );
  return data ?? NO_MARKS;
}

/** Everything on screen about the brand's posts is read again, after one of them changed. */
export const refreshZilPublications = (projectId: string, issueId?: string) =>
  mutate(
    (key) =>
      typeof key === "string" &&
      (key.startsWith(`ZIL_PLAN_${projectId}`) ||
        key.startsWith(`ZIL_PUBLICATIONS_${projectId}`) ||
        key.startsWith("ZIL_BOARD_") ||
        key === zilMarksKey(projectId) ||
        (!!issueId && key === zilSheetKey(issueId)))
  );

/**
 * What is done with a post can change its item (its day, its state): this reads the items again, the
 * calendar's and the one that is open, and the brand's posts, when a dialog that may have changed them closes.
 */
export function useZilItemsRefresh(workspaceSlug: string, projectId: string) {
  const { issues } = useIssues(EIssuesStoreType.PROJECT);
  const { fetchIssue } = useIssueDetail();
  return (issueId?: string) => {
    void issues.fetchIssuesWithExistingPagination(workspaceSlug, projectId, "mutation");
    if (issueId) void fetchIssue(workspaceSlug, projectId, issueId);
    void refreshZilPublications(projectId, issueId);
  };
}

/** The month of every brand the person works on in the workspace. */
export function useZilBoard(workspaceSlug: string, month: string) {
  return useSWR(`ZIL_BOARD_${workspaceSlug}_${month}`, () => zilPublicationsService.getBoard(workspaceSlug, month), {
    ...LIVE,
    refreshInterval: (latest) =>
      pace(!latest || pausedAlerts(latest.alerts) === latest.brands.filter((brand) => brand.paused).length),
  });
}

/** The brand's Metricool account; the accounts to choose from are asked only while `choosing`. */
export function useZilMetricool(workspaceSlug: string, projectId: string, choosing: boolean) {
  const link = useSWR(
    `ZIL_METRICOOL_${projectId}`,
    () => zilPublicationsService.getMetricool(workspaceSlug, projectId, false),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  const options = useSWR(
    choosing ? `ZIL_METRICOOL_OPTIONS_${projectId}` : null,
    () => zilPublicationsService.getMetricool(workspaceSlug, projectId, true),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  return {
    link: link.data,
    options: options.data?.options,
    optionsFailed: !!options.error,
    choose: async (blogId: string) => {
      await link.mutate(await zilPublicationsService.linkMetricool(workspaceSlug, projectId, blogId), {
        revalidate: false,
      });
    },
    unlink: async () => {
      await zilPublicationsService.unlinkMetricool(workspaceSlug, projectId);
      await link.mutate();
    },
  };
}
