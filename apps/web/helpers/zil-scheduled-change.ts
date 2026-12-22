/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssue } from "@plane/types";

/** What the person is about to do to work items that are scheduled in Metricool. */
export type TZilScheduledChange =
  | { kind: "delete" | "archive" | "state" }
  | { kind: "move"; date?: string; time?: string }
  // several at once, each to its own day
  | { kind: "move"; dates: Record<string, string> };

export type TZilScheduledAsk = {
  workspaceSlug: string;
  projectId: string;
  issueIds: string[];
  change: TZilScheduledChange;
};

/** Asks, and on yes takes it to Metricool. True once it is done there; false when nothing changed. */
type TZilScheduledConfirm = (ask: TZilScheduledAsk) => Promise<boolean>;

/** Thrown when the item stays as it was: the person said no, or Metricool didn't take it and the dialog
 * already said why. Whoever catches it closes and says nothing more. */
export class ZilStillScheduled extends Error {}

let confirmChange: TZilScheduledConfirm | null = null;

/** The dialog host registers how to ask the person; returns the way to unregister. */
export const registerZilScheduledConfirm = (confirm: TZilScheduledConfirm) => {
  confirmChange = confirm;
  return () => {
    if (confirmChange === confirm) confirmChange = null;
  };
};

/**
 * The work items an answer of the API protects, or null when it is about something else. The API is
 * who knows: every change goes to it as always, and only one it refuses for this asks the person.
 */
export function scheduledIssues(error: unknown, issueIds: string[]): string[] | null {
  const { code, issues } = (error ?? {}) as { code?: string | string[]; issues?: string[] };
  const first = Array.isArray(code) ? code[0] : code;
  if (first !== "publication_scheduled") return null;
  return issues ?? issueIds;
}

/** Runs `run`; if an item is scheduled, asks first, takes it to Metricool and runs it again. False when
 * the person said no or Metricool didn't take it: nothing changed. */
export async function changeScheduled(
  workspaceSlug: string,
  projectId: string,
  issueIds: string[],
  change: TZilScheduledChange,
  run: () => Promise<unknown>
): Promise<boolean> {
  try {
    await run();
    return true;
  } catch (error) {
    const held = scheduledIssues(error, issueIds);
    if (!held || !confirmChange) throw error;
    if (!(await confirmChange({ workspaceSlug, projectId, issueIds: held, change }))) return false;
    await run();
    return true;
  }
}

/** What an update means for something scheduled: another day or hour moves it, no day or another state
 * takes it out. */
export function changeOf(data: Partial<TIssue>): TZilScheduledChange {
  const moves = data.target_date || data.target_time;
  const clears = data.target_date === null || data.target_time === null;
  if (moves && !clears && !data.state_id)
    return { kind: "move", date: data.target_date ?? undefined, time: data.target_time?.slice(0, 5) };
  return { kind: "state" };
}
