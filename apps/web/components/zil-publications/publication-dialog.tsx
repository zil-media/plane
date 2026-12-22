/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import Link from "next/link";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { CloseOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications, useZilItemsRefresh } from "@/hooks/use-zil-publications";
import { useZilSheetDraft } from "@/hooks/use-zil-sheet-draft";
import type { TZilPublicationEvent } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { blocks, errorCode, formatBrandDate, isDoubtful, networkName, problemText, whyText } from "./helpers";
import { PublicationTargets } from "./publication-targets";
import { SheetEditor } from "./sheet-editor";
import { LookedCheck } from "./sheet-parts";

const zilPublicationsService = new ZilPublicationsService();

function History({ events }: { events: TZilPublicationEvent[] }) {
  const { t } = useTranslation();
  if (events.length === 0) return null;
  return (
    <details>
      <summary className="cursor-pointer text-13 text-tertiary">{t("zil_brand.publish.history")}</summary>
      <ul className="mt-2 flex flex-col gap-1.5">
        {events.map((event) => (
          <li key={event.id} className="flex gap-3 text-12">
            <span className="w-24 flex-shrink-0 text-tertiary tabular-nums">
              {formatBrandDate(event.at, "d MMM, HH:mm")}
            </span>
            <span className="min-w-0 text-secondary">
              {[
                event.actor?.name ?? "Ops",
                t(`zil_brand.publish.event_${event.kind}`),
                event.network && networkName(event.network),
                typeof event.data.cause === "string" && event.data.cause && whyText(t, event.data.cause),
                typeof event.data.reason === "string" && event.data.reason,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

type Props = { workspaceSlug: string; projectId: string; issueId: string; itemUrl?: string; onClose: () => void };

/**
 * One post, whole: where it is on each network, what it says and shows, what stops it and what was done
 * with it. What isn't scheduled is reviewed and scheduled from here; what is, changes in Metricool.
 */
export function PublicationDialog({ workspaceSlug, projectId, issueId, itemUrl, onClose: onClosed }: Props) {
  const { t } = useTranslation();
  const refreshItems = useZilItemsRefresh(workspaceSlug, projectId);
  const draft = useZilSheetDraft(workspaceSlug, projectId, issueId);
  const [leaving, setLeaving] = useState(false);
  const leave = () => {
    refreshItems(issueId);
    onClosed();
  };
  // what isn't scheduled saves by itself; what is would be lost without a word
  const onClose = () => (draft.live && draft.dirty ? setLeaving(true) : leave());
  const [looked, setLooked] = useState(false);
  const [sending, setSending] = useState(false);
  const { sheet, view, live, dirty } = draft;

  const stopped = !!view && blocks(view.problems).length > 0;
  const doubtful = !!sheet && isDoubtful(sheet);
  // something of it is still to be scheduled
  const pending = !!sheet && sheet.group !== "done";
  const canSend = !!sheet && (sheet.sending || sheet.by_hand);

  const schedule = async () => {
    setSending(true);
    try {
      const saved = await draft.save();
      if (blocks(saved.problems).length > 0) return;
      await zilPublicationsService.review(workspaceSlug, projectId, issueId, saved.print);
      const answers = await zilPublicationsService.schedule(
        workspaceSlug,
        projectId,
        [issueId],
        looked ? [issueId] : []
      );
      const { error, problems } = answers[issueId] ?? {};
      if (error)
        setToast({
          type: "error",
          title: t("toast.error"),
          message: problems?.length ? problems.map((row) => problemText(t, row)).join(" ") : whyText(t, error),
        });
      setLooked(false);
    } catch (failure) {
      // what a save refused is already on screen
      if (errorCode(failure) !== "blocked")
        setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      await draft.reload();
      void refreshZilPublications(projectId);
      setSending(false);
    }
  };

  const busy = draft.saving || draft.uploading || sending;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="xl">
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-4 p-5 pb-4">
            <div className="flex min-w-0 flex-col gap-1">
              <h3 className="truncate text-16 font-medium text-primary">
                {view?.issue.name ?? t("zil_brand.publish.title")}
              </h3>
              {itemUrl && (
                <Link href={itemUrl} className="w-fit text-12 text-accent-primary hover:underline">
                  {t("zil_brand.publish.open_item")}
                </Link>
              )}
            </div>
            <button type="button" onClick={onClose} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 pb-5">
            {draft.failed && (
              <p className="text-13 text-danger-primary" role="alert">
                {t("zil_brand.publications.load_error")}
              </p>
            )}
            {!view && !draft.failed && (
              <Loader className="flex flex-col gap-3">
                <Loader.Item height="40px" />
                <Loader.Item height="240px" />
              </Loader>
            )}
            {view && (
              <>
                {view.pending && <p className="text-13 text-tertiary">{t("zil_brand.publish.changing")}</p>}
                <PublicationTargets draft={draft} view={view} />
                {(live || pending) && <SheetEditor draft={draft} view={view} />}
                {pending && doubtful && <LookedCheck sheet={view} checked={looked} onChange={setLooked} />}
                <History events={view.events} />
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-subtle p-4">
            {view && !canSend && pending && (
              <span className="mr-auto text-12 text-tertiary">{t("zil_brand.publish.why_off")}</span>
            )}
            {!live && pending && (
              <span className="mr-auto text-12 text-tertiary">{draft.saving ? t("saving") : ""}</span>
            )}
            {live && dirty && (
              <Button
                variant="secondary"
                size="lg"
                stretch="auto"
                disabled={busy}
                label={t("zil_brand.publish.discard")}
                onClick={draft.discard}
              />
            )}
            <Button variant="secondary" size="lg" stretch="auto" label={t("close")} onClick={onClose} />
            {live && dirty && (
              <Button
                variant="primary"
                size="lg"
                stretch="auto"
                disabled={busy}
                label={t(draft.editedThere ? "zil_brand.publish.save_over" : "zil_brand.publish.save_there")}
                onClick={() => void draft.save(draft.editedThere ? { over: true } : {}).catch(() => undefined)}
              />
            )}
            {pending && !(live && dirty) && (
              <Button
                variant="primary"
                size="lg"
                stretch="auto"
                disabled={busy || stopped || !canSend || (doubtful && !looked)}
                label={t("zil_brand.publish.schedule")}
                onClick={() => void schedule()}
              />
            )}
          </div>
        </div>
        <ConfirmDialog
          isOpen={leaving}
          isSubmitting={false}
          handleClose={() => setLeaving(false)}
          handleSubmit={leave}
          title={t("zil_brand.publish.leave_title")}
          content={t("zil_brand.publish.leave_content")}
          primaryButtonText={{ default: t("zil_brand.publish.discard"), loading: t("zil_brand.publish.discard") }}
          secondaryButtonText={t("zil_brand.publish.back")}
        />
      </DialogContent>
    </Dialog>
  );
}
