/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
import { useZilProjectBrand } from "@/hooks/use-zil-brands";
import type { TZilBrandOpsChanges } from "@/services/zil-brand.service";

/** Whether the person is on the brand's team (its guests read some of the sheet, and change nothing). */
export function useIsBrandTeam(workspaceSlug: string, projectId: string) {
  const { allowPermissions } = useUserPermissions();
  return allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );
}

/** What the brand's sub-pages share: one request for all of them, who may edit, and saving what Ops keeps. */
export function useBrandPage(workspaceSlug: string, projectId: string) {
  const { t } = useTranslation();
  const { updateOps, ...brand } = useZilProjectBrand(workspaceSlug, projectId);
  const isEditable = useIsBrandTeam(workspaceSlug, projectId);
  const saveOps = async (changes: TZilBrandOpsChanges) => {
    try {
      await updateOps(changes);
      return true;
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.ops_save_error") });
      return false;
    }
  };

  return { ...brand, isEditable, saveOps };
}
