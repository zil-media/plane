/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { useEffect, useState } from "react";
import {
  Bold,
  Italic,
  List,
  ListOrdered,
  MessageSquarePlus,
  Redo2,
  Strikethrough,
  Underline,
  Undo2,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
// plane imports
import type { EditorRefApi, TTextComments } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { Menu, MenuContent, MenuItem } from "@makeplane/propel/components/menu";
import {
  Toolbar,
  ToolbarButton,
  ToolbarGroup,
  ToolbarMenuTrigger,
  ToolbarSeparator,
  ToolbarToggle,
} from "@makeplane/propel/components/toolbar";
import { Tooltip, TooltipProvider } from "@makeplane/propel/components/tooltip";
// local imports
import { SCREEN_TITLE, SECTION_TITLES, VISUAL_TITLE } from "./script-document";

const STYLES = ["text", "h2", "h3"] as const;
const MARKS = [
  { key: "bold", icon: Bold },
  { key: "italic", icon: Italic },
  { key: "underline", icon: Underline },
  { key: "strikethrough", icon: Strikethrough },
] as const;
const LISTS = [
  { key: "bulleted-list", icon: List },
  { key: "numbered-list", icon: ListOrdered },
] as const;

/** What "Insertar" adds, with its title already in place. */
const INSERTS = [
  { key: "screen", html: `<h3>${SCREEN_TITLE}</h3><p></p>`, where: "block" },
  { key: "visual", html: `<h3>${VISUAL_TITLE}</h3><p></p>`, where: "block" },
  { key: "part", html: "<h2></h2><p></p>", where: "section" },
  { key: "questions", html: `<h2>${SECTION_TITLES.questions}</h2><ul><li><p></p></li></ul>`, where: "end" },
  { key: "copy", html: `<h2>${SECTION_TITLES.copy}</h2><p></p>`, where: "end" },
  { key: "references", html: `<h2>${SECTION_TITLES.references}</h2><p></p>`, where: "end" },
  { key: "production", html: `<h2>${SECTION_TITLES.production}</h2><p></p>`, where: "end" },
] as const;

type Props = {
  editorRef: RefObject<EditorRefApi | null>;
  comments: TTextComments;
  /** goes up when the editor is ready and on every change of the text or the selection */
  tick: number;
  canComment: boolean;
  onComment: () => void;
};

/** The document's toolbar: text style, format, lists, "Insertar" and "Comentar". */
export function ZilScriptToolbar({ editorRef, comments, tick, canComment, onComment }: Props) {
  const { t } = useTranslation();
  const [active, setActive] = useState<Record<string, boolean>>({});
  useEffect(() => {
    const editor = editorRef.current;
    if (!editor) return;
    setActive(
      Object.fromEntries(
        [...STYLES, ...MARKS.map((item) => item.key), ...LISTS.map((item) => item.key)].map((itemKey) => [
          itemKey,
          editor.isMenuItemActive({ itemKey }),
        ])
      )
    );
  }, [editorRef, tick]);

  const toggle = ({ key, icon: ItemIcon }: { key: (typeof MARKS | typeof LISTS)[number]["key"]; icon: LucideIcon }) => (
    <Tooltip key={key} label={t(`zil_scripts.toolbar.${key}`)}>
      <ToolbarToggle
        aria-label={t(`zil_scripts.toolbar.${key}`)}
        icon={<ItemIcon className="size-4" />}
        pressed={!!active[key]}
        onPressedChange={() => editorRef.current?.executeMenuItemCommand({ itemKey: key })}
      />
    </Tooltip>
  );
  const style = STYLES.find((item) => item !== "text" && active[item]) ?? "text";
  return (
    <TooltipProvider>
      <Toolbar size="md" elevation="flat" aria-label={t("zil_scripts.toolbar.label")}>
        <Tooltip label={t("zil_scripts.toolbar.undo")}>
          <ToolbarButton
            aria-label={t("zil_scripts.toolbar.undo")}
            icon={<Undo2 className="size-4" />}
            onClick={() => editorRef.current?.undo()}
          />
        </Tooltip>
        <Tooltip label={t("zil_scripts.toolbar.redo")}>
          <ToolbarButton
            aria-label={t("zil_scripts.toolbar.redo")}
            icon={<Redo2 className="size-4" />}
            onClick={() => editorRef.current?.redo()}
          />
        </Tooltip>
        <ToolbarSeparator />
        <Menu>
          <ToolbarMenuTrigger label={t(`zil_scripts.toolbar.style.${style}`)} />
          <MenuContent side="bottom" align="start">
            {STYLES.map((item) => (
              <MenuItem
                key={item}
                label={t(`zil_scripts.toolbar.style.${item}`)}
                selected={style === item}
                onClick={() => style !== item && editorRef.current?.executeMenuItemCommand({ itemKey: item })}
              />
            ))}
          </MenuContent>
        </Menu>
        <ToolbarSeparator />
        <ToolbarGroup>{MARKS.map(toggle)}</ToolbarGroup>
        <ToolbarSeparator />
        <ToolbarGroup>{LISTS.map(toggle)}</ToolbarGroup>
        <ToolbarSeparator />
        <Menu>
          <ToolbarMenuTrigger label={t("zil_scripts.toolbar.insert")} />
          <MenuContent side="bottom" align="start">
            {INSERTS.map((item) => (
              <MenuItem
                key={item.key}
                label={t(`zil_scripts.toolbar.insert_${item.key}`)}
                onClick={() => comments.insertBlocks(item.html, item.where)}
              />
            ))}
          </MenuContent>
        </Menu>
        <ToolbarSeparator />
        <ToolbarButton
          icon={<MessageSquarePlus className="size-4" />}
          label={t("zil_scripts.comments.add")}
          disabled={!canComment}
          onClick={onComment}
        />
      </Toolbar>
    </TooltipProvider>
  );
}
