/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { TextArea } from "@makeplane/propel/components/text-area";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications } from "@/hooks/use-zil-publications";
import type { TZilMetricoolAccount } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { errorCode, formatBrandDate, handlesText, whyText } from "./helpers";

const zilPublicationsService = new ZilPublicationsService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  account: TZilMetricoolAccount;
  note: string;
  isAdmin: boolean;
};

/** How the brand is published: from Ops or straight in Metricool, all of it stopped, and what to keep in
 * mind when scheduling it. */
export function BrandControls({ workspaceSlug, projectId, account, note, isAdmin }: Props) {
  const { t } = useTranslation();
  const [written, setWritten] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const paused = account.paused_at !== null;

  const save = async (data: { note?: string; paused?: boolean; from_ops?: boolean }) => {
    setBusy(true);
    try {
      await zilPublicationsService.saveSettings(workspaceSlug, projectId, data);
      await refreshZilPublications(projectId);
      if (data.note !== undefined) setWritten(null);
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      setBusy(false);
      setAsking(false);
    }
  };

  return (
    <section className="flex flex-col gap-4 rounded-md border border-subtle p-4">
      {paused && (
        <p className="text-13 font-medium text-danger-primary" role="alert">
          {t("zil_brand.publish.paused_by", {
            who: account.paused_by?.name ?? "Zil Ops",
            when: formatBrandDate(account.paused_at ?? "", "d MMM, HH:mm"),
          })}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="text-13 text-primary">
            {t(account.from_ops ? "zil_brand.publish.from_ops_on" : "zil_brand.publish.problem_elsewhere")}
          </span>
          <span className="text-12 text-tertiary">
            {[account.name, handlesText(account.handles)].filter(Boolean).join(" · ")}
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          {isAdmin && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              disabled={busy}
              label={t(account.from_ops ? "zil_brand.publish.from_ops_stop" : "zil_brand.publish.from_ops_start")}
              onClick={() => void save({ from_ops: !account.from_ops })}
            />
          )}
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={busy}
            label={t(paused ? "zil_brand.publish.resume_brand" : "zil_brand.publish.pause_brand")}
            onClick={() => (paused ? void save({ paused: false }) : setAsking(true))}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-13 text-tertiary">{t("zil_brand.publish.note")}</span>
        <div className="flex w-full rounded-md border border-subtle">
          <TextArea
            size="md"
            surface="field"
            rows={2}
            maxLength={4000}
            aria-label={t("zil_brand.publish.note")}
            placeholder={t("zil_brand.publish.note_hint")}
            value={written ?? note}
            onChange={(event) => setWritten(event.target.value)}
          />
        </div>
        {written !== null && written !== note && (
          <div className="flex">
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              disabled={busy}
              label={t("save")}
              onClick={() => void save({ note: written })}
            />
          </div>
        )}
      </div>
      <ConfirmDialog
        isOpen={asking}
        isSubmitting={busy}
        handleClose={() => setAsking(false)}
        handleSubmit={() => void save({ paused: true })}
        title={t("zil_brand.publish.pause_title")}
        content={t("zil_brand.publish.pause_content")}
        primaryButtonText={{
          default: t("zil_brand.publish.pause_brand"),
          loading: t("zil_brand.publish.working"),
        }}
        secondaryButtonText={t("zil_brand.publish.back")}
      />
    </section>
  );
}
