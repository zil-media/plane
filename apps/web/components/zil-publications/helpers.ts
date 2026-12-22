/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { formatLocalizedDate } from "@plane/utils";
import type {
  TZilActionResult,
  TZilProblem,
  TZilPublication,
  TZilPublicationMarks,
  TZilSheet,
  TZilSheetFile,
} from "@/services/zil-publications.service";

type TTranslate = (key: string, params?: Record<string, unknown>) => string;

const NETWORK_NAMES: Record<string, string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  tiktok: "TikTok",
  youtube: "YouTube",
  linkedin: "LinkedIn",
  twitter: "X",
  threads: "Threads",
  pinterest: "Pinterest",
};

export const networkName = (network: string) => NETWORK_NAMES[network] ?? network;

/** The API's dates carry the brands' hour: shown as they are written, whatever the browser's zone. */
export const formatBrandDate = (iso: string, token: string) => formatLocalizedDate(iso.slice(0, 19), token);

const KINDS = new Set(["POST", "REEL", "STORY", "TRIAL_REEL"]);

export const kindKey = (kind: string) =>
  kind === "CAROUSEL"
    ? "zil_brand.publish.kind_carousel"
    : `zil_brand.publications.kind_${KINDS.has(kind) ? kind.toLowerCase() : "post"}`;

/** What needs someone on a post, in the words of its alert; "" when nothing does. */
export function markAlert(t: TTranslate, mark: TZilPublicationMarks[string] | undefined) {
  const alert = mark?.removed.length
    ? { kind: "removed", network: mark.removed.map(networkName).join(", ") }
    : mark?.alert && { kind: mark.alert.kind, network: networkName(mark.alert.network) };
  return alert ? t(`zil_brand.publications.alert_${alert.kind}`, { network: alert.network, detail: "" }) : "";
}

/** The first line of the text that says something. */
export const firstLine = (post: Pick<TZilPublication, "text">) =>
  post.text
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean) ?? "";

/** The networks Ops can schedule on, in the API's order. */
export const NETWORKS = ["instagram", "tiktok", "facebook", "linkedin", "youtube"];

export const isVideo = (file: TZilSheetFile) => file.type.startsWith("video/");

export const blocks = (problems: TZilProblem[]) => problems.filter((problem) => problem.level === "block");

/** A network refused it before: it may be out all the same, so someone looks at the account first. */
export const isDoubtful = (sheet: Pick<TZilSheet, "targets">) =>
  sheet.targets.some((target) => target.state === "failed" && target.cause === "network");

/** It is, or may be, in Metricool waiting for its hour. */
export const isLive = (sheet: Pick<TZilSheet, "targets">) =>
  sheet.targets.some((target) => target.state !== "failed" && target.state !== "published");

/** The networks a new send would load: the ones it isn't in, or that failed. */
export const due = (sheet: Pick<TZilSheet, "networks" | "targets">) =>
  sheet.networks.filter((name) => !sheet.targets.some((row) => row.network === name && row.state !== "failed"));

/** The post's day and hour as the item has them, in the brands' time. */
export const sheetMoment = (issue: TZilSheet["issue"], token: string) =>
  issue.date ? formatBrandDate(`${issue.date}T${issue.time ?? "00:00"}:00`, token) : "";

/** What stops a post, or is worth a look, in words. */
export function problemText(t: TTranslate, problem: TZilProblem) {
  const { data } = problem;
  if (problem.code === "file_hdr") return t("zil_brand.publish.why_file_hdr");
  return t(`zil_brand.publish.problem_${problem.code}`, {
    ...data,
    network: networkName(problem.network),
    title: data.title || "Metricool",
    at: typeof data.at === "string" ? formatBrandDate(data.at, "d MMM, HH:mm") : "",
    pieces: Array.isArray(data.pieces) ? data.pieces.join(" · ") : "",
  });
}

const WHY = new Set([
  "already_out",
  "cancel_first",
  "changed_meanwhile",
  "edit_unconfirmed",
  "edited_there",
  "file_convert",
  "file_hdr",
  "look_first",
  "metricool_auth",
  "metricool_rejected",
  "mismatch",
  "network",
  "no_state",
  "not_cancelled",
  "not_found_yet",
  "not_reviewed",
  "not_sent",
  "off",
  "portal_off",
  "several_networks",
  "too_late",
]);
const SAME_WHY: Record<string, string> = {
  being_edited: "busy",
  sending: "busy",
  still_looking: "busy",
  gone: "gone",
  not_found: "gone",
  metricool_not_found: "gone",
  has_network: "taken",
  taken: "taken",
  metricool_busy: "metricool_down",
  metricool_down: "metricool_down",
  metricool_off: "metricool_down",
  metricool_unknown: "metricool_down",
};
// what the checks also say, without anything to fill in
const SAME_AS_PROBLEM = new Set(["brand_paused", "no_account", "no_date", "no_time", "past"]);

/** Why something couldn't be done, from the API's code. */
export function whyText(t: TTranslate, code: string | undefined) {
  if (code && SAME_AS_PROBLEM.has(code)) return t(`zil_brand.publish.problem_${code}`);
  if (code && WHY.has(code)) return t(`zil_brand.publish.why_${code}`);
  if (code && SAME_WHY[code]) return t(`zil_brand.publish.why_${SAME_WHY[code]}`);
  // a check that stopped passing on the way: opening the post shows which one
  if (code && code !== "invalid") return t("zil_brand.publish.why_checks");
  return t("zil_brand.publications.action_error");
}

/** Why a network didn't go, with its own words when it was the network or Metricool who said no. */
export const causeText = (
  t: TTranslate,
  { cause, detail, network }: { cause: string; detail: string; network?: string }
) =>
  // the worker opened the file and it isn't what it seemed: the same words as the check, with its name
  cause === "file_unreadable" || cause === "file_type"
    ? t(`zil_brand.publish.problem_${cause}`, { name: detail, network: networkName(network ?? "") })
    : [whyText(t, cause), (cause === "network" || cause === "metricool_rejected") && detail].filter(Boolean).join(" ");

/** What went wrong in the networks of an action, or "" when all went well. */
export const failuresText = (t: TTranslate, results: Record<string, TZilActionResult>) =>
  Object.entries(results)
    .filter(([, result]) => result.error)
    .map(([network, result]) => `${networkName(network)}: ${whyText(t, result.error)}`)
    .join(" ");

export const errorCode = (failure: unknown) => (failure as { code?: string } | undefined)?.code;

/** The user connected on each network; Facebook's is a page number, which says nothing to a person. */
export const handlesText = (handles: Record<string, string>) =>
  Object.entries(handles)
    .map(([network, handle]) =>
      network === "youtube" || /^\d+$/.test(handle) ? networkName(network) : `${networkName(network)} @${handle}`
    )
    .join(" · ");
