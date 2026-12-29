/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Eye, EyeOff } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TIssue } from "@plane/types";
import type { TContextMenuItem } from "@plane/blocks/context-menu";
// hooks
import { useZilClientSharing } from "@/hooks/use-zil-client-sharing";

/** "Compartir con el cliente" / "Dejar de compartir" in a work item's menu. Only in a brand project. */
export const useZilClientVisibilityMenuItem = (
  issue: TIssue,
  workspaceSlug: string | undefined,
  isEditingAllowed: boolean
): TContextMenuItem => {
  const { t } = useTranslation();
  const { available, shared, toggle } = useZilClientSharing(issue, workspaceSlug);

  return {
    key: "zil-client-visibility",
    title: shared ? t("zil_brand.hide_from_client") : t("zil_brand.show_to_client"),
    icon: shared ? EyeOff : Eye,
    action: () => void toggle(),
    shouldRender: available && isEditingAllowed,
  };
};
