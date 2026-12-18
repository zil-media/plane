/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";

export type TVideoEmbed = {
  provider: "instagram" | "tiktok" | "youtube" | "vimeo" | "drive" | "facebook";
  /** the player to load in an iframe */
  src: string;
  /** the link as it was written, to open it on the network */
  url: string;
  /** a reel/short/TikTok (9:16) or a regular video (16:9) */
  vertical: boolean;
  /** the cover image, when the network serves it to anyone */
  poster?: string;
  /** a public oEmbed endpoint whose `thumbnail_url` is the cover (TikTok, Vimeo) */
  oembed?: string;
};

const parse = (value: string): URL | null => {
  try {
    const url = new URL(value.trim());
    return url.protocol === "https:" || url.protocol === "http:" ? url : null;
  } catch {
    return null;
  }
};

/**
 * The player of a video link pasted as a reference (an Instagram reel or post, a TikTok, a YouTube video
 * or short, a Vimeo, a Drive file, a Facebook video), or null when the link is not one we can play here.
 * Short share links (vm.tiktok.com, fb.watch) can't be resolved from the browser and stay links.
 */
export function videoEmbedOf(value: string): TVideoEmbed | null {
  const url = parse(value);
  if (!url) return null;
  const host = url.hostname.replace(/^(www\.|m\.)/, "");
  const path = url.pathname.split("/").filter(Boolean);
  const written = value.trim();

  if (host === "instagram.com") {
    const at = path.findIndex((part) => ["reel", "reels", "p", "tv"].includes(part));
    const id = at >= 0 ? path[at + 1] : undefined;
    // a shortcode is 10+ letters and digits ("reels/audio/…" is a song's page, not a reel)
    if (!id || !/^[\w-]{8,}$/.test(id)) return null;
    const kind = path[at] === "p" ? "p" : "reel";
    return {
      provider: "instagram",
      src: `https://www.instagram.com/${kind}/${id}/embed/`,
      url: written,
      vertical: true,
      poster: `https://www.instagram.com/p/${id}/media/?size=l`,
    };
  }
  if (host === "tiktok.com") {
    const at = path.indexOf("video");
    const id = at >= 0 ? path[at + 1] : undefined;
    if (!id || !/^\d+$/.test(id)) return null;
    return {
      provider: "tiktok",
      src: `https://www.tiktok.com/player/v1/${id}?rel=0&description=1&music_info=0`,
      url: written,
      vertical: true,
      // TikTok's oEmbed no longer sends the cover: Ops' API reads it from the video page
      oembed: `${API_BASE_URL}/api/video-cover/?url=${encodeURIComponent(`https://www.tiktok.com${url.pathname}`)}`,
    };
  }
  if (host === "youtube.com" || host === "youtu.be") {
    let id: string | null | undefined;
    let vertical = false;
    if (host === "youtu.be") id = path[0];
    else if (path[0] === "watch") id = url.searchParams.get("v");
    else if (path[0] === "shorts" || path[0] === "embed" || path[0] === "live") {
      id = path[1];
      vertical = path[0] === "shorts";
    }
    if (!id || !/^[\w-]{6,}$/.test(id)) return null;
    return {
      provider: "youtube",
      src: `https://www.youtube-nocookie.com/embed/${id}`,
      url: written,
      vertical,
      poster: `https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
    };
  }
  if (host === "vimeo.com") {
    const at = path.findIndex((part) => /^\d+$/.test(part));
    if (at < 0) return null;
    const id = path[at];
    // an unlisted video plays only with its private hash: vimeo.com/123/abc123 or ?h=abc123
    const hash = url.searchParams.get("h") ?? (/^[0-9a-f]{6,}$/.test(path[at + 1] ?? "") ? path[at + 1] : null);
    return {
      provider: "vimeo",
      src: `https://player.vimeo.com/video/${id}${hash ? `?h=${hash}` : ""}`,
      url: written,
      vertical: false,
      oembed: `https://vimeo.com/api/oembed.json?url=${encodeURIComponent(`https://vimeo.com/${id}`)}&width=640`,
    };
  }
  if (host === "drive.google.com") {
    const at = path.indexOf("d");
    const id = path[0] === "file" && at >= 0 ? path[at + 1] : url.searchParams.get("id");
    if (!id || !/^[\w-]+$/.test(id)) return null;
    return {
      provider: "drive",
      src: `https://drive.google.com/file/d/${id}/preview`,
      url: written,
      vertical: false,
      poster: `https://drive.google.com/thumbnail?id=${id}&sz=w640`,
    };
  }
  if (host === "facebook.com" && (path.includes("reel") || path.includes("videos") || path[0] === "watch")) {
    const href = encodeURIComponent(written);
    const vertical = path.includes("reel");
    return {
      provider: "facebook",
      src: `https://www.facebook.com/plugins/video.php?href=${href}&show_text=false`,
      url: written,
      vertical,
    };
  }
  return null;
}
