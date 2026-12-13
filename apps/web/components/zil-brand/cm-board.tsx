/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { cn } from "@plane/utils";
// local imports
import { ZilBrandLogo } from "./brand-logo";
import { CM_BOARD_SAMPLE, CM_BOARD_SAMPLE_MONTH } from "./cm-board-sample";
import type { TCmBoardBrand } from "./cm-board-sample";

/**
 * PROTOTYPE: the community-manager board of "Mis marcas", fed by the hardcoded cm-board-sample.ts.
 * Everything below the sample is derived from its counts, so wiring a real source only replaces the sample.
 */

type TPendingFilter = "all" | "client" | "team";
type TStatus = "not_started" | "in_progress" | "sent" | "approved" | "scheduled";

type TRow = {
  brand: TCmBoardBrand;
  total: number;
  status: TStatus;
  pendingClient: number;
  pendingTeam: number;
  /** the one thing to look at first, or null when nothing is pending */
  next: { key: TNextKey; count: number } | null;
};

type TNextKey = "failed" | "comments" | "changes" | "missing_media" | "unscheduled" | "unsent" | "waiting";

/** The furthest stage that at least half of the month's posts reached. */
function deriveStatus(brand: TCmBoardBrand, total: number): TStatus {
  const { unsent, waiting, changes, approved } = brand.calendar;
  const inMetricool = (brand.metricool?.scheduled ?? 0) + (brand.metricool?.published ?? 0);
  const scriptsTotal = Object.values(brand.scripts).reduce((sum, n) => sum + n, 0);
  if (total === 0 && scriptsTotal === 0) return "not_started";
  const half = total / 2;
  if (total > 0 && inMetricool >= half) return "scheduled";
  if (total > 0 && approved >= half) return "approved";
  if (total > 0 && waiting + changes + approved >= half && waiting + changes + approved > unsent) return "sent";
  return "in_progress";
}

/** The first non-zero of the candidates, in order of urgency (a failed post before a draft). */
function nextUp(candidates: [TNextKey, number][]): TRow["next"] {
  const found = candidates.find(([, count]) => count > 0);
  return found ? { key: found[0], count: found[1] } : null;
}

function buildRow(brand: TCmBoardBrand): TRow {
  const { unsent, waiting, changes, approved, missingMedia } = brand.calendar;
  const total = unsent + waiting + changes + approved;
  const scheduled = brand.metricool?.scheduled ?? 0;
  const published = brand.metricool?.published ?? 0;
  const failed = brand.metricool?.failed ?? 0;
  // without a Metricool account nothing can be "approved but not scheduled": there is nowhere to schedule it
  const approvedUnscheduled = brand.metricool ? Math.max(0, approved - scheduled - published - failed) : 0;
  return {
    brand,
    total,
    status: deriveStatus(brand, total),
    // the client owes us an answer on what we sent; the team owes everything else
    pendingClient: waiting + brand.scripts.withClient,
    pendingTeam:
      unsent +
      changes +
      missingMedia +
      brand.scripts.draft +
      brand.scripts.changes +
      approvedUnscheduled +
      failed +
      brand.unansweredComments,
    next: nextUp([
      ["failed", failed],
      ["comments", brand.unansweredComments],
      ["changes", changes + brand.scripts.changes],
      ["missing_media", missingMedia],
      ["unscheduled", approvedUnscheduled],
      ["unsent", unsent + brand.scripts.draft],
      ["waiting", waiting + brand.scripts.withClient],
    ]),
  };
}

/** A count and what it counts; nothing for a zero. */
function Count({ value, label }: { value: number; label: string }) {
  if (value === 0) return null;
  return (
    <span className="flex items-baseline gap-1 text-12">
      <span className="font-medium text-primary tabular-nums">{value}</span>
      <span className="text-tertiary">{label}</span>
    </span>
  );
}

function formatLastVisit(days: number | null, t: (key: string, params?: Record<string, unknown>) => string) {
  if (days === null) return t("zil_brand.board.last_visit_never");
  if (days === 0) return t("zil_brand.board.last_visit_today");
  if (days >= 14) return t("zil_brand.board.last_visit_weeks", { weeks: Math.floor(days / 7) });
  return t("zil_brand.board.last_visit_days", { days });
}

