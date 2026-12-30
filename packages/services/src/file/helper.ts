/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// external imports
import { fileTypeFromBlob, fileTypeFromBuffer } from "file-type";
// plane imports
import type { TFileMetaDataLite, TFileSignedURLResponse } from "@plane/types";
import { DANGEROUS_EXTENSIONS } from "@plane/constants";

/**
 * @description Filename validation - checks for double extensions and dangerous patterns
 * @param {string} filename
 * @returns {string | null} Error message if invalid, null if valid
 */
const validateFilename = (filename: string): string | null => {
  if (!filename || filename.trim().length === 0) {
    return "Filename cannot be empty";
  }

  // Check for dot files (e.g., .htaccess, .env)
  if (filename.startsWith(".")) {
    return "Hidden files (starting with dot) are not allowed";
  }

  // Check for path separators
  if (filename.includes("/") || filename.includes("\\")) {
    return "Filename cannot contain path separators";
  }

  const parts = filename.split(".");

  // Check for double extensions with dangerous patterns
  if (parts.length >= 3) {
    const secondLastExt = parts[parts.length - 2]?.toLowerCase() || "";
    if (DANGEROUS_EXTENSIONS.includes(secondLastExt)) {
      return "File has suspicious double extension";
    }
  }

  // Check if the actual extension is dangerous
  const extension = parts[parts.length - 1]?.toLowerCase() || "";
  if (DANGEROUS_EXTENSIONS.includes(extension)) {
    return `File extension '${extension}' is not allowed`;
  }

  return null;
};

/**
 * @description from the provided signed URL response, generate a payload to be used to upload the file
 * @param {TFileSignedURLResponse} signedURLResponse
 * @param {File} file
 * @returns {FormData} file upload request payload
 */
export const generateFileUploadPayload = (signedURLResponse: TFileSignedURLResponse, file: File): FormData => {
  const formData = new FormData();
  Object.entries(signedURLResponse.upload_data.fields).forEach(([key, value]) => formData.append(key, value));
  formData.append("file", file);
  return formData;
};

/**
 * @description Lowercased extension of a filename, or empty string when it has none
 * @param {string} filename
 * @returns {string}
 */
const getFileExtension = (filename: string): string => {
  const parts = filename.split(".");
  return parts.length > 1 ? (parts.pop()?.toLowerCase() ?? "") : "";
};

/**
 * @description Detect MIME type from file signature using file-type library
 * @param {File} file
 * @returns {Promise<string>} detected MIME type or empty string if unknown
 */
const detectMimeTypeFromSignature = async (file: File): Promise<string> => {
  try {
    // Read first 4KB which is usually sufficient for most file type detection
    const chunk = file.slice(0, 4096);
    const buffer = await chunk.arrayBuffer();
    const uint8Array = new Uint8Array(buffer);

    const fileType = await fileTypeFromBuffer(uint8Array);
    return fileType?.mime || "";
  } catch (_error) {
    return "";
  }
};

/**
 * @description Detect MIME type reading past the first 4KB, for formats that keep what identifies them further in
 * (a TIFF usually has its directory at the end). Reads the file in slices, never whole into memory
 * @param {File} file
 * @returns {Promise<string>} detected MIME type or empty string if unknown
 */
const detectMimeTypeFromWholeFile = async (file: File): Promise<string> => {
  try {
    return (await fileTypeFromBlob(file))?.mime ?? "";
  } catch {
    return "";
  }
};

const ASF_MIME_TYPES_BY_EXTENSION = new Map<string, string>([["wmv", "video/x-ms-wmv"]]);

/**
 * Signatures that file-type reports under a container or alternative name the API does not list,
 * mapped by extension to the MIME type the API accepts for that format (ATTACHMENT_MIME_TYPES)
 */
const API_MIME_TYPES_BY_SIGNATURE = new Map<string, Map<string, string>>([
  [
    "application/x-cfb",
    new Map([
      ["doc", "application/msword"],
      ["xls", "application/vnd.ms-excel"],
      ["ppt", "application/vnd.ms-powerpoint"],
      ["vsd", "application/vnd.visio"],
    ]),
  ],
  ["video/vnd.avi", new Map([["avi", "video/x-msvideo"]])],
  ["video/x-ms-asf", ASF_MIME_TYPES_BY_EXTENSION],
  ["application/vnd.ms-asf", ASF_MIME_TYPES_BY_EXTENSION],
  [
    "image/apng",
    new Map([
      ["png", "image/png"],
      ["apng", "image/png"],
    ]),
  ],
  [
    "video/x-m4v",
    new Map([
      ["m4v", "video/mp4"],
      ["mp4", "video/mp4"],
    ]),
  ],
  ["audio/mp4", new Map([["m4a", "audio/x-m4a"]])],
  [
    "audio/ogg; codecs=opus",
    new Map([
      ["opus", "audio/ogg"],
      ["ogg", "audio/ogg"],
    ]),
  ],
]);

