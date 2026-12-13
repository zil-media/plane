/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { RichTextEditorWithRef } from "@plane/editor";
import type { TFileHandler } from "@plane/editor";
import { MAX_FILE_SIZE } from "@plane/constants";
import { getFileURL } from "@plane/utils";

type Props = {
  id: string;
  /** the brand's project: its images open through the portal's guarded asset endpoint */
  projectId?: string;
  /** another guarded asset endpoint (a tanda's, in "Mis tandas"), instead of the brand's */
  assetBase?: string;
  html: string;
};

/** The portal's own file handler: images open through the portal's guarded asset endpoint. */
function portalFileHandler(assetBase: string): TFileHandler {
  const getAssetSrc = async (path: string) => {
    if (!path) return "";
    if (path.startsWith("http")) return path;
    return getFileURL(`${assetBase}${path}/`) ?? "";
  };
  return {
    checkIfAssetExists: async () => true,
    assetsUploadStatus: {},
    getAssetDownloadSrc: getAssetSrc,
    getAssetSrc,
    upload: async () => "",
    delete: async () => {},
    cancel: () => {},
    restore: async () => {},
    duplicate: async (assetId: string) => assetId,
    validation: { maxFileSize: MAX_FILE_SIZE },
  };
}

// a web address written as is, up to a space or a sentence's closing punctuation
const BARE_URL = /https?:\/\/[^\s<>"]*[^\s<>".,;:!?)]/g;

/** The same HTML with every web address written as is (not already a link) made a link that opens
 * apart, as Ops' editor shows a link. */
export function linkify(html: string): string {
  if (typeof window === "undefined" || !/https?:\/\//.test(html)) return html;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const texts: Text[] = [];
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (!node.parentElement?.closest("a") && BARE_URL.test(node.data)) texts.push(node);
    BARE_URL.lastIndex = 0;
  }
  for (const node of texts) {
    const parts = doc.createDocumentFragment();
    let last = 0;
    for (const match of node.data.matchAll(BARE_URL)) {
      const at = match.index ?? 0;
      parts.append(node.data.slice(last, at));
      const link = doc.createElement("a");
      link.href = match[0];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = match[0];
      parts.append(link);
      last = at + match[0].length;
    }
    parts.append(node.data.slice(last));
    node.replaceWith(parts);
  }
  return doc.body.innerHTML;
}

/** A post's copy or a document, read-only, as the team wrote it in Ops; an address written as is
 * opens like a link. */
export function PortalContent(props: Props) {
  const { id, projectId, assetBase, html } = props;
  if (!html || html === "<p></p>") return null;
  return (
    <RichTextEditorWithRef
      id={id}
      editable={false}
      initialValue={linkify(html)}
      fileHandler={portalFileHandler(assetBase ?? `/api/public/portal/${projectId}/assets/`)}
      mentionHandler={{
        renderComponent: () => null,
        getMentionedEntityDetails: () => ({ display_name: "" }),
      }}
      disabledExtensions={[]}
      flaggedExtensions={[]}
      getEditorMetaData={() => ({ file_assets: [], user_mentions: [] })}
      extendedEditorProps={{}}
      containerClassName="p-0 border-none"
      editorClassName="overflow-hidden"
    />
  );
}
