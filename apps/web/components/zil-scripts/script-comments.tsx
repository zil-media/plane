/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Check, RotateCcw } from "lucide-react";
import { orderBy } from "lodash-es";
// plane imports
import { samePassage } from "@plane/editor";
import type { TTextComments } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Button } from "@makeplane/propel/components/button";
import { TextArea } from "@makeplane/propel/components/text-area";
import { cn, renderFormattedDate } from "@plane/utils";
// services
import type { TZilCommentKnowledge, TZilScriptComment } from "@/services/zil-scripts.service";

const GAP = 10;

const when = (iso: string, locale: string) =>
  iso
    ? new Date(iso).toLocaleString(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
    : "";

/** A small box to write a comment or a note. */
function Composer({
  placeholder,
  submitLabel,
  initial = "",
  onType,
  onSubmit,
  onCancel,
}: {
  placeholder: string;
  submitLabel: string;
  initial?: string;
  onType?: (text: string) => void;
  /** whether it was saved: if not, the text stays to try again */
  onSubmit: (text: string) => Promise<boolean>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState(initial);
  const [saving, setSaving] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const area = box.current?.querySelector("textarea");
    // without scrolling: the card is still finding its place beside the passage
    area?.focus({ preventScroll: true });
    // one left halfway goes on where it was left
    area?.setSelectionRange(area.value.length, area.value.length);
  }, []);
  const submit = async () => {
    if (!text.trim() || saving) return;
    setSaving(true);
    // once saved, the box is gone with its state
    if (!(await onSubmit(text.trim()))) setSaving(false);
  };
  return (
    <div ref={box} className="space-y-2">
      <div className="flex w-full">
        <TextArea
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            onType?.(event.target.value);
          }}
          onKeyDown={(event) => {
            // ⌘ Enter sends the comment instead of going to the next script
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              event.preventDefault();
              event.stopPropagation();
              void submit();
            }
            if (event.key === "Escape") onCancel();
          }}
          placeholder={placeholder}
          aria-label={placeholder}
          size="md"
          surface="field"
          autoResize
          rows={2}
        />
      </div>
      <div className="flex justify-end gap-1.5">
        <Button variant="ghost" size="sm" stretch="auto" label={t("cancel")} onClick={onCancel} />
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          label={submitLabel}
          disabled={!text.trim() || saving}
          onClick={() => void submit()}
        />
      </div>
    </div>
  );
}

