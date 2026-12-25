/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// editors
export {
  CollaborativeDocumentEditorWithRef,
  DocumentEditorWithRef,
  LiteTextEditorWithRef,
  RichTextEditorWithRef,
} from "@/components/editors";

// constants
export * from "@/constants/common";

// helpers
export * from "@/helpers/common";
export { readTitle, SCRIPT_TITLES, scriptDocument, scriptReader } from "@/helpers/script-document";
export * from "@/helpers/yjs-utils";

export { CORE_EXTENSIONS } from "@/constants/extension";
export { ADDITIONAL_EXTENSIONS } from "@/constants/extensions";

// types
export * from "@/types";

// additional exports
export { createTextComments, samePassage } from "@/extensions/text-comments";
export type { TPassage, TTextCaret, TTextComments } from "@/extensions/text-comments";
export { TrailingNode } from "@/extensions/trailing-node";
