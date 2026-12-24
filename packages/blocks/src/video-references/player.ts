/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TVideoEmbed } from "@plane/utils";

export type TPlayerCommand = "play" | "pause" | "mute" | "unmute";
/** "blocked": the browser didn't let it start with sound; "failed": the network doesn't play it here. */
export type TPlayerNews = "ready" | "playing" | "paused" | "blocked" | "failed";

/** How the page talks to a network's player. The ones without this (Instagram, Facebook, Drive) are only played by hand. */
export type TRemote = {
  /** the player that starts by itself, goes round and leaves its own controls out */
  src: string;
  origin: string;
  /** what to say to it once it loaded, so it tells how it goes */
  greet: unknown[];
  say: (command: TPlayerCommand) => unknown;
  /** what one of its messages means here (null: nothing) */
  read: (data: Record<string, unknown>) => TPlayerNews | null;
};

const withParams = (src: string, params: Record<string, string>) => {
  const url = new URL(src);
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
  return url.toString();
};

const TIKTOK = { play: "play", pause: "pause", mute: "mute", unmute: "unMute" } as const;
const YOUTUBE = { play: "playVideo", pause: "pauseVideo", mute: "mute", unmute: "unMute" } as const;

/** The remote of a video's player; it starts muted unless `sound`. */
export function remoteOf(video: TVideoEmbed, sound: boolean): TRemote | null {
  if (video.provider === "tiktok")
    return {
      src: withParams(video.src, { autoplay: "1", loop: "1", controls: "0", description: "0", closed_caption: "0" }),
      origin: "https://www.tiktok.com",
      greet: [],
      say: (command) => ({ type: TIKTOK[command], value: undefined, "x-tiktok-player": true }),
      read: ({ type, value }) => {
        if (type === "onPlayerReady") return "ready";
        if (type === "onStateChange") return value === 1 ? "playing" : value === 2 ? "paused" : null;
        if (type !== "onPlayerError") return null;
        return (value as { errorCode?: number } | undefined)?.errorCode === 3002 ? "blocked" : "failed";
      },
    };
  if (video.provider === "youtube") {
    const id = new URL(video.src).pathname.split("/").at(-1) ?? "";
    return {
      src: withParams(video.src, {
        autoplay: "1",
        mute: sound ? "0" : "1",
        loop: "1",
        // it only goes round as a list of itself
        playlist: id,
        controls: "0",
        playsinline: "1",
        rel: "0",
        enablejsapi: "1",
      }),
      origin: "https://www.youtube-nocookie.com",
      greet: [JSON.stringify({ event: "listening", id: 1, channel: "widget" })],
      say: (command) => JSON.stringify({ event: "command", func: YOUTUBE[command], args: [] }),
      read: ({ event, info }) => {
        if (event === "onReady") return "ready";
        if (event === "onError") return "failed";
        const state = event === "onStateChange" ? info : (info as { playerState?: number } | undefined)?.playerState;
        return state === 1 ? "playing" : state === 2 ? "paused" : null;
      },
    };
  }
  if (video.provider === "vimeo")
    return {
      src: withParams(video.src, {
        autoplay: "1",
        muted: sound ? "0" : "1",
        loop: "1",
        controls: "0",
        playsinline: "1",
      }),
      origin: "https://player.vimeo.com",
      greet: ["play", "pause"].map((value) => JSON.stringify({ method: "addEventListener", value })),
      say: (command) =>
        JSON.stringify(
          command === "play" || command === "pause"
            ? { method: command }
            : { method: "setMuted", value: command === "mute" }
        ),
      read: ({ event }) =>
        event === "ready" ? "ready" : event === "play" ? "playing" : event === "pause" ? "paused" : null,
    };
  return null;
}

/** A message of a player as an object: some send it as text (null: not one of theirs). */
export function messageOf(data: unknown): Record<string, unknown> | null {
  try {
    const value: unknown = typeof data === "string" ? JSON.parse(data) : data;
    return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}
