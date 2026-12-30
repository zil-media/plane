/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { getAssetIdFromUrl, getFileMetaDataForUpload } from "./helper";

const PNG_SIGNATURE = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0x0d, 0x49, 0x48, 0x44, 0x52,
]);

const CFB_SIGNATURE = new Uint8Array([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1, ...Array<number>(504).fill(0)]);
const AVI_SIGNATURE = new TextEncoder().encode("RIFF\0\0\0\0AVI LIST");
// ASF header object followed by a stream properties object of the video media type
const ASF_SIGNATURE = Uint8Array.from(
  (
    "3026b2758e66cf11a6d900aa0062ce6c1e00000000000000000000000102" +
    "9107dcb7b7a9cf118ee600c00c2053654e00000000000000" +
    "c0ef19bc4d5bcf11a8fd00805f5c442b" +
    "00".repeat(64)
  ).match(/../g) ?? [],
  (hex) => parseInt(hex, 16)
);

const isoMedia = (brand: string) => new TextEncoder().encode(`\0\0\0\x14ftyp${brand}\0\0\0\0${brand}`);
const OPUS_SIGNATURE = new TextEncoder().encode(`OggS${"\0".repeat(24)}OpusHead`);
const APNG_SIGNATURE = new Uint8Array([
  ...PNG_SIGNATURE,
  ...Array<number>(17).fill(0),
  // acTL chunk: the image is animated
  0,
  0,
  0,
  8,
  0x61,
  0x63,
  0x54,
  0x4c,
  ...Array<number>(12).fill(0),
]);
// little-endian header pointing to an (empty) directory at the end of the file, past the first 4KB
const TIFF_WITH_DIRECTORY_AT_END = new Uint8Array(9006);
TIFF_WITH_DIRECTORY_AT_END.set([0x49, 0x49, 0x2a, 0x00, 0x28, 0x23, 0x00, 0x00]);

describe("getFileMetaDataForUpload", () => {
  it.each([
    ["sample.txt", "plain text\n", "text/plain"],
    ["data.csv", "id,name\n1,Plane\n", "text/csv"],
    ["config.json", '{"key": "value"}', "application/json"],
    ["notes.md", "# Title\n\n- item", "text/markdown"],
    ["NOTES.MARKDOWN", "# Title", "text/markdown"],
    ["README", "Project readme\n", "text/plain"],
    ["empty.txt", "", "text/plain"],
    ["logo.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>', "image/svg+xml"],
    ["feed.xml", "<feed/>", "text/xml"],
    ["styles.css", "a { color: red; }", "text/css"],
    ["script.js", "const a = 1;", "text/javascript"],
    ["dump.sql", "select 1;", "application/x-sql"],
    ["scene.gltf", '{"asset": {"version": "2.0"}}', "model/gltf+json"],
    ["model.obj", "v 0.0 0.0 0.0\n", "application/octet-stream"],
    ["unicode.txt", "héllo wörld ✓", "text/plain"],
  ])("detects %s as %s from its extension when the content is text", async (name, content, expected) => {
    const file = new File([content], name, { type: "" });
    expect(await getFileMetaDataForUpload(file)).toEqual({ name, size: file.size, type: expected });
  });

  it("detects text that is not UTF-8, such as a Windows-1252 CSV", async () => {
    const file = new File([new Uint8Array([0x63, 0x61, 0x66, 0xe9, 0x2c, 0x31, 0x0d, 0x0a])], "export.csv", {
      type: "",
    });
    expect((await getFileMetaDataForUpload(file)).type).toBe("text/csv");
  });

  it("prefers the content signature over the extension", async () => {
    const file = new File([PNG_SIGNATURE], "image.txt", { type: "text/plain" });
    expect((await getFileMetaDataForUpload(file)).type).toBe("image/png");
  });

  it.each([
    ["brief.doc", CFB_SIGNATURE, "application/msword"],
    ["BUDGET.XLS", CFB_SIGNATURE, "application/vnd.ms-excel"],
    ["deck.ppt", CFB_SIGNATURE, "application/vnd.ms-powerpoint"],
    ["diagram.vsd", CFB_SIGNATURE, "application/vnd.visio"],
    ["clip.avi", AVI_SIGNATURE, "video/x-msvideo"],
    ["clip.wmv", ASF_SIGNATURE, "video/x-ms-wmv"],
    ["animated.png", APNG_SIGNATURE, "image/png"],
    ["clip.m4v", isoMedia("M4V "), "video/mp4"],
    ["clip.mp4", isoMedia("M4V "), "video/mp4"],
    ["voice.m4a", isoMedia("F4A "), "audio/x-m4a"],
    ["voice.opus", OPUS_SIGNATURE, "audio/ogg"],
    ["voice.ogg", OPUS_SIGNATURE, "audio/ogg"],
  ])("reports %s under the MIME type the API accepts", async (name, bytes, expected) => {
    const file = new File([bytes], name, { type: "" });
    expect((await getFileMetaDataForUpload(file)).type).toBe(expected);
  });

  it("detects a TIFF whose directory is past the first 4KB", async () => {
    const file = new File([TIFF_WITH_DIRECTORY_AT_END], "scan.tif", { type: "" });
    expect((await getFileMetaDataForUpload(file)).type).toBe("image/tiff");
  });

  it("keeps the detected type of a container whose extension is not a known format", async () => {
    const file = new File([CFB_SIGNATURE], "setup.msi", { type: "" });
    expect((await getFileMetaDataForUpload(file)).type).toBe("application/x-cfb");
  });

  it.each([
    ["binary.txt", new Uint8Array([0x48, 0x00, 0x49, 0x00])],
    ["control-bytes.csv", new Uint8Array([0x41, 0x01, 0x02, 0x41])],
  ])("does not trust a text extension on binary content (%s)", async (name, bytes) => {
    const file = new File([bytes], name, { type: "text/plain" });
    expect((await getFileMetaDataForUpload(file)).type).toBe("");
  });

  it.each(["page.html", "notes.constructor", "notes.__proto__"])(
    "does not map text content with an unlisted extension (%s)",
    async (name) => {
      const file = new File(["plain text"], name, { type: "text/plain" });
      expect((await getFileMetaDataForUpload(file)).type).toBe("");
    }
  );
});

describe("getAssetIdFromUrl", () => {
  it.each([
    ["https://cdn.plane.so/ws-id/abc-image.png", "abc-image.png"],
    ["https://cdn.plane.so/ws-id/image.png?id=5614&token=xyz", "image.png"],
    ["https://cdn.plane.so/ws-id/10315?size=medium", "10315"],
    ["https://cdn.plane.so/ws-id/thumb.png#frag", "thumb.png"],
    ["https://cdn.plane.so/ws-id/image.png/?id=5614", "image.png"],
    ["asset-uuid", "asset-uuid"],
  ])("extracts asset id from %j", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });

  // the key is placed in an API path, so it must always be a single, plain path segment
  it.each([
    ["https://cdn.plane.so/ws-id/..", ""],
    ["https://cdn.plane.so/ws-id/%2e%2e/", ""],
    ["https://cdn.plane.so/ws-id/a%2Fb", ""],
    ["https://cdn.plane.so/ws-id/a%5cb", ""],
    ["https://cdn.plane.so/ws-id/a\\b", "b"],
    ["https://cdn.plane.so/ws-id/a\tb.png", "ab.png"],
    ["custom://cdn.plane.so/ws-id/a\\b", ""],
    ["https://", ""],
  ])("keeps the key of %j to a single path segment", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });
});
