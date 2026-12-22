/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { sortBy } from "lodash-es";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications } from "@/hooks/use-zil-publications";
import type { TZilPublication, TZilSheet } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { errorCode, firstLine, formatBrandDate, networkName, whyText } from "./helpers";
import { PostLine } from "./schedule-modal";

const zilPublicationsService = new ZilPublicationsService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  /** what was loaded straight in Metricool */
  post: TZilPublication;
  /** the month's items */
  items: TZilSheet[];
  onClose: () => void;
};

/** Which item of the calendar a post loaded straight in Metricool is: from then on Ops looks after it. */
export function LinkModal({ workspaceSlug, projectId, post, items, onClose }: Props) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const network = post.networks[0]?.network ?? "";
  // the closest in time first: it is usually the one
  const candidates = sortBy(
    items.filter((item) => item.state !== "published" && !item.targets.some((target) => target.network === network)),
    (item) =>
      item.issue.date
        ? Math.abs(
            Date.parse(`${item.issue.date}T${item.issue.time ?? "12:00"}:00-03:00`) - Date.parse(post.publish_at)
          )
        : Infinity
  );

  const link = async (issueId: string) => {
    setBusy(true);
    try {
      await zilPublicationsService.linkPost(workspaceSlug, projectId, post.id, issueId);
      await refreshZilPublications(projectId, issueId);
      setToast({ type: "success", title: t("zil_brand.publish.linked") });
      onClose();
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="lg">
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-4 p-5 pb-4">
            <div className="flex min-w-0 flex-col gap-1">
              <h3 className="text-16 font-medium text-primary">{t("zil_brand.publish.link_title")}</h3>
              <p className="truncate text-12 text-tertiary">
                {[formatBrandDate(post.publish_at, "EEE d MMM, HH:mm"), networkName(network), firstLine(post)]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
            <button type="button" onClick={onClose} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5">
            {candidates.length === 0 ? (
              <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">
                {t("zil_brand.board.no_posts")}
              </p>
            ) : (
              <ul className="rounded-md border border-subtle">
                {candidates.map((item) => (
                  <PostLine key={item.issue.id} post={{ ...item, problems: [] }}>
                    <Button
                      variant="secondary"
                      size="sm"
                      stretch="auto"
                      disabled={busy}
                      label={t("zil_brand.publish.link")}
                      onClick={() => void link(item.issue.id)}
                    />
                  </PostLine>
                ))}
              </ul>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
