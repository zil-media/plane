/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
// plane imports
import type { TVideoEmbed } from "@plane/utils";

/** How each network is called. */
export const PROVIDER_NAME: Record<TVideoEmbed["provider"], string> = {
  instagram: "Instagram",
  tiktok: "TikTok",
  youtube: "YouTube",
  vimeo: "Vimeo",
  drive: "Google Drive",
  facebook: "Facebook",
};

/** A video as the team listed it: the line it was written in is what its reaction is kept by. */
export type TReference = TVideoEmbed & { line: string };

export type TVideoReaction = "fire" | "like" | "laugh" | "wow" | "doubt" | "dislike";

/** The reactions, in the order they're offered: the emoji and what it means. */
export const VIDEO_REACTIONS: { key: TVideoReaction; emoji: string }[] = [
  { key: "fire", emoji: "🔥" },
  { key: "like", emoji: "👍" },
  { key: "laugh", emoji: "😂" },
  { key: "wow", emoji: "😮" },
  { key: "doubt", emoji: "🤔" },
  { key: "dislike", emoji: "👎" },
];

export const EMOJI = Object.fromEntries(VIDEO_REACTIONS.map((item) => [item.key, item.emoji])) as Record<
  TVideoReaction,
  string
>;

/** Whether the person asked for less motion. */
export const stillness = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The cover of a video: the one the network serves directly, or its oEmbed thumbnail (TikTok's from Ops' API). */
export function usePoster(video: TVideoEmbed) {
  const [poster, setPoster] = useState(video.poster);
  useEffect(() => {
    setPoster(video.poster);
    if (video.poster || !video.oembed) return;
    const controller = new AbortController();
    const oembed = video.oembed;
    const load = async () => {
      try {
        // Ops' own cover endpoint needs the session; the networks' oEmbed must not get it
        const own = oembed.includes("/api/video-cover/");
        const response = await fetch(oembed, {
          signal: controller.signal,
          credentials: own ? "include" : "omit",
        });
        if (!response.ok) return;
        const data = (await response.json()) as { thumbnail_url?: string };
        if (data.thumbnail_url) setPoster(data.thumbnail_url);
      } catch {
        // left the page, or the network refused: the card shows the network's name instead
      }
    };
    void load();
    return () => controller.abort();
  }, [video.poster, video.oembed]);
  return poster;
}
