/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { videoEmbedOf } from "./video-embed";

describe("videoEmbedOf", () => {
  it.each([
    [
      "https://www.instagram.com/reel/C0q2Ty3Lq8b/?igsh=abc123",
      "https://www.instagram.com/reel/C0q2Ty3Lq8b/embed/",
      true,
    ],
    ["https://instagram.com/reels/C0q2Ty3Lq8b", "https://www.instagram.com/reel/C0q2Ty3Lq8b/embed/", true],
    ["https://www.instagram.com/misiones.pisos/p/DAbc-12_x/", "https://www.instagram.com/p/DAbc-12_x/embed/", true],
    [
      "https://www.tiktok.com/@scout2015/video/6718335390845095173?is_from_webapp=1",
      "https://www.tiktok.com/player/v1/6718335390845095173?rel=0&description=1&music_info=0",
      true,
    ],
    ["https://www.youtube.com/watch?v=jNQXAC9IVRw&t=10s", "https://www.youtube-nocookie.com/embed/jNQXAC9IVRw", false],
    ["https://youtu.be/jNQXAC9IVRw?si=x", "https://www.youtube-nocookie.com/embed/jNQXAC9IVRw", false],
    ["https://m.youtube.com/shorts/jNQXAC9IVRw", "https://www.youtube-nocookie.com/embed/jNQXAC9IVRw", true],
    ["https://vimeo.com/76979871", "https://player.vimeo.com/video/76979871", false],
    ["https://vimeo.com/76979871/3f4a9c2b1e", "https://player.vimeo.com/video/76979871?h=3f4a9c2b1e", false],
    ["https://vimeo.com/channels/staffpicks/76979871", "https://player.vimeo.com/video/76979871", false],
    [
      "https://drive.google.com/file/d/1AbC-dEf_123/view?usp=sharing",
      "https://drive.google.com/file/d/1AbC-dEf_123/preview",
      false,
    ],
    [
      "https://www.facebook.com/reel/123456789",
      "https://www.facebook.com/plugins/video.php?href=https%3A%2F%2Fwww.facebook.com%2Freel%2F123456789&show_text=false",
      true,
    ],
  ])("plays %s", (link, src, vertical) => {
    expect(videoEmbedOf(link)).toMatchObject({ src, vertical, url: link });
  });

  it.each([
    "el de Nike, segundo 3",
    "https://vm.tiktok.com/ZMhvqjqjB/",
    "https://www.instagram.com/misiones.pisos/",
    "https://www.instagram.com/reels/audio/123456789012345/",
    "https://www.instagram.com/p/",
    "https://drive.google.com/drive/folders/1AbC-dEf_123",
    "https://www.tiktok.com/@scout2015/photo/7123456789012345678",
    "https://www.youtube.com/@canal",
    "https://misionespisos.com.ar/porcelanato",
    "javascript:alert(1)",
    "",
  ])("leaves %s as text or a link", (line) => {
    expect(videoEmbedOf(line)).toBeNull();
  });
});
