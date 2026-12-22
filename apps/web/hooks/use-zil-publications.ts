/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
// services
import { ZilPublicationsService } from "@/services/zil-publications.service";

const zilPublicationsService = new ZilPublicationsService();

/** Metricool is read every five minutes; the page keeps up with it on its own. */
const LIVE = { refreshInterval: 60_000, keepPreviousData: true, shouldRetryOnError: false };

/** A brand's posts of a month ("2026-12") and what needs attention. */
export function useZilPublications(workspaceSlug: string, projectId: string, month: string) {
  return useSWR(
    `ZIL_PUBLICATIONS_${projectId}_${month}`,
    () => zilPublicationsService.getPublications(workspaceSlug, projectId, month),
    LIVE
  );
}

/** The month of every brand the person works on in the workspace. */
export function useZilBoard(workspaceSlug: string, month: string) {
  return useSWR(
    `ZIL_BOARD_${workspaceSlug}_${month}`,
    () => zilPublicationsService.getBoard(workspaceSlug, month),
    LIVE
  );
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
