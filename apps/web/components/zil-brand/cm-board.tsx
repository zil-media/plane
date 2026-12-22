/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { cn } from "@plane/utils";
// components
import { AttentionList, WatchStatus } from "@/components/zil-publications/attention-list";
import { MonthSwitcher, currentMonthIndex, monthParam } from "@/components/zil-publications/month-switcher";
import { errorCode, whyText } from "@/components/zil-publications/helpers";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
import { useZilBoard } from "@/hooks/use-zil-publications";
import type { TZilBoardBrand } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { ZilBrandLogo } from "./brand-logo";

const zilPublicationsService = new ZilPublicationsService();

type TPendingFilter = "all" | "client" | "team";
type TStatus = "not_started" | "in_progress" | "sent" | "approved" | "scheduled";

type TRow = {
  brand: TZilBoardBrand;
  total: number;
  status: TStatus;
  pendingClient: number;
  pendingTeam: number;
  /** the one thing to look at first, or null when nothing is pending */
  next: { key: TNextKey; count: number } | null;
};

type TNextKey = "attention" | "comments" | "changes" | "missing_media" | "unscheduled" | "unsent" | "waiting";

/** The furthest stage that at least half of the month's posts reached. */
function deriveStatus(brand: TZilBoardBrand, total: number): TStatus {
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

/** The first non-zero of the candidates, in order of urgency (what is wrong in Metricool before a draft). */
function nextUp(candidates: [TNextKey, number][]): TRow["next"] {
  const found = candidates.find(([, count]) => count > 0);
  return found ? { key: found[0], count: found[1] } : null;
}

function buildRow(brand: TZilBoardBrand): TRow {
  const { unsent, waiting, changes, approved, missing_media: missingMedia } = brand.calendar;
  const total = unsent + waiting + changes + approved;
  return {
    brand,
    total,
    status: deriveStatus(brand, total),
    // the client owes us an answer on what we sent; the team owes everything else
    pendingClient: waiting + brand.scripts.with_client,
    pendingTeam:
      unsent +
      changes +
      missingMedia +
      brand.scripts.draft +
      brand.scripts.changes +
      brand.unscheduled +
      brand.attention +
      brand.unanswered_comments,
    next: nextUp([
      ["attention", brand.attention],
      ["comments", brand.unanswered_comments],
      ["changes", changes + brand.scripts.changes],
      ["missing_media", missingMedia],
      ["unscheduled", brand.unscheduled],
      ["unsent", unsent + brand.scripts.draft],
      ["waiting", waiting + brand.scripts.with_client],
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
  const base = `/${workspaceSlug}/projects/${brand.project_id}`;
  const cms = brand.cms.join(", ");
  return (
    <li className="border-b border-subtle last:border-b-0">
      <button
        type="button"
        onClick={() => setOpen((now) => !now)}
        aria-expanded={open}
        className="grid w-full grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-4 px-4 py-3 text-left hover:bg-layer-1 md:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,2fr)_minmax(0,1.3fr)_auto]"
      >
        <span className="flex min-w-0 items-center gap-3">
          <ZilBrandLogo name={brand.name} logoUrl={brand.logo_url} color={brand.color} size={28} />
          <span className="flex min-w-0 flex-col">
            <span className="truncate text-14 font-medium text-primary" title={brand.name}>
              {brand.name}
            </span>
            <span className="truncate text-12 text-tertiary" title={cms}>
              {cms}
            </span>
          </span>
        </span>
        <span className="hidden min-w-0 flex-col md:flex">
          <span className="truncate text-13 text-primary">{t(`zil_brand.board.status_${status}`)}</span>
          <span className="truncate text-12 text-tertiary">
            {total > 0
              ? t("zil_brand.board.approved_of", { approved: brand.calendar.approved, total })
              : t("zil_brand.board.no_posts")}
          </span>
        </span>
        <span
          className={cn(
            "min-w-0 text-13 md:truncate",
            next?.key === "attention" ? "text-danger-primary" : next ? "text-primary" : "text-tertiary"
          )}
        >
          {next ? t(`zil_brand.board.next_${next.key}`, { count: next.count }) : t("zil_brand.board.nothing_pending")}
        </span>
        <span className="hidden min-w-0 flex-col text-12 text-tertiary md:flex">
          <span className="truncate">
            {[
              pendingClient > 0 && t("zil_brand.board.pending_client", { count: pendingClient }),
              pendingTeam > 0 && t("zil_brand.board.pending_team", { count: pendingTeam }),
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <span className="truncate">
            {brand.last_client_visit_days === null
              ? t("zil_brand.board.last_visit_never_short")
              : t("zil_brand.board.last_visit_short", {
                  when: formatLastVisit(brand.last_client_visit_days, t).toLowerCase(),
                })}
          </span>
        </span>
        <ChevronDown className={cn("size-4 text-tertiary transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="flex flex-col gap-3 px-4 pb-4 md:pl-[3.75rem]">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="flex flex-col gap-1">
              <span className="text-12 font-medium text-secondary">{t("zil_brand.board.col_scripts")}</span>
              <div className="flex flex-wrap gap-x-3 gap-y-0.5">
                {Object.values(brand.scripts).every((value) => value === 0) && (
                  <span className="text-12 text-tertiary">{t("zil_brand.board.no_scripts")}</span>
                )}
                <Count value={brand.scripts.draft} label={t("zil_brand.board.scripts_draft")} />
                <Count value={brand.scripts.with_client} label={t("zil_brand.board.scripts_with_client")} />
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
                <Count value={brand.calendar.missing_media} label={t("zil_brand.board.calendar_missing_media")} />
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
          <div className="flex flex-wrap gap-4">
            <Link href={`${base}/issues`} className="w-fit text-13 text-accent-primary hover:underline">
              {t("zil_brand.board.open_brand")}
            </Link>
            {brand.metricool && (
              <Link href={`${base}/publications`} className="w-fit text-13 text-accent-primary hover:underline">
                {t("sidebar.publications")}
              </Link>
            )}
          </div>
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
  const [monthIndex, setMonthIndex] = useState(currentMonthIndex);
  const [pending, setPending] = useState<TPendingFilter>("all");
  const { data, error, mutate } = useZilBoard(workspaceSlug, monthParam(monthIndex));

  const { allowPermissions } = useUserPermissions();
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE, workspaceSlug);
  const [stopping, setStopping] = useState(false);
  const [busy, setBusy] = useState(false);
  const pauseAll = async (paused: boolean) => {
    setBusy(true);
    try {
      await zilPublicationsService.pauseAll(workspaceSlug, paused);
      setToast({ type: "success", title: t(paused ? "zil_brand.publish.pausing" : "zil_brand.publish.resuming") });
      await mutate();
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      setBusy(false);
      setStopping(false);
    }
  };

  // most pending first; the brand name keeps ties stable
  const rows = useMemo(
    () =>
      orderBy(
        (data?.brands ?? []).map(buildRow),
        [(row) => row.pendingClient + row.pendingTeam, (row) => row.brand.name],
        ["desc", "asc"]
      ),
    [data?.brands]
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
          {error ? (
            <p className="text-13 text-danger-primary" role="alert">
              {t("zil_brand.board.load_error")}
            </p>
          ) : (
            data?.watch && <WatchStatus watch={data.watch} />
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <MonthSwitcher monthIndex={monthIndex} onChange={setMonthIndex} />
          {isAdmin && data?.enabled && (
            <>
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                label={t("zil_brand.publish.pause_all")}
                onClick={() => setStopping(true)}
              />
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                disabled={busy}
                label={t("zil_brand.publish.resume_all")}
                onClick={() => void pauseAll(false)}
              />
            </>
          )}
        </div>
      </div>
      <ConfirmDialog
        isOpen={stopping}
        isSubmitting={busy}
        handleClose={() => setStopping(false)}
        handleSubmit={() => void pauseAll(true)}
        title={t("zil_brand.publish.pause_all_title")}
        content={t("zil_brand.publish.pause_content")}
        primaryButtonText={{ default: t("zil_brand.publish.pause_all"), loading: t("zil_brand.publish.working") }}
        secondaryButtonText={t("zil_brand.publish.back")}
      />

      {data && (
        <AttentionList alerts={data.alerts} workspaceSlug={workspaceSlug} limit={3} onChanged={() => mutate()} />
      )}

      {!data ? (
        !error && (
          <Loader className="flex flex-col gap-3">
            <Loader.Item height="56px" />
            <Loader.Item height="56px" />
            <Loader.Item height="56px" />
          </Loader>
        )
      ) : data.brands.length === 0 ? (
        <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">{t("zil_brand.no_brands")}</p>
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
                <BrandRow key={row.brand.project_id} row={row} workspaceSlug={workspaceSlug} />
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
