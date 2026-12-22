/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { formatLocalizedDate } from "@plane/utils";
import type { TZilPublication } from "@/services/zil-publications.service";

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

export const kindKey = (kind: string) => `zil_brand.publications.kind_${KINDS.has(kind) ? kind.toLowerCase() : "post"}`;

/** The first line of the text that says something. */
export const firstLine = (post: Pick<TZilPublication, "text">) =>
  post.text
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean) ?? "";
