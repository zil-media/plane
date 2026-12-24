/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { videoEmbedOf } from "@plane/utils";
import { messageOf, remoteOf } from "./player";

const video = (link: string) => videoEmbedOf(link)!;
const TIKTOK = video("https://www.tiktok.com/@lakaut/video/7301234567890123456");
const YOUTUBE = video("https://www.youtube.com/shorts/aqz-KE-bpKQ");
const VIMEO = video("https://vimeo.com/76979871/abc123");

describe("the remote of a player", () => {
  it("starts by itself, and muted unless they turned the sound on", () => {
    expect(new URL(remoteOf(TIKTOK, false)!.src).searchParams.get("autoplay")).toBe("1");
    const muted = new URL(remoteOf(YOUTUBE, false)!.src).searchParams;
    expect([muted.get("autoplay"), muted.get("mute"), muted.get("playlist")]).toEqual(["1", "1", "aqz-KE-bpKQ"]);
    expect(new URL(remoteOf(YOUTUBE, true)!.src).searchParams.get("mute")).toBe("0");
    // an unlisted one keeps its private hash
    expect(new URL(remoteOf(VIMEO, false)!.src).searchParams.get("h")).toBe("abc123");
  });

  it("speaks each network's language", () => {
    expect(remoteOf(TIKTOK, false)!.say("unmute")).toMatchObject({ type: "unMute", "x-tiktok-player": true });
    expect(JSON.parse(remoteOf(YOUTUBE, false)!.say("pause") as string)).toMatchObject({ func: "pauseVideo" });
    expect(JSON.parse(remoteOf(VIMEO, false)!.say("mute") as string)).toEqual({ method: "setMuted", value: true });
  });

  it("hears how it goes", () => {
    const tiktok = remoteOf(TIKTOK, true)!;
    expect(tiktok.read({ type: "onStateChange", value: 2 })).toBe("paused");
    expect(tiktok.read({ type: "onPlayerError", value: { errorCode: 3002 } })).toBe("blocked");
    expect(tiktok.read({ type: "onPlayerError", value: { errorCode: 1001 } })).toBe("failed");
    expect(tiktok.read({ type: "onCurrentTime", value: { currentTime: 1 } })).toBeNull();
    const youtube = remoteOf(YOUTUBE, true)!;
    expect(youtube.read(messageOf('{"event":"infoDelivery","info":{"playerState":1}}')!)).toBe("playing");
    expect(youtube.read(messageOf('{"event":"infoDelivery","info":{"currentTime":3}}')!)).toBeNull();
    expect(messageOf("not theirs")).toBeNull();
  });

  it("has none for the networks that only play by hand", () => {
    expect(remoteOf(video("https://www.instagram.com/reel/C1a2b3c4d5e/"), false)).toBeNull();
    expect(remoteOf(video("https://drive.google.com/file/d/1AbC/view"), false)).toBeNull();
  });
});