/** What backs a comment: the client's own words, who said them, when and where. */
function Backing({ fact, active }: { fact: TZilCommentKnowledge; active: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="rounded-sm bg-layer-1 px-2 py-1.5">
      <p
        className={cn(
          "text-12 break-words whitespace-pre-line text-secondary",
          active ? "max-h-20 overflow-y-auto" : "line-clamp-2"
        )}
      >
        {fact.quote ? `“${fact.quote}”` : fact.text}
      </p>
      <p className="text-11 break-words text-tertiary">
        {[
          fact.said_by,
          renderFormattedDate(fact.said_on, "MMM d, yyyy"),
          fact.source_label,
          fact.status !== "current" && t("zil_scripts.comments.no_longer"),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
    </div>
  );
}

type CardProps = {
  comment: TZilScriptComment;
  active: boolean;
  /** the passage as it reads now (null once it was deleted) */
  now: string | null;
  /** the notes being written, by comment: one half-written is still there on coming back */
  notes: Map<string, string>;
  onReply: (text: string) => Promise<boolean>;
  onAccept: () => void;
  onResolve: () => void;
  onReopen: () => void;
};

/** One comment beside the text. The client's stands out and asks to be taken care of; the team's is quiet. */
function CommentCard({ comment, active, now, notes, onReply, onAccept, onResolve, onReopen }: CardProps) {
  const { t, currentLocale } = useTranslation();
  const [replying, setReplying] = useState(() => notes.has(comment.id));
  const client = comment.from === "client";
  const author = comment.author || t("zil_scripts.comments.client");
  const passage = comment.resolved ? comment.resolved.quote : now;
  const edited = !!comment.quote && (passage === null || !samePassage(passage, comment.quote));
  // written over by hand meanwhile: there is nothing left to put in its place
  const suggestion = !comment.resolved && !edited ? comment.suggestion : null;
  return (
    <div
      className={cn(
        "space-y-2.5 rounded-md border border-subtle bg-surface-1 p-3",
        client && !comment.resolved && "border-warning-strong",
        active && "shadow-raised-200"
      )}
    >
      <div className="flex items-center gap-2">
        <Avatar size="sm" alt={author} fallback={author.charAt(0).toUpperCase()} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-13 font-medium text-primary">{author}</p>
          {comment.created_at && <p className="text-11 text-tertiary">{when(comment.created_at, currentLocale)}</p>}
        </div>
        {client && (
          <span
            className={cn(
              "flex-shrink-0 rounded-sm px-1.5 py-0.5 text-11 font-medium",
              comment.resolved ? "bg-layer-1 text-tertiary" : "bg-warning-subtle text-warning-primary"
            )}
          >
            {comment.version
              ? t("zil_scripts.comments.client_on", { version: comment.version })
              : t("zil_scripts.comments.client")}
          </span>
        )}
      </div>
      {comment.quote && (
        <p
          className={cn(
            "text-12 break-words text-tertiary",
            active ? "max-h-40 overflow-y-auto" : "line-clamp-2",
            (edited || suggestion) && "line-through"
          )}
        >
          {client && !comment.resolved && !edited ? (
            <mark className="rounded-xs bg-warning-subtle box-decoration-clone px-1 text-secondary">
              {comment.quote}
            </mark>
          ) : (
            `“${comment.quote}”`
          )}
        </p>
      )}
      {suggestion && (
        <div className="rounded-sm bg-success-subtle px-2 py-1.5">
          <p className="text-11 font-medium text-success-primary">{t("zil_scripts.check.would_read")}</p>
          <p className="text-13 break-words whitespace-pre-wrap text-primary">{suggestion}</p>
        </div>
      )}
      <p className={cn("break-words whitespace-pre-wrap text-primary", suggestion ? "text-13" : "text-14")}>
        {comment.text}
      </p>
      {comment.knowledge?.map((fact) => (
        <Backing key={fact.id} fact={fact} active={active} />
      ))}
      {edited && (
        <div className="rounded-sm bg-success-subtle px-2 py-1.5">
          <p className="text-11 font-medium text-success-primary">{t("zil_scripts.comments.now")}</p>
          <p
            className={cn(
              "text-12 break-words whitespace-pre-wrap text-secondary",
              active ? "max-h-40 overflow-y-auto" : "line-clamp-4"
            )}
          >
            {passage || t("zil_scripts.comments.text_removed")}
          </p>
        </div>
      )}
      {comment.replies.map((reply) => (
        <div key={reply.id} className="text-12">
          <p className="text-tertiary">
            <span className="font-medium text-secondary">{reply.author}</span> · {when(reply.created_at, currentLocale)}
          </p>
          <p className="break-words whitespace-pre-wrap text-primary">{reply.text}</p>
        </div>
      ))}
      {comment.resolved ? (
        <div className="flex items-center gap-1.5 text-12 text-tertiary">
          <Check className="size-3.5 text-success-primary" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            {t("zil_scripts.comments.resolved_by", {
              author: comment.resolved.by,
              date: when(comment.resolved.at, currentLocale),
            })}
          </span>
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            icon={<RotateCcw className="size-3" />}
            label={t("zil_scripts.comments.reopen")}
            onClick={onReopen}
          />
        </div>
      ) : replying ? (
        <Composer
          placeholder={t(client ? "zil_scripts.comments.note_placeholder" : "zil_scripts.comments.reply_placeholder")}
          submitLabel={t("zil_scripts.comments.save")}
          initial={notes.get(comment.id)}
          onType={(text) => notes.set(comment.id, text)}
          onSubmit={async (text) => {
            const saved = await onReply(text);
            if (saved) {
              notes.delete(comment.id);
              setReplying(false);
            }
            return saved;
          }}
          onCancel={() => {
            notes.delete(comment.id);
            setReplying(false);
          }}
        />
      ) : (
        <div className="flex flex-wrap items-center gap-1.5">
          {suggestion && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              icon={<Check className="size-3.5" />}
              label={t("zil_scripts.check.accept")}
              onClick={(event) => {
                event.stopPropagation();
                onAccept();
              }}
            />
          )}
          <Button
            variant={suggestion ? "ghost" : client && edited ? "primary" : "secondary"}
            size="sm"
            stretch="auto"
            icon={suggestion ? undefined : <Check className="size-3.5" />}
            label={t(suggestion ? "zil_scripts.check.dismiss" : "zil_scripts.comments.resolve")}
            onClick={(event) => {
              // resolving goes on to the next comment: the click doesn't pick this one again
              event.stopPropagation();
              onResolve();
            }}
          />
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            label={t(client ? "zil_scripts.comments.note" : "zil_scripts.comments.reply")}
            onClick={() => setReplying(true)}
          />
        </div>
      )}
    </div>
  );
}

type Props = {
  comments: TZilScriptComment[];
  textComments: TTextComments;
  /** the sheet the cards sit beside */
  page: RefObject<HTMLElement | null>;
  activeId: string | null;
  /** a comment being written: its passage is already tied to it */
  draft: { id: string; quote: string; text: string } | null;
  /** goes up on every change of the text: the cards follow their passages */
  tick: number;
  notes: Map<string, string>;
  onPick: (id: string | null) => void;
  onType: (text: string) => void;
  onAdd: (text: string) => Promise<boolean>;
  onCancelDraft: () => void;
  onReply: (id: string, text: string) => Promise<boolean>;
  /** puts the suggestion of a comment in place of its passage */
  onAccept: (id: string) => void;
  onResolve: (id: string) => void;
  onReopen: (id: string) => void;
};

/**
 * The comments beside the sheet, each at the height of its passage. The picked one sits exactly beside
 * it and the others make room, like in a doc; one whose passage was gone on opening goes to the top.
 */
export function ZilScriptComments(props: Props) {
  const { comments, textComments, page, activeId, draft, tick, onPick, onAdd, onCancelDraft } = props;
  const { t } = useTranslation();
  const column = useRef<HTMLDivElement>(null);
  const [tops, setTops] = useState<{ byId: Record<string, number>; height: number }>({ byId: {}, height: 0 });
  const picked = draft?.id ?? activeId;
  // where each passage last was: a card whose text was just deleted stays where the person is working
  const lastAt = useRef<Record<string, number>>({});

  const place = useCallback(() => {
    // until the text is on the sheet there is nothing to sit beside (the sheet grows when it comes in)
    if (!column.current || !page.current?.querySelector(".ProseMirror")) return;
    const base = column.current.getBoundingClientRect().top;
    const measured = Array.from(column.current.querySelectorAll<HTMLElement>("[data-card]")).map((card) => {
      const id = card.dataset.card ?? "";
      const passage = textComments.elementOf(id);
      if (passage) lastAt.current[id] = Math.max(0, passage.getBoundingClientRect().top - base - 8);
      return { id, height: card.offsetHeight, at: lastAt.current[id] ?? 0, top: 0 };
    });
    const cards = orderBy(measured, (card) => card.at);
    let filled = 0;
    for (const card of cards) {
      card.top = Math.max(card.at, filled);
      filled = card.top + card.height + GAP;
    }
    const active = cards.findIndex((card) => card.id === picked);
    if (active > 0) {
      // the picked one stays beside its passage: above it go those that fit, and the rest under it
      let limit = cards[active].at;
      cards[active].top = limit;
      const under: typeof cards = [];
      for (const card of orderBy(cards.slice(0, active), (item) => item.top, "desc")) {
        const top = Math.min(card.top, limit - GAP - card.height);
        if (under.length > 0 || top < 0) under.unshift(card);
        else {
          card.top = top;
          limit = top;
        }
      }
      let free = cards[active].top + cards[active].height + GAP;
      for (const card of [...under, ...cards.slice(active + 1)]) {
        card.top = Math.max(card.at, free);
        free = card.top + card.height + GAP;
      }
    }
    const next = {
      byId: Object.fromEntries(cards.map((card) => [card.id, card.top])),
      height: Math.max(0, ...cards.map((card) => card.top + card.height)),
    };
    setTops((before) => (JSON.stringify(before) === JSON.stringify(next) ? before : next));
  }, [textComments, page, picked]);

  useLayoutEffect(place, [place, tick, comments, draft]);
  // a card that grows (a note being written) or a sheet that changes width moves the rest
  useEffect(() => {
    if (!column.current) return;
    const observer = new ResizeObserver(place);
    column.current.querySelectorAll("[data-card]").forEach((card) => observer.observe(card));
    if (page.current) observer.observe(page.current);
    return () => observer.disconnect();
  }, [place, page, comments, draft]);

  const slot = (id: string) => ({
    "data-card": id,
    style: { top: tops.byId[id] ?? 0 },
    className: cn(
      "absolute inset-x-0 transition-[top] duration-200",
      id === picked && "z-[1]",
      // see-through and not hidden: a new comment's box takes the focus before it has its place
      tops.byId[id] === undefined && "opacity-0"
    ),
  });
  return (
    <div ref={column} className="relative" style={{ minHeight: tops.height }}>
      {draft && (
        <div {...slot(draft.id)}>
          <div className="space-y-2.5 rounded-md border border-accent-strong bg-surface-1 p-3 shadow-raised-200">
            <p className="line-clamp-2 text-12 break-words text-tertiary">“{draft.quote}”</p>
            <Composer
              key={draft.id}
              placeholder={t("zil_scripts.comments.placeholder")}
              submitLabel={t("zil_scripts.comments.add")}
              initial={draft.text}
              onType={props.onType}
              onSubmit={onAdd}
              onCancel={onCancelDraft}
            />
          </div>
        </div>
      )}
      {comments.map((comment) => (
        // the passage can be picked from the text too; the card's own buttons are the keyboard's way in
        // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
        <div key={comment.id} {...slot(comment.id)} onClick={() => onPick(comment.id)}>
          <CommentCard
            comment={comment}
            active={comment.id === picked}
            now={textComments.textOf(comment.id)}
            notes={props.notes}
            onReply={(text) => props.onReply(comment.id, text)}
            onAccept={() => props.onAccept(comment.id)}
            onResolve={() => props.onResolve(comment.id)}
            onReopen={() => props.onReopen(comment.id)}
          />
        </div>
      ))}
    </div>
  );
}
