/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Tooltip } from "@makeplane/propel/components/tooltip";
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
type TAlertKey = "approvedUnscheduled" | "failed" | "comments" | "scheduledUnapproved";
type TStatus = "not_started" | "in_progress" | "sent" | "approved" | "scheduled";

const ALERT_KEYS: TAlertKey[] = ["approvedUnscheduled", "failed", "comments", "scheduledUnapproved"];

const STATUS_TONE: Record<TStatus, string> = {
  not_started: "bg-layer-3 text-secondary",
  in_progress: "bg-warning-subtle text-warning-primary",
  sent: "bg-accent-subtle text-accent-primary",
  approved: "bg-success-subtle text-success-primary",
  scheduled: "bg-success-subtle text-success-primary",
};

type TRow = {
  brand: TCmBoardBrand;
  total: number;
  status: TStatus;
  pendingClient: number;
  pendingTeam: number;
  alerts: Record<TAlertKey, number>;
};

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

function buildRow(brand: TCmBoardBrand): TRow {
  const { unsent, waiting, changes, approved, missingMedia } = brand.calendar;
  const total = unsent + waiting + changes + approved;
  const scheduled = brand.metricool?.scheduled ?? 0;
  const published = brand.metricool?.published ?? 0;
  const failed = brand.metricool?.failed ?? 0;
  // without a Metricool account nothing can be "approved but not scheduled": there is nowhere to schedule it
  const approvedUnscheduled = brand.metricool ? Math.max(0, approved - scheduled - published - failed) : 0;
  const scheduledUnapproved = brand.metricool ? Math.max(0, scheduled + published - approved) : 0;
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
    alerts: {
      approvedUnscheduled,
      failed,
      comments: brand.unansweredComments,
      scheduledUnapproved,
    },
  };
}

function Count({ value, label }: { value: number; label: string }) {
  return (
    <span className="flex items-baseline gap-1 text-12">
      <span className={cn("font-medium tabular-nums", value === 0 ? "text-placeholder" : "text-primary")}>{value}</span>
      <span className="text-tertiary">{label}</span>
    </span>
  );
}

function ColumnHead({ label, hint, className }: { label: string; hint: string; className?: string }) {
  return (
    <th className={cn("px-3 py-2 text-left text-12 font-medium text-tertiary", className)}>
      <Tooltip label={hint} layout="stacked">
        <span className="cursor-default">{label}</span>
      </Tooltip>
    </th>
  );
}

function formatLastVisit(days: number | null, t: (key: string, params?: Record<string, unknown>) => string) {
  if (days === null) return t("zil_brand.board.last_visit_never");
  if (days === 0) return t("zil_brand.board.last_visit_today");
  if (days >= 14) return t("zil_brand.board.last_visit_weeks", { weeks: Math.floor(days / 7) });
  return t("zil_brand.board.last_visit_days", { days });
}

type Props = {
  workspaceSlug: string;
};

