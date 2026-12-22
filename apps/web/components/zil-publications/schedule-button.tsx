/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useParams } from "next/navigation";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
import { useZilProjectBrandProject } from "@/hooks/use-zil-brands";
// local imports
import { ScheduleModal } from "./schedule-modal";

/** "Programar" on a brand's calendar, for the month it shows. Nothing on any other project's. */
export function ScheduleButton({ month }: { month: number }) {
  const { t } = useTranslation();
  const { workspaceSlug, projectId } = useParams();
  const [open, setOpen] = useState(false);
  const slug = workspaceSlug?.toString();
  const project = projectId?.toString();
  const brand = useZilProjectBrandProject(slug, project);
  const { allowPermissions } = useUserPermissions();
  const can = (...roles: EUserPermissions[]) => allowPermissions(roles, EUserPermissionsLevel.PROJECT, slug, project);
  const isTeam = can(EUserPermissions.ADMIN, EUserPermissions.MEMBER);
  if (!slug || !project || !brand || !isTeam) return null;
  return (
    <>
      <Button
        variant="primary"
        size="md"
        stretch="auto"
        label={t("zil_brand.publish.schedule")}
        onClick={() => setOpen(true)}
      />
      {open && (
        <ScheduleModal
          workspaceSlug={slug}
          projectId={project}
          brandName={brand.name}
          month={month}
          isAdmin={can(EUserPermissions.ADMIN)}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
