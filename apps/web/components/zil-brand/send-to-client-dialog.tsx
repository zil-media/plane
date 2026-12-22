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
import type { TZilSendResult } from "@plane/types";
// helpers
import { registerZilSendConfirm } from "@/helpers/zil-send-to-client";
import type { TZilSend, TZilSendPrompt } from "@/helpers/zil-send-to-client";

type Pending = {
  prompt: TZilSendPrompt;
  send: TZilSend;
  resolve: (result: TZilSendResult | null) => void;
  reject: (error: unknown) => void;
};

/**
 * "¿Enviar al cliente?": asked when a post moves into "Aprobación cliente" and the client doesn't have
 * it yet (see helpers/zil-send-to-client.ts, called from the issue store, so every dropdown, the
 * drag and the work item page share it). Names who gets the email and warns, without blocking, about
 * what the post lacks. Mounted once, in the workspace layout.
 */
export function ZilSendToClientDialog() {
  const { t } = useTranslation();
  const [pending, setPending] = useState<Pending | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const pendingRef = useRef<Pending | null>(null);
  pendingRef.current = pending;

  useEffect(() => {
    const unregister = registerZilSendConfirm(
      (prompt, send) =>
        new Promise<TZilSendResult | null>((resolve, reject) => {
          // a second ask while one is open is a no, so two dialogs never stack
          if (pendingRef.current) return resolve(null);
          setPending({ prompt, send, resolve, reject });
        })
    );
    return () => {
      unregister();
      pendingRef.current?.resolve(null);
    };
  }, []);

  const cancel = () => {
    if (submitting || !pending) return;
    pending.resolve(null);
    setPending(null);
  };

  const confirm = async () => {
    if (!pending) return;
    setSubmitting(true);
    try {
      const result = await pending.send();
      if (result) setToast({ type: "success", title: t("zil_brand.send_done") });
      pending.resolve(result);
    } catch (error) {
      setToast({ type: "error", title: t("zil_brand.send_failed") });
      pending.reject(error);
    } finally {
      setSubmitting(false);
      setPending(null);
    }
  };

  const preview = pending?.prompt.preview;
  return (
    <ConfirmDialog
      isOpen={!!pending}
      variant="primary"
      title={t("zil_brand.send_title")}
      content={
        preview && (
          <>
            <span className="block">{t("zil_brand.send_intro")}</span>
            <span className="mt-2 block break-words">
              {preview.clients.length > 0
                ? t("zil_brand.send_clients", { clients: preview.clients.join(", ") })
                : t("zil_brand.send_no_clients")}
            </span>
            <span className="mt-2 block">
              {t("zil_brand.send_terms", { rounds: preview.change_rounds, days: preview.change_days })}
            </span>
            {preview.gaps.length > 0 && (
              <span className="mt-2 block text-warning-primary">
                {t("zil_brand.send_gaps_title")} {preview.gaps.map((gap) => t(`zil_brand.send_gap_${gap}`)).join(", ")}.
              </span>
            )}
          </>
        )
      }
      primaryButtonText={{ default: t("zil_brand.send_confirm"), loading: t("zil_brand.send_sending") }}
      secondaryButtonText={t("cancel")}
      isSubmitting={submitting}
      handleClose={cancel}
      handleSubmit={() => void confirm()}
    />
  );
}
