/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
// components
import { formatBrandDate, networkName } from "@/components/zil-publications/helpers";
import { PublicationDialog } from "@/components/zil-publications/publication-dialog";
import { TargetIcon } from "@/components/zil-publications/sheet-parts";
// hooks
import { useZilProjectBrandProject } from "@/hooks/use-zil-brands";
import { useZilPublicationMarks } from "@/hooks/use-zil-publications";
// services
import { ZilService } from "@/services/zil.service";

const zilService = new ZilService();

type Props = { workspaceSlug: string; projectId: string; issueId: string; disabled: boolean };

/**
 * Where a brand's post is in Metricool, on the post's own page, and the way to prepare it, schedule it
 * or change it there. Nothing for a shooting day or for a project that isn't a brand's.
 */
export function IssueZilPublication({ workspaceSlug, projectId, issueId, disabled }: Props) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const isBrand = !!useZilProjectBrandProject(workspaceSlug, projectId);
  const mark = useZilPublicationMarks(workspaceSlug, projectId)[issueId];
  // the same answer the item's shoot properties read
  const { data } = useSWR(
    isBrand ? `ZIL_ISSUE_SHOOT_${issueId}` : null,
    () => zilService.getIssueShoot(workspaceSlug, projectId, issueId),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  if (!data?.is_brand || data.shoot) return null;

  return (
    <section className="flex items-center gap-2 rounded-md border border-subtle p-3">
      {mark?.state && <TargetIcon state={mark.removed.length > 0 ? "failed" : mark.state} />}
      <span className="text-body-sm-semibold text-primary">{t("zil_brand.publish.title")}</span>
      <span className="min-w-0 flex-1 truncate text-caption-sm-regular text-tertiary">
        {mark?.state
          ? [
              ...(mark.removed.length > 0
                ? [t("zil_brand.publications.alert_removed", { network: mark.removed.map(networkName).join(", ") })]
                : [t(`zil_brand.publish.state_${mark.state}`), mark.networks.map(networkName).join(", ")]),
              formatBrandDate(mark.publish_at, "d MMM, HH:mm"),
            ].join(" · ")
          : t("zil_brand.publish.not_scheduled")}
      </span>
      {!disabled && (
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          label={t(mark?.state ? "zil_brand.publish.see_it" : "zil_brand.publish.prepare")}
          onClick={() => setOpen(true)}
        />
      )}
      {open && (
        <PublicationDialog
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          issueId={issueId}
          onClose={() => setOpen(false)}
        />
      )}
    </section>
  );
}