export function ZilCmBoard({ workspaceSlug }: Props) {
  const { t } = useTranslation();
  const router = useRouter();
  const [monthIndex, setMonthIndex] = useState(CM_BOARD_SAMPLE_MONTH.year * 12 + CM_BOARD_SAMPLE_MONTH.month);
  const [pending, setPending] = useState<TPendingFilter>("all");
  const [alert, setAlert] = useState<TAlertKey | null>(null);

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

  const alertTotals = ALERT_KEYS.map((key) => ({
    key,
    count: rows.reduce((sum, row) => sum + row.alerts[key], 0),
  }));

  const visible = rows.filter((row) => {
    if (pending === "client" && row.pendingClient === 0) return false;
    if (pending === "team" && row.pendingTeam === 0) return false;
    if (alert && row.alerts[alert] === 0) return false;
    return true;
  });

  const filtersOn = pending !== "all" || alert !== null;

  return (
    <div className="flex min-w-0 flex-col gap-6 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-18 font-semibold text-primary">{t("zil_brand.my_brands")}</h1>
          <p className="text-13 text-tertiary">{t("zil_brand.my_brands_description")}</p>
        </div>
        <div className="flex items-center gap-1">
          <Button
            variant="ghost"
            size="xs"
            stretch="auto"
            icon={<ChevronLeft className="size-3.5" />}
            label={t("zil_brand.board.previous_month")}
            onClick={() => setMonthIndex((current) => current - 1)}
          />
          <span className="min-w-32 text-center text-14 font-medium text-primary">
            {t(`zil_brand.board.month_${month}`)} {year}
          </span>
          <Button
            variant="ghost"
            size="xs"
            stretch="auto"
            icon={<ChevronRight className="size-3.5" />}
            iconPosition="end"
            label={t("zil_brand.board.next_month")}
            onClick={() => setMonthIndex((current) => current + 1)}
          />
        </div>
      </div>

      <p className="rounded-md border border-subtle bg-layer-1 px-4 py-3 text-13 text-secondary">
        {t("zil_brand.board.sample_notice")}
      </p>

      {!hasData ? (
        <div className="flex flex-col gap-1 rounded-md border border-subtle p-6">
          <p className="text-13 text-primary">{t("zil_brand.board.empty_month")}</p>
          <p className="text-13 text-tertiary">{t("zil_brand.board.empty_month_hint")}</p>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              {alertTotals.map(({ key, count }) => (
                <Tooltip key={key} label={t(`zil_brand.board.alert_${key}_hint`)} layout="stacked">
                  <span>
                    <Button
                      variant={alert === key ? "primary" : "secondary"}
                      size="xs"
                      stretch="auto"
                      disabled={count === 0}
                      aria-pressed={alert === key}
                      label={`${count} · ${t(`zil_brand.board.alert_${key}`)}`}
                      onClick={() => setAlert((current) => (current === key ? null : key))}
                    />
                  </span>
                </Tooltip>
              ))}
            </div>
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
          </div>

          {visible.length === 0 ? (
            <div className="flex flex-col items-start gap-3 rounded-md border border-subtle p-6">
              <p className="text-13 text-primary">{t("zil_brand.board.no_results")}</p>
              {filtersOn && (
                <Button
                  variant="secondary"
                  size="xs"
                  stretch="auto"
                  label={t("zil_brand.board.clear_filters")}
                  onClick={() => {
                    setPending("all");
                    setAlert(null);
                  }}
                />
              )}
            </div>
          ) : (
            <div className="overflow-x-auto rounded-md border border-subtle">
              <table className="w-full min-w-[68rem] border-collapse">
                <thead className="border-b border-subtle bg-layer-1">
                  <tr>
                    <ColumnHead label={t("zil_brand.board.col_brand")} hint={t("zil_brand.board.col_brand_hint")} />
                    <ColumnHead label={t("zil_brand.board.col_scripts")} hint={t("zil_brand.board.col_scripts_hint")} />
                    <ColumnHead
                      label={t("zil_brand.board.col_calendar")}
                      hint={t("zil_brand.board.col_calendar_hint")}
                    />
                    <ColumnHead
                      label={t("zil_brand.board.col_metricool")}
                      hint={t("zil_brand.board.col_metricool_hint")}
                    />
                    <ColumnHead label={t("zil_brand.board.col_pending")} hint={t("zil_brand.board.col_pending_hint")} />
                    <ColumnHead
                      label={t("zil_brand.board.col_last_visit")}
                      hint={t("zil_brand.board.col_last_visit_hint")}
                    />
                  </tr>
                </thead>
                <tbody>
                  {visible.map(({ brand, total, status, pendingClient, pendingTeam }) => {
                    const href = `/${workspaceSlug}/projects/${brand.projectId}/issues`;
                    const cms = brand.cms.join(", ");
                    return (
                      <tr
                        key={brand.projectId}
                        className="cursor-pointer border-b border-subtle align-top last:border-b-0 hover:bg-layer-1"
                        onClick={() => router.push(href)}
                      >
                        <td className="w-72 max-w-72 px-3 py-3">
                          <div className="flex items-center gap-3">
                            <ZilBrandLogo name={brand.name} color={brand.color} size={32} />
                            <div className="flex min-w-0 flex-col gap-0.5">
                              <Link
                                href={href}
                                onClick={(event) => event.stopPropagation()}
                                className="truncate text-14 font-medium text-primary hover:underline"
                                title={brand.name}
                              >
                                {brand.name}
                              </Link>
                              <span className="truncate text-12 text-tertiary" title={cms}>
                                {cms}
                              </span>
                              <span
                                className={cn(
                                  "w-fit rounded-sm px-1.5 py-0.5 text-11 font-medium whitespace-nowrap",
                                  STATUS_TONE[status]
                                )}
                              >
                                {t(`zil_brand.board.status_${status}`)}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex flex-col gap-0.5">
                            <Count value={brand.scripts.draft} label={t("zil_brand.board.scripts_draft")} />
                            <Count value={brand.scripts.withClient} label={t("zil_brand.board.scripts_with_client")} />
                            <Count value={brand.scripts.changes} label={t("zil_brand.board.scripts_changes")} />
                            <Count value={brand.scripts.approved} label={t("zil_brand.board.scripts_approved")} />
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex flex-col gap-0.5">
                            <span className="text-12 font-medium text-primary">
                              {t("zil_brand.board.posts_total", { count: total })}
                            </span>
                            <Count value={brand.calendar.unsent} label={t("zil_brand.board.calendar_unsent")} />
                            <Count value={brand.calendar.waiting} label={t("zil_brand.board.calendar_waiting")} />
                            <Count value={brand.calendar.changes} label={t("zil_brand.board.calendar_changes")} />
                            <Count value={brand.calendar.approved} label={t("zil_brand.board.calendar_approved")} />
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          {brand.metricool ? (
                            <div className="flex flex-col gap-0.5">
                              <Count
                                value={brand.metricool.scheduled}
                                label={t("zil_brand.board.metricool_scheduled")}
                              />
                              <Count
                                value={brand.metricool.published}
                                label={t("zil_brand.board.metricool_published")}
                              />
                              <span
                                className={cn(
                                  "flex items-baseline gap-1 text-12",
                                  brand.metricool.failed > 0 && "text-danger-primary"
                                )}
                              >
                                <span
                                  className={cn(
                                    "font-medium tabular-nums",
                                    brand.metricool.failed === 0 && "text-placeholder"
                                  )}
                                >
                                  {brand.metricool.failed}
                                </span>
                                <span className={brand.metricool.failed > 0 ? undefined : "text-tertiary"}>
                                  {t("zil_brand.board.metricool_failed")}
                                </span>
                              </span>
                            </div>
                          ) : (
                            <span className="text-12 text-tertiary">{t("zil_brand.board.metricool_no_account")}</span>
                          )}
                        </td>
                        <td className="px-3 py-3">
                          {pendingClient + pendingTeam === 0 ? (
                            <span className="text-12 text-tertiary">{t("zil_brand.board.nothing_pending")}</span>
                          ) : (
                            <div className="flex flex-col gap-0.5">
                              <Tooltip label={t("zil_brand.board.pending_client_hint")} layout="stacked">
                                <span className="w-fit">
                                  <Count value={pendingClient} label={t("zil_brand.board.filter_client")} />
                                </span>
                              </Tooltip>
                              <Tooltip label={t("zil_brand.board.pending_team_hint")} layout="stacked">
                                <span className="w-fit">
                                  <Count value={pendingTeam} label={t("zil_brand.board.filter_team")} />
                                </span>
                              </Tooltip>
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-3 text-12 whitespace-nowrap text-secondary">
                          {formatLastVisit(brand.lastClientVisitDays, t)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