/**
 * @description Name a detected type the way the API does
 * @param {string} signatureType
 * @param {File} file
 * @returns {string}
 */
const toApiMimeType = (signatureType: string, file: File): string =>
  API_MIME_TYPES_BY_SIGNATURE.get(signatureType)?.get(getFileExtension(file.name)) ?? signatureType;

const TEXT_MIME_TYPES_BY_EXTENSION = new Map<string, string>([
  ["txt", "text/plain"],
  ["csv", "text/csv"],
  ["json", "application/json"],
  ["md", "text/markdown"],
  ["markdown", "text/markdown"],
  ["svg", "image/svg+xml"],
  ["xml", "text/xml"],
  ["css", "text/css"],
  ["js", "text/javascript"],
  ["sql", "application/x-sql"],
  ["gltf", "model/gltf+json"],
  ["obj", "application/octet-stream"],
]);

const TEXT_CONTROL_BYTES = new Set([0x09, 0x0a, 0x0c, 0x0d]);

/**
 * @description Check whether the start of a file is text: no control bytes other than tab, line breaks and form feed
 * @param {File} file
 * @returns {Promise<boolean>}
 */
const isPlainTextContent = async (file: File): Promise<boolean> => {
  try {
    const bytes = new Uint8Array(await file.slice(0, 4096).arrayBuffer());
    return bytes.every((byte) => (byte >= 0x20 && byte !== 0x7f) || TEXT_CONTROL_BYTES.has(byte));
  } catch {
    return false;
  }
};

/**
 * @description Text formats have no file signature, so map them by extension once the content is confirmed to be text
 * @param {File} file
 * @returns {Promise<string>} MIME type, or empty string when the file is not a recognised text file
 */
const detectTextMimeType = async (file: File): Promise<string> => {
  const extension = getFileExtension(file.name);
  const mimeType = extension ? (TEXT_MIME_TYPES_BY_EXTENSION.get(extension) ?? "") : "text/plain";
  if (!mimeType) return "";
  return (await isPlainTextContent(file)) ? mimeType : "";
};

/**
 * @description Validate and detect the MIME type of a file using signature detection, then text detection,
 * then signature detection over the whole file
 * Also performs basic security checks on filename
 * @param {File} file
 * @returns {Promise<string>} validated and detected MIME type
 */
const validateAndDetectFileType = async (file: File): Promise<string> => {
  // Basic filename validation
  const filenameError = validateFilename(file.name);
  if (filenameError) {
    console.warn(`File validation warning: ${filenameError}`);
  }

  try {
    const signatureType = await detectMimeTypeFromSignature(file);
    if (signatureType) return toApiMimeType(signatureType, file);
  } catch (_error) {
    console.warn("Error detecting file type from signature:", _error);
  }

  const textType = await detectTextMimeType(file);
  if (textType) return textType;

  return toApiMimeType(await detectMimeTypeFromWholeFile(file), file);
};

/**
 * @description returns the necessary file meta data to upload a file
 * @param {File} file
 * @returns {Promise<TFileMetaDataLite>} payload with file info
 */
export const getFileMetaDataForUpload = async (file: File): Promise<TFileMetaDataLite> => {
  const fileType = await validateAndDetectFileType(file);
  return {
    name: file.name,
    size: file.size,
    type: fileType,
  };
};

/**
 * @description this function returns the assetId from the asset source
 * @param {string} src
 * @returns {string} assetId
 */
export const getAssetIdFromUrl = (src: string): string => {
  let url: URL;
  try {
    // read the key from a path normalised the way the browser normalises a request URL: query string
    // and hash dropped, dot segments and backslashes resolved (the base lets a relative source parse)
    url = new URL(src, "http://localhost");
  } catch {
    return "";
  }
  // paths of other schemes are not normalised that way
  if (!/^https?:$/.test(url.protocol)) return "";
  // drop a trailing slash (legacy URLs end in /<key>/) and keep the last path segment
  const assetUrl = url.pathname.replace(/\/$/, "").split("/").pop() ?? "";
  // the key is placed in an API path, so it must not carry an encoded path separator
  if (/%2f|%5c/i.test(assetUrl)) return "";
  return assetUrl;
};
