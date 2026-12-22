/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// hooks
import { getValueFromLocalStorage, setValueIntoLocalStorage } from "@/hooks/use-local-storage";

/**
 * An import someone hasn't finished, kept in their browser until its tab is created: closing the
 * dialog, reloading, a session that expired or a failed save never cost them the document.
 */
export type TZilImportDraft = {
  text: string;
  /** the import it was sent as: Ops keeps what came out of it */
  importId: string | null;
  /** the tab's name as the person left it (null: the one the document suggests) */
  title: string | null;
  /** the scripts they took out of the preview */
  removed: number[];
  /** the dialog was open: it opens again after a reload */
  open: boolean;
};

export const EMPTY_DRAFT: TZilImportDraft = { text: "", importId: null, title: null, removed: [], open: false };

const keyOf = (userId: string | undefined, projectId: string) => `zil_script_import:${userId}:${projectId}`;

export function readImportDraft(userId: string | undefined, projectId: string): TZilImportDraft {
  return { ...EMPTY_DRAFT, ...getValueFromLocalStorage(keyOf(userId, projectId), null) };
}

export function saveImportDraft(userId: string | undefined, projectId: string, draft: TZilImportDraft) {
  if (draft.text.trim() || draft.importId) setValueIntoLocalStorage(keyOf(userId, projectId), draft);
  else window.localStorage.removeItem(keyOf(userId, projectId));
}
