/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useSWRConfig } from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import { EIssuesStoreType } from "@plane/types";
import type { TIssue, TZilShareResult } from "@plane/types";
// helpers
import { confirmShareWithClient } from "@/helpers/zil-share-with-client";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useIssues } from "@/hooks/store/use-issues";
import { useLabel } from "@/hooks/store/use-label";
// services
import { ZilBrandService } from "@/services/zil-brand.service";

const zilBrandService = new ZilBrandService();

// the label that shares a post with the brand's clients (seeded by Ops, see plane.utils.zil_client_portal)
const VISIBLE_LABEL = "visible al cliente";

/**
 * Sharing a brand's post with its clients, and stopping, whatever its state. `available` only where the
 * label exists (a brand project).
 */
export const useZilClientSharing = (issue: TIssue | undefined, workspaceSlug: string | undefined) => {
  const { t } = useTranslation();
  const { mutate } = useSWRConfig();
  const { getProjectLabels } = useLabel();
  const {
    activity: { fetchActivities },
  } = useIssueDetail();
  const {
    issues: { updateIssue },
  } = useIssues(EIssuesStoreType.PROJECT);
  const label = getProjectLabels(issue?.project_id)?.find((item) => item.name.trim().toLowerCase() === VISIBLE_LABEL);
  const shared = !!label && (issue?.label_ids ?? []).includes(label.id);

  /** Shares it (asking first) or stops sharing it. */
  const toggle = async () => {
    if (!workspaceSlug || !issue?.project_id) return;
    const { id, project_id: projectId } = issue;
    // the server already changed it: show it, without sending it again
    const show = async ({ label_ids, assignee_ids }: TZilShareResult) => {
      await updateIssue(workspaceSlug, projectId, id, { label_ids, assignee_ids }, false);
      void fetchActivities(workspaceSlug, projectId, id);
      void mutate(`ZIL_POST_CLIENT_ACTIVITY_${projectId}_${id}`);
    };
    try {
      if (shared) {
        await show(await zilBrandService.stopSharingWithClient(workspaceSlug, projectId, id));
        setToast({ type: "success", title: t("zil_brand.share_stopped") });
        return;
      }
      const preview = await zilBrandService.getSharePreview(workspaceSlug, projectId, id);
      if (!preview.portal_enabled) {
        setToast({ type: "error", title: t("zil_brand.portal_disabled"), message: t("zil_brand.share_portal_off") });
        return;
      }
      const result = await confirmShareWithClient(preview, () =>
        zilBrandService.shareWithClient(workspaceSlug, projectId, id)
      );
      if (result) await show(result);
    } catch {
      setToast({ type: "error", title: t("zil_brand.share_failed") });
    }
  };

  return { available: !!label, shared, toggle };
};
