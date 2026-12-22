/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
// helpers
import type { TZilScheduledAsk } from "@/helpers/zil-scheduled-change";
import { registerZilScheduledConfirm } from "@/helpers/zil-scheduled-change";
// hooks
import { refreshZilPublications } from "@/hooks/use-zil-publications";
import type { TZilActionResult, TZilPublicationMarks } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { errorCode, failuresText, formatBrandDate, networkName, whyText } from "./helpers";

const zilPublicationsService = new ZilPublicationsService();

type Pending = { ask: TZilScheduledAsk; marks: TZilPublicationMarks; resolve: (done: boolean) => void };

/**
 * "Está programada en Metricool": asked when something scheduled is deleted, archived, moved or changed
 * of state anywhere in Ops (see helpers/zil-scheduled-change.ts). On yes it is cancelled or moved in
 * Metricool first; if Metricool doesn't take it, nothing changes in Ops. Mounted once, in the layout.
 */
export function ZilScheduledChangeDialog() {
  const { t } = useTranslation();
  const [pending, setPending] = useState<Pending | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const pendingRef = useRef<Pending | null>(null);
  pendingRef.current = pending;
  const translate = useRef(t);
  translate.current = t;

  useEffect(() => {
    const unregister = registerZilScheduledConfirm(async (ask) => {
      if (pendingRef.current) return false;
      const marks = await zilPublicationsService.getMarks(ask.workspaceSlug, ask.projectId);
      const out = ask.issueIds.filter((id) => !marks[id]?.live);
      if (out.length > 0) {
        // what already went out can't be cancelled: deleting it would lose its trace
        setToast({
          type: "error",
          title: translate.current("toast.error"),
          message: translate.current("zil_brand.publish.why_already_out"),
        });
        return false;
      }
      return new Promise<boolean>((resolve) => setPending({ ask, marks, resolve }));
    });
    return () => {
      unregister();
      pendingRef.current?.resolve(false);
    };
  }, []);

  const finish = (done: boolean) => {
    pending?.resolve(done);
    setPending(null);
  };

  const confirm = async () => {
    if (!pending) return;
    const { workspaceSlug, projectId, issueIds, change } = pending.ask;
    setSubmitting(true);
    let failed = "";
    // it takes a while: Ops follows by itself once Metricool has it
    let later = false;
    try {
      for (const issueId of issueIds) {
        let results: Record<string, TZilActionResult>;
        if (change.kind === "move") {
          // oxlint-disable-next-line no-await-in-loop
          const sheet = await zilPublicationsService.saveSheet(
            workspaceSlug,
            projectId,
            issueId,
            "dates" in change ? { date: change.dates[issueId] } : { date: change.date, time: change.time }
          );
          results = sheet.result?.results ?? {};
          later = later || !!sheet.result?.pending;
        } else {
          // oxlint-disable-next-line no-await-in-loop
          results = await zilPublicationsService.act(workspaceSlug, projectId, issueId, "cancel");
        }
        failed = failuresText(t, results);
        if (failed) break;
      }
    } catch (failure) {
      failed = whyText(t, errorCode(failure));
    }
    if (failed) setToast({ type: "error", title: t("toast.error"), message: failed });
    else
      setToast({
        type: "success",
        title: t(
          later
            ? "zil_brand.publish.changing"
            : change.kind === "move"
              ? "zil_brand.publish.changed"
              : "zil_brand.publish.cancelled"
        ),
      });
    void refreshZilPublications(projectId);
    setSubmitting(false);
    finish(!failed && !later);
  };

  const change = pending?.ask.change;
  const [first] = pending?.ask.issueIds ?? [];
  const mark = first ? pending?.marks[first] : undefined;
  const count = pending?.ask.issueIds.length ?? 0;
  return (
    <ConfirmDialog
      isOpen={pending !== null}
      variant={change?.kind === "move" ? "primary" : undefined}
      isSubmitting={submitting}
      handleClose={() => !submitting && finish(false)}
      handleSubmit={() => void confirm()}
      title={t("zil_brand.publish.held_title", { count })}
      content={
        mark && (
          <>
            {count === 1 && (
              <span className="block">
                {mark.networks.map(networkName).join(", ")} · {formatBrandDate(mark.publish_at, "EEEE d MMM, HH:mm")}
              </span>
            )}
            <span className="mt-2 block">{change && t(`zil_brand.publish.held_${change.kind}`, { count })}</span>
          </>
        )
      }
      primaryButtonText={{
        default: t(change?.kind === "move" ? "zil_brand.publish.held_move_yes" : "zil_brand.publish.held_cancel_yes"),
        loading: t("zil_brand.publish.working"),
      }}
      secondaryButtonText={t("zil_brand.publish.back")}
    />
  );
}
