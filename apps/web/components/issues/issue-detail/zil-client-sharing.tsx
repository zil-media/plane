/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useUserPermissions } from "@/hooks/store/user";
import { useZilClientSharing } from "@/hooks/use-zil-client-sharing";

type Props = { workspaceSlug: string; projectId: string; issueId: string };

/** The post's button to share it with the client, or to stop. Nothing outside a brand project. */
export const IssueZilClientSharing = observer(function IssueZilClientSharing(props: Props) {
  const { workspaceSlug, projectId, issueId } = props;
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const { allowPermissions } = useUserPermissions();
  const { available, shared, toggle } = useZilClientSharing(getIssueById(issueId), workspaceSlug);
  const isEditable = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );
  if (!available || !isEditable) return null;

  const handleClick = async () => {
    setLoading(true);
    await toggle();
    setLoading(false);
  };

  return (
    // on a phone the header has no room for it: the post's menu has the same action
    <div className="hidden sm:block">
      <Button
        type="button"
        variant="secondary"
        size="md"
        stretch="auto"
        label={shared ? t("zil_brand.hide_from_client") : t("zil_brand.show_to_client")}
        onClick={() => void handleClick()}
        disabled={loading}
      />
    </div>
  );
});
