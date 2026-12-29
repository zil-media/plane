/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { EIssuesStoreType } from "@plane/types";
import type { TZilPublishResult } from "@plane/types";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useIssues } from "@/hooks/store/use-issues";
import { useUserPermissions } from "@/hooks/store/user";
import { useZilProjectBrandProject, useZilProjectPortal } from "@/hooks/use-zil-brands";
// local imports
import { ZilPublishModal } from "./publish-modal";

/** "Compartir con el cliente" on a brand's calendar: the posts of the month it shows, to pick many at
 * once. Always there, whatever the posts' states; nothing on any other project's calendar. */
export const ZilShareMonthButton = observer(function ZilShareMonthButton({ month }: { month: number }) {
  const { t } = useTranslation();
  const { workspaceSlug, projectId } = useParams();
  const [open, setOpen] = useState(false);
  const slug = workspaceSlug?.toString();
  const project = projectId?.toString();
  const brand = useZilProjectBrandProject(slug, project);
  const { allowPermissions } = useUserPermissions();
  const { issues } = useIssues(EIssuesStoreType.PROJECT);
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const isTeam = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    slug,
    project
  );
  const available = !!slug && !!project && !!brand && isTeam;
  const { portal } = useZilProjectPortal(available ? slug : undefined, project);
  if (!available) return null;

  const handleOpen = () => {
    if (!portal) return;
    if (portal.enabled && !portal.paused) setOpen(true);
    else
      setToast({
        type: "error",
        title: t("zil_brand.portal_disabled"),
        message: portal.paused ? t("zil_brand.portal_paused") : t("zil_brand.share_portal_off"),
      });
  };

  // the server already changed them: show it on the calendar, without sending it again
  const show = (posts: TZilPublishResult["posts"]) => {
    for (const [id, changed] of Object.entries(posts))
      if (getIssueById(id)) void issues.updateIssue(slug, project, id, changed, false);
  };

  return (
    <>
      <Button
        variant="secondary"
        size="md"
        stretch="auto"
        label={t("zil_brand.publish_open")}
        onClick={handleOpen}
        disabled={!portal}
      />
      {portal && (
        <ZilPublishModal
          workspaceSlug={slug}
          projectId={project}
          isOpen={open}
          month={month}
          changeRounds={portal.change_rounds}
          changeDays={portal.change_days}
          onPublished={show}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
});
