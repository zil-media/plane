/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ChevronLeft, ChevronRight } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";

/** Months since year 0, so moving between them is adding or taking one. */
export const currentMonthIndex = () => {
  const now = new Date();
  return now.getFullYear() * 12 + now.getMonth();
};

/** "2026-12", as the API takes it. */
export const monthParam = (monthIndex: number) =>
  `${Math.floor(monthIndex / 12)}-${String((monthIndex % 12) + 1).padStart(2, "0")}`;

type Props = { monthIndex: number; onChange: (monthIndex: number) => void };

export function MonthSwitcher({ monthIndex, onChange }: Props) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-1 text-14 text-primary">
      <button
        type="button"
        onClick={() => onChange(monthIndex - 1)}
        aria-label={t("zil_brand.board.previous_month")}
        className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary"
      >
        <ChevronLeft className="size-4" />
      </button>
      <span className="min-w-32 text-center font-medium">
        {t(`zil_brand.board.month_${monthIndex % 12}`)} {Math.floor(monthIndex / 12)}
      </span>
      <button
        type="button"
        onClick={() => onChange(monthIndex + 1)}
        aria-label={t("zil_brand.board.next_month")}
        className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary"
      >
        <ChevronRight className="size-4" />
      </button>
    </div>
  );
}
