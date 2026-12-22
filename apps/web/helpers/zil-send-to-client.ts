/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TZilSendPreview, TZilSendResult } from "@plane/types";
// helpers
import { changeScheduled } from "@/helpers/zil-scheduled-change";
// services
import { ZilBrandService } from "@/services/zil-brand.service";

const zilBrandService = new ZilBrandService();

/** The brand state that means "waiting for the client" (the same name the API uses). */
const ZIL_REVIEW_STATE = "aprobación cliente";

/** True for the brand state that means "waiting for the client". */
export const isZilReviewState = (stateName: string | undefined) =>
  (stateName ?? "").trim().toLowerCase() === ZIL_REVIEW_STATE;

export type TZilSendPrompt = { issueId: string; preview: TZilSendPreview };

/** Sends it; null when it is scheduled in Metricool and the person chose to leave it there. */
export type TZilSend = () => Promise<TZilSendResult | null>;

/** Asks the person; on yes runs `send` (the dialog stays open meanwhile) and gives its result, null on no. */
type TZilSendConfirm = (prompt: TZilSendPrompt, send: TZilSend) => Promise<TZilSendResult | null>;

let confirmSend: TZilSendConfirm | null = null;

/** The dialog host registers how to ask the person; returns the way to unregister. */
export const registerZilSendConfirm = (confirm: TZilSendConfirm) => {
  confirmSend = confirm;
  return () => {
    if (confirmSend === confirm) confirmSend = null;
  };
};

export type TZilSendOutcome =
  | { action: "proceed" }
  | { action: "cancelled" }
  | { action: "sent"; sent: TZilSendResult };

/**
 * A work item is about to move to `stateName`. In a brand's project, moving a post into "Aprobación
 * cliente" publishes it to the client (the team kept forgetting to), so the person confirms first:
 * - "proceed": nothing special (another state, not a brand, portal off, or already published);
 * - "cancelled": the person said no, change nothing;
 * - "sent": the server already moved the post, added "Visible al cliente" and published it.
 * An API failure is thrown, so the state never changes behind a failed send.
 */
export async function confirmSendToClient(
  workspaceSlug: string,
  projectId: string,
  issueId: string,
  stateName: string | undefined
): Promise<TZilSendOutcome> {
  if (!isZilReviewState(stateName) || !confirmSend) return { action: "proceed" };
  const preview = await zilBrandService.getSendPreview(workspaceSlug, projectId, issueId);
  if (!preview?.required) return { action: "proceed" };
  const sent = await confirmSend({ issueId, preview }, async () => {
    let result: TZilSendResult | null = null;
    // one already scheduled asks first, and is taken out of Metricool before it goes back to the client
    await changeScheduled(workspaceSlug, projectId, [issueId], { kind: "state" }, async () => {
      result = await zilBrandService.sendToClient(workspaceSlug, projectId, issueId);
    });
    return result;
  });
  return sent ? { action: "sent", sent } : { action: "cancelled" };
}
