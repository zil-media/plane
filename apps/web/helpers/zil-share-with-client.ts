/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TZilSharePreview, TZilShareResult } from "@plane/types";

/** Shares the post. */
export type TZilShare = () => Promise<TZilShareResult>;

/** Asks the person; on yes runs `share` (the dialog stays open meanwhile) and gives its result, null on no. */
type TZilShareConfirm = (preview: TZilSharePreview, share: TZilShare) => Promise<TZilShareResult | null>;

let confirmShare: TZilShareConfirm | null = null;

/** The dialog host registers how to ask the person; returns the way to unregister. */
export const registerZilShareConfirm = (confirm: TZilShareConfirm) => {
  confirmShare = confirm;
  return () => {
    if (confirmShare === confirm) confirmShare = null;
  };
};

/** "¿Compartir con el cliente?", from the post's button or its menu. */
export const confirmShareWithClient: TZilShareConfirm = async (preview, share) =>
  confirmShare ? confirmShare(preview, share) : null;
