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
import type { TZilSharePreview, TZilShareResult } from "@plane/types";
// helpers
import { registerZilShareConfirm } from "@/helpers/zil-share-with-client";
import type { TZilShare } from "@/helpers/zil-share-with-client";

type Pending = {
  preview: TZilSharePreview;
  share: TZilShare;
  resolve: (result: TZilShareResult | null) => void;
  reject: (error: unknown) => void;
};

/**
 * "¿Compartir con el cliente?": asked by a post's share button and its menu (hooks/use-zil-client-sharing).
 * Names who gets the email and warns, without blocking, about what the post lacks. Mounted once, in the
 * workspace layout.
 */
export function ZilShareWithClientDialog() {
  const { t } = useTranslation();
  const [pending, setPending] = useState<Pending | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const pendingRef = useRef<Pending | null>(null);
  pendingRef.current = pending;

  useEffect(() => {
    const unregister = registerZilShareConfirm(
      (preview, share) =>
        new Promise<TZilShareResult | null>((resolve, reject) => {
          // a second ask while one is open is a no, so two dialogs never stack
          if (pendingRef.current) return resolve(null);
          setPending({ preview, share, resolve, reject });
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
      const result = await pending.share();
      setToast({ type: "success", title: t("zil_brand.share_done") });
      pending.resolve(result);
    } catch (error) {
      setToast({ type: "error", title: t("zil_brand.share_failed") });
      pending.reject(error);
    } finally {
      setSubmitting(false);
      setPending(null);
    }
  };

  const preview = pending?.preview;
  return (
    <ConfirmDialog
      isOpen={!!pending}
      variant="primary"
      title={t("zil_brand.share_title")}
      content={
        preview && (
          <>
            <span className="block">{t("zil_brand.share_intro")}</span>
            <span className="mt-2 block break-words">
              {preview.clients.length > 0
                ? t("zil_brand.share_clients", { clients: preview.clients.join(", ") })
                : t("zil_brand.share_no_clients")}
            </span>
            <span className="mt-2 block">
              {t("zil_brand.share_terms", { rounds: preview.change_rounds, days: preview.change_days })}
            </span>
            {preview.gaps.length > 0 && (
              <span className="mt-2 block text-warning-primary">
                {t("zil_brand.share_gaps_title")}{" "}
                {preview.gaps.map((gap) => t(`zil_brand.share_gap_${gap}`)).join(", ")}.
              </span>
            )}
          </>
        )
      }
      primaryButtonText={{ default: t("zil_brand.share_confirm"), loading: t("zil_brand.share_sending") }}
      secondaryButtonText={t("cancel")}
      isSubmitting={submitting}
      handleClose={cancel}
      handleSubmit={() => void confirm()}
    />
  );
}
