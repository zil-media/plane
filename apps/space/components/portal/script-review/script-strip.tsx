/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { FileText } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import type { TZilPortalScriptBatchCard } from "@plane/types";

type Props = {
  batches: TZilPortalScriptBatchCard[];
  onOpen: (batchId: string) => void;
};

/** Above the calendar, next to the posts to review: each batch of scripts as one card, never the
 * scripts themselves (they are reviewed one at a time). */
export function PortalScriptStrip({ batches, onOpen }: Props) {
  const { t } = useTranslation();
  if (batches.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-16 font-semibold text-primary">{t("zil_portal.scripts.to_review_title")}</h2>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {batches.map((batch) => (
          <div key={batch.id} className="flex flex-col gap-3 rounded-md border border-subtle p-3">
            <div className="flex items-start gap-2">
              <FileText className="mt-0.5 size-4 flex-shrink-0 text-tertiary" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-14 font-medium text-primary">{batch.title}</p>
                <p className="text-12 text-tertiary">
                  {t("zil_portal.scripts.batch_progress", { count: batch.count, reviewed: batch.reviewed })}
                </p>
              </div>
            </div>
            <div className="h-1 w-full overflow-hidden rounded-full bg-layer-3">
              <div
                className="h-full rounded-full bg-accent-primary"
                style={{ width: `${batch.count ? (batch.reviewed / batch.count) * 100 : 0}%` }}
              />
            </div>
            <div className="self-start">
              <Button
                variant="primary"
                size="lg"
                stretch="auto"
                label={batch.reviewed > 0 ? t("zil_portal.scripts.resume") : t("zil_portal.scripts.start")}
                onClick={() => onOpen(batch.id)}
              />
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
