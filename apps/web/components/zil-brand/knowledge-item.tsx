/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { MoreHorizontalOutline } from "@makeplane/propel/icons";
import { cn, renderFormattedDate } from "@plane/utils";
import type { TZilKnowledge, TZilKnowledgeBefore } from "@/services/zil-brand.service";

/** What a person can do with a fact; a retired one can only come back. */
export type TKnowledgeAction = "correct" | "replace" | "retire" | "restore";

const LONG_QUOTE = 200;

/** The day of a date ("2026-12-23") or of a moment, which is the person's day and not UTC's. */
export const dayOf = (date: string | null) =>
  renderFormattedDate(date && date.length > 10 ? new Date(date) : date, "MMM d, yyyy");

const joined = (parts: (string | null | undefined | false)[]) => parts.filter(Boolean).join(" · ");

/** The words as they were said; a long message shows its start and the rest on demand. */
function Quote({ children }: { children: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const long = children.length > LONG_QUOTE;
  return (
    <div>
      <p className={cn("text-13 break-words whitespace-pre-line text-secondary", long && !open && "line-clamp-3")}>
        “{children}”
      </p>
      {long && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="text-12 text-tertiary hover:text-primary"
        >
          {t(open ? "zil_brand.knowledge.less" : "zil_brand.knowledge.more")}
        </button>
      )}
    </div>
  );
}

/** Who said it, when and where, under their words. */
function Origin({ fact }: { fact: TZilKnowledge }) {
  const { t } = useTranslation();
  const who =
    fact.side === "team"
      ? fact.said_by || fact.author.name
      : fact.said_by
        ? t("zil_brand.knowledge.said_by_client", { name: fact.said_by })
        : t("zil_scripts.comments.client");
  // what someone on the team wrote down is from the day they did
  const date = dayOf(fact.said_on ?? (fact.side === "team" ? fact.created_at : null));
  const line = joined([who, date]);
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      {fact.quote && <Quote>{fact.quote}</Quote>}
      <p className="text-12 break-words text-tertiary">
        {line}
        {fact.source_label && line && " · "}
        {fact.source_label &&
          (fact.source_path ? (
            <Link href={fact.source_path} className="underline underline-offset-2 hover:text-primary">
              {fact.source_label}
            </Link>
          ) : (
            fact.source_label
          ))}
      </p>
    </div>
  );
}

/** How the fact read before, each time it was replaced. */
function Before({ before }: { before: TZilKnowledgeBefore }) {
  const { t } = useTranslation();
  return (
    <li className="flex flex-col gap-0.5">
      <p className="text-13 break-words text-primary">{before.text}</p>
      {before.quote && <Quote>{before.quote}</Quote>}
      <p className="text-12 break-words text-tertiary">
        {joined([before.said_by, dayOf(before.said_on), before.source_label])}
      </p>
      <p className="text-12 break-words text-tertiary">
        {joined([
          before.ended_at && t("zil_brand.knowledge.changed_on", { date: dayOf(before.ended_at) ?? "" }),
          before.ended_by,
          before.ended_reason,
        ])}
      </p>
    </li>
  );
}

type Props = {
  fact: TZilKnowledge;
  canEdit: boolean;
  onAction: (action: TKnowledgeAction, fact: TZilKnowledge) => void;
};

/**
 * One fact: what to know, in plain words, and beside it (under it on a phone) what backs it. What it
 * replaced opens on demand.
 */
export function KnowledgeItem({ fact, canEdit, onAction }: Props) {
  const { t } = useTranslation();
  const [historyOpen, setHistoryOpen] = useState(false);
  const retired = fact.status === "retired";
  const actions = (["correct", "replace", "retire"] as const).map((action) => (
    <MenuItem
      key={action}
      label={t(`zil_brand.knowledge.${action}`)}
      description={t(`zil_brand.knowledge.${action}_hint`)}
      onClick={() => onAction(action, fact)}
    />
  ));

  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <div className="grid min-w-0 flex-1 grid-cols-1 gap-x-8 gap-y-1.5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex min-w-0 flex-col items-start gap-1.5">
          <p className={cn("text-14 break-words whitespace-pre-line", retired ? "text-tertiary" : "text-primary")}>
            {fact.text}
            {fact.fixed && !retired && (
              <span className="ml-2 inline-flex items-center rounded-sm border border-subtle px-1.5 align-middle text-11 text-secondary">
                {t("zil_brand.knowledge.fixed")}
              </span>
            )}
          </p>
          {retired && (
            <p className="text-12 break-words text-tertiary">
              {joined([
                fact.ended_at && t("zil_brand.knowledge.retired_on", { date: dayOf(fact.ended_at) ?? "" }),
                fact.ended_by,
                fact.ended_reason,
              ])}
            </p>
          )}
        </div>
        <Origin fact={fact} />
        {fact.previous.length > 0 && (
          <div className="flex min-w-0 flex-col gap-1.5 lg:col-span-2">
            <button
              type="button"
              aria-expanded={historyOpen}
              onClick={() => setHistoryOpen(!historyOpen)}
              className="flex w-fit items-center gap-1 text-12 text-tertiary hover:text-primary"
            >
              {t("zil_brand.knowledge.changed", { count: fact.previous.length })}
              <ChevronDown className={cn("size-3.5 transition-transform", historyOpen && "rotate-180")} />
            </button>
            {historyOpen && (
              <ul className="flex flex-col gap-3 rounded-md bg-layer-1 px-3 py-2">
                {fact.previous.map((before) => (
                  <Before key={before.id} before={before} />
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
      {canEdit &&
        (retired ? (
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            label={t("restore")}
            onClick={() => onAction("restore", fact)}
          />
        ) : (
          <Menu>
            <MenuTrigger
              render={
                <IconButton
                  icon={<Icon icon={MoreHorizontalOutline} />}
                  aria-label={t("common.options")}
                  variant="ghost"
                  size="xs"
                />
              }
            />
            <MenuContent side="bottom" align="end">
              {actions}
            </MenuContent>
          </Menu>
        ))}
    </li>
  );
}