/** One brand: what stage its month is in and the one thing to look at; the breakdown opens below. */
function BrandRow({ row, workspaceSlug }: { row: TRow; workspaceSlug: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const { brand, total, status, pendingClient, pendingTeam, next } = row;
  const href = `/${workspaceSlug}/projects/${brand.projectId}/issues`;
  const cms = brand.cms.join(", ");
  return (
    <li className="border-b border-subtle last:border-b-0">
      <button
        type="button"
        onClick={() => setOpen((now) => !now)}
        aria-expanded={open}
        className="grid w-full grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,2fr)_minmax(0,1.3fr)_auto] items-center gap-4 px-4 py-3 text-left hover:bg-layer-1"
      >
        <span className="flex min-w-0 items-center gap-3">
          <ZilBrandLogo name={brand.name} color={brand.color} size={28} />
          <span className="flex min-w-0 flex-col">
            <span className="truncate text-14 font-medium text-primary" title={brand.name}>
              {brand.name}
            </span>
            <span className="truncate text-12 text-tertiary" title={cms}>
              {cms}
            </span>
          </span>
        </span>
        <span className="flex min-w-0 flex-col">
          <span className="truncate text-13 text-primary">{t(`zil_brand.board.status_${status}`)}</span>
          <span className="truncate text-12 text-tertiary">
            {total > 0
              ? t("zil_brand.board.approved_of", { approved: brand.calendar.approved, total })
              : t("zil_brand.board.no_posts")}
          </span>
        </span>
        <span
          className={cn(
            "min-w-0 truncate text-13",
            next?.key === "failed" ? "text-danger-primary" : next ? "text-primary" : "text-tertiary"
          )}
        >
          {next ? t(`zil_brand.board.next_${next.key}`, { count: next.count }) : t("zil_brand.board.nothing_pending")}
        </span>
        <span className="flex min-w-0 flex-col text-12 text-tertiary">
          <span className="truncate">
            {[
              pendingClient > 0 && t("zil_brand.board.pending_client", { count: pendingClient }),
              pendingTeam > 0 && t("zil_brand.board.pending_team", { count: pendingTeam }),
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <span className="truncate">
            {brand.lastClientVisitDays === null
              ? t("zil_brand.board.last_visit_never_short")
              : t("zil_brand.board.last_visit_short", {
                  when: formatLastVisit(brand.lastClientVisitDays, t).toLowerCase(),
                })}
          </span>
        </span>
        <ChevronDown className={cn("size-4 text-tertiary transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="flex flex-col gap-3 px-4 pb-4 pl-[3.75rem]">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="flex flex-col gap-1">
              <span className="text-12 font-medium text-secondary">{t("zil_brand.board.col_scripts")}</span>
              <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                {Object.values(brand.scripts).every((value) => value === 0) && (
                  <span className="text-12 text-tertiary">{t("zil_brand.board.no_scripts")}</span>
                )}
                <Count value={brand.scripts.draft} label={t("zil_brand.board.scripts_draft")} />
                <Count value={brand.scripts.withClient} label={t("zil_brand.board.scripts_with_client")} />
                <Count value={brand.scripts.changes} label={t("zil_brand.board.scripts_changes")} />
                <Count value={brand.scripts.approved} label={t("zil_brand.board.scripts_approved")} />
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-12 font-medium text-secondary">{t("zil_brand.board.col_calendar")}</span>
              <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                <Count value={brand.calendar.unsent} label={t("zil_brand.board.calendar_unsent")} />
                <Count value={brand.calendar.waiting} label={t("zil_brand.board.calendar_waiting")} />
                <Count value={brand.calendar.changes} label={t("zil_brand.board.calendar_changes")} />
                <Count value={brand.calendar.approved} label={t("zil_brand.board.calendar_approved")} />
                <Count value={brand.calendar.missingMedia} label={t("zil_brand.board.calendar_missing_media")} />
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-12 font-medium text-secondary">{t("zil_brand.board.col_metricool")}</span>
              {brand.metricool ? (
                <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                  {Object.values(brand.metricool).every((value) => value === 0) && (
                    <span className="text-12 text-tertiary">{t("zil_brand.board.metricool_empty")}</span>
                  )}
                  <Count value={brand.metricool.scheduled} label={t("zil_brand.board.metricool_scheduled")} />
                  <Count value={brand.metricool.published} label={t("zil_brand.board.metricool_published")} />
                  <Count value={brand.metricool.failed} label={t("zil_brand.board.metricool_failed")} />
                </div>
              ) : (
                <span className="text-12 text-tertiary">{t("zil_brand.board.metricool_no_account")}</span>
              )}
            </div>
          </div>
          <Link href={href} className="w-fit text-13 text-accent-primary hover:underline">
            {t("zil_brand.board.open_brand")}
          </Link>
        </div>
      )}
    </li>
  );
}

type Props = {
  workspaceSlug: string;
};

export function ZilCmBoard({ workspaceSlug }: Props) {
  const { t } = useTranslation();
  const [monthIndex, setMonthIndex] = useState(CM_BOARD_SAMPLE_MONTH.year * 12 + CM_BOARD_SAMPLE_MONTH.month);
  const [pending, setPending] = useState<TPendingFilter>("all");

  const year = Math.floor(monthIndex / 12);
  const month = monthIndex % 12;
  const hasData = year === CM_BOARD_SAMPLE_MONTH.year && month === CM_BOARD_SAMPLE_MONTH.month;

  // most pending first; the brand name keeps ties stable
  const rows = useMemo(
    () =>
      orderBy(
        CM_BOARD_SAMPLE.map(buildRow),
        [(row) => row.pendingClient + row.pendingTeam, (row) => row.brand.name],
        ["desc", "asc"]
      ),
    []
  );

  const visible = rows.filter((row) => {
    if (pending === "client") return row.pendingClient > 0;
    if (pending === "team") return row.pendingTeam > 0;
    return true;
  });

  return (
    <div className="flex min-w-0 flex-col gap-6 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-18 font-semibold text-primary">{t("zil_brand.my_brands")}</h1>
          <p className="text-13 text-tertiary">{t("zil_brand.board.sample_notice")}</p>
        </div>
        <div className="flex items-center gap-1 text-14 text-primary">
          <button
            type="button"
            onClick={() => setMonthIndex((current) => current - 1)}
            aria-label={t("zil_brand.board.previous_month")}
            className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary"
          >
            <ChevronLeft className="size-4" />
          </button>
          <span className="min-w-32 text-center font-medium">
            {t(`zil_brand.board.month_${month}`)} {year}
          </span>
          <button
            type="button"
            onClick={() => setMonthIndex((current) => current + 1)}
            aria-label={t("zil_brand.board.next_month")}
            className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary"
          >
            <ChevronRight className="size-4" />
          </button>
        </div>
      </div>

      {!hasData ? (
        <div className="flex flex-col gap-1 rounded-md border border-subtle p-6">
          <p className="text-13 text-primary">{t("zil_brand.board.empty_month")}</p>
          <p className="text-13 text-tertiary">{t("zil_brand.board.empty_month_hint")}</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex items-center gap-2">
            <span className="text-12 text-tertiary">{t("zil_brand.board.pending_filter")}</span>
            {(["all", "client", "team"] as const).map((value) => (
              <Button
                key={value}
                variant={pending === value ? "primary" : "secondary"}
                size="xs"
                stretch="auto"
                aria-pressed={pending === value}
                label={t(`zil_brand.board.filter_${value}`)}
                onClick={() => setPending(value)}
              />
            ))}
          </div>
          {visible.length === 0 ? (
            <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">
              {t("zil_brand.board.no_results")}
            </p>
          ) : (
            <ul className="rounded-md border border-subtle">
              {visible.map((row) => (
                <BrandRow key={row.brand.projectId} row={row} workspaceSlug={workspaceSlug} />
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
