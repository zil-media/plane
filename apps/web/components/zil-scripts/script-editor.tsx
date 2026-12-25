/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode, RefObject } from "react";
import { memo, useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  Check,
  CircleAlert,
  Clock,
  MessageSquare,
  MessageSquarePlus,
  Send,
  Undo2,
  UserCheck,
  X,
} from "lucide-react";
import { orderBy } from "lodash-es";
import Link from "next/link";
import { v4 as uuidv4 } from "uuid";
// plane imports
import { createTextComments, scriptReader } from "@plane/editor";
import type { EditorRefApi, TPassage, TTextComments } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { TextArea } from "@makeplane/propel/components/text-area";
import { VideoReferences } from "@plane/blocks/video-references";
import { cn, renderFormattedDate } from "@plane/utils";
// components
import { RichTextEditor } from "@/components/editor/rich-text";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser } from "@/hooks/store/user";
// services
import type { TZilScript, TZilScriptComment } from "@/services/zil-scripts.service";
// local imports
import { ZilScriptComments } from "./script-comments";
import { ZilScriptDetails } from "./script-details";
import { commentsOf, documentOf, missingOf, marksOf, openMarks, passageOf, sameText, textKey } from "./script-document";
import { ZilScriptToolbar } from "./script-toolbar";

/** How a commented passage looks in the text: the client's, the team's, and the picked one stronger. */
const PASSAGE = {
  client: "cursor-pointer border-b-2 border-warning-strong bg-warning-subtle",
  client_active: "cursor-pointer rounded-xs bg-warning-subtle outline-2 outline-(--border-color-warning-strong)",
  team: "cursor-pointer border-b border-accent-strong",
  team_active: "cursor-pointer border-b border-accent-strong bg-accent-subtle",
};

/** Where the script stands, in one quiet line over its title. */
function StatusLine({ script, toReview }: { script: TZilScript; toReview: boolean }) {
  const { t } = useTranslation();
  const missing = missingOf(script);
  // the review inside the team, while the client doesn't have this text
  const check = script.status === "draft" || script.unsent_changes ? script.check : null;
  const left = openMarks(script).length;
  // it had something to say and it was taken care of: that isn't having seen nothing
  const settled = left === 0 && !!check?.marks.length;
  const [Icon, tone, text] =
    check?.state === "agent" || check?.state === "approver"
      ? [
          Clock,
          "text-accent-primary",
          t(
            check.state === "agent"
              ? "zil_scripts.check.reading"
              : !check.read_by || settled
                ? "zil_scripts.check.waiting"
                : left > 0
                  ? "zil_scripts.check.left_waiting"
                  : "zil_scripts.check.clear_waiting",
            { name: check.by, agent: check.read_by ?? "", count: left }
          ),
        ]
      : check?.state === "approved" && missing.length === 0
        ? [Check, "text-success-primary", t("zil_scripts.check.approved_by", { name: check.by })]
        : check?.state === "read" && missing.length === 0
          ? [
              Check,
              "text-success-primary",
              t(
                settled
                  ? "zil_scripts.ready"
                  : left > 0
                    ? "zil_scripts.check.left_ready"
                    : "zil_scripts.check.clear_ready",
                { name: check.by, count: left }
              ),
            ]
          : toReview
            ? [Check, "text-tertiary", t("zil_scripts.check.not_asked")]
            : script.outcome === "published" && !script.unsent_changes
              ? [
                  Check,
                  "text-success-primary",
                  script.publish_date
                    ? t("zil_scripts.published_hint", { date: renderFormattedDate(script.publish_date) ?? "" })
                    : t("zil_scripts.status.published"),
                ]
              : script.outcome === "unpublished"
                ? [Clock, "text-tertiary", t("zil_scripts.unpublished_hint")]
                : script.status === "discarded"
                  ? [X, "text-tertiary", t("zil_scripts.discarded_hint")]
                  : script.unsent_changes && script.status !== "draft"
                    ? [
                        Send,
                        "text-accent-primary",
                        t("zil_scripts.unsent_hint", { version: script.version, next: script.version + 1 }),
                      ]
                    : missing.length > 0
                      ? [
                          CircleAlert,
                          "text-warning-primary",
                          missing.map((item) => t(`zil_scripts.missing.${item}`)).join(" · "),
                        ]
                      : script.status === "review"
                        ? [Clock, "text-accent-primary", t("zil_scripts.waiting_client", { version: script.version })]
                        : [
                            Check,
                            "text-success-primary",
                            t(script.status === "approved" ? "zil_scripts.approved_hint" : "zil_scripts.ready"),
                          ];
  return (
    <span className={cn("flex min-w-0 items-center gap-1.5 text-12", tone)}>
      <Icon className="size-3.5 flex-shrink-0" aria-hidden="true" />
      {text}
    </span>
  );
}

/** A bar over the sheet: what there is to do on the script and how much of it is done. */
function ProgressBar({
  title,
  done,
  total,
  children,
}: {
  title: string;
  done: number;
  total: number;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const finished = done === total;
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-6 py-2.5",
        finished ? "border-success-strong bg-success-subtle" : "border-warning-strong bg-warning-subtle"
      )}
    >
      {finished ? (
        <Check className="size-4 flex-shrink-0 text-success-primary" aria-hidden="true" />
      ) : (
        <MessageSquare className="size-4 flex-shrink-0 text-warning-primary" aria-hidden="true" />
      )}
      <p className={cn("text-13 font-medium", finished ? "text-success-primary" : "text-warning-primary")}>{title}</p>
      <div className="flex items-center gap-1" aria-hidden="true">
        {Array.from({ length: total }, (_, at) => (
          // oxlint-disable-next-line react/no-array-index-key
          <span key={at} className={cn("h-1.5 w-6 rounded-full", at < done ? "bg-success-primary" : "bg-surface-1")} />
        ))}
      </div>
      <span className="flex-1 text-12 whitespace-nowrap text-secondary">
        {t("zil_scripts.comments.progress", { done, total })}
      </span>
      {children}
    </div>
  );
}

/** The review inside the team: what was marked and how much of it is done, or the approval that is missing. */
function CheckBar({
  script,
  comments,
  approves,
  approver,
  askable,
  onNext,
  onAsk,
  onAnswer,
}: {
  script: TZilScript;
  comments: TZilScriptComment[];
  /** complete, and with someone to read it */
  askable: boolean;
  /** the person looking is who approves */
  approves: boolean;
  /** who approves the brand's scripts, if someone does */
  approver?: string;
  onNext: () => void;
  onAsk: (straight?: boolean) => void;
  onAnswer: (answer: "approved" | "returned") => void;
}) {
  const { t } = useTranslation();
  const { check } = script;
  if (!check || !(script.status === "draft" || script.unsent_changes)) return null;
  const round = marksOf({ ...script, comments });
  const open = round.filter((comment) => !comment.resolved).length;
  if (check.state === "approver" && approves)
    return (
      <div className="flex items-center gap-2 border-b border-subtle bg-surface-1 px-6 py-2.5">
        <UserCheck className="size-4 flex-shrink-0 text-accent-primary" aria-hidden="true" />
        <p className="flex-1 text-13 font-medium text-primary">
          {t(
            !check.read_by || (open === 0 && round.length > 0)
              ? "zil_scripts.check.your_turn"
              : open > 0
                ? "zil_scripts.check.your_turn_left"
                : "zil_scripts.check.your_turn_clear",
            { agent: check.read_by ?? "", count: open }
          )}
        </p>
        {open > 0 && (
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            icon={<ArrowDown className="size-3.5" />}
            label={t("zil_scripts.comments.next")}
            onClick={onNext}
          />
        )}
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          icon={<Undo2 className="size-3.5" />}
          label={t("zil_scripts.check.return")}
          onClick={() => onAnswer("returned")}
        />
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          icon={<Check className="size-3.5" />}
          label={t("zil_scripts.check.approve")}
          onClick={() => onAnswer("approved")}
        />
      </div>
    );
  if (check.state !== "returned" || round.length === 0) return null;
  return (
    <ProgressBar
      title={
        open > 0
          ? t("zil_scripts.check.returned", { name: check.by, count: open })
          : t("zil_scripts.check.all_done", { name: check.by })
      }
      done={round.length - open}
      total={round.length}
    >
      {open > 0 && approver && check.by !== approver && (
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label={approves ? t("zil_scripts.check.approve") : t("zil_scripts.check.pass_on", { name: approver })}
          onClick={() => (approves ? onAnswer("approved") : onAsk(true))}
        />
      )}
      {open > 0 ? (
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          icon={<ArrowDown className="size-3.5" />}
          label={t("zil_scripts.comments.next")}
          onClick={onNext}
        />
      ) : askable ? (
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          icon={<UserCheck className="size-3.5" />}
          label={t("zil_scripts.check.ask_again")}
          onClick={() => onAsk()}
        />
      ) : null}
    </ProgressBar>
  );
}

/** What the client asked for and how much of it is done; once it all is, the next step is sending it, or having it
 * approved where someone does. */
function ReviewBar({
  script,
  comments,
  toReview,
  askable,
  approves,
  onNext,
  onSend,
  onAsk,
  onAnswer,
}: {
  script: TZilScript;
  comments: TZilScriptComment[];
  toReview: boolean;
  askable: boolean;
  approves: boolean;
  onNext: () => void;
  onSend: () => void;
  onAsk: () => void;
  onAnswer: (answer: "approved") => void;
}) {
  const { t } = useTranslation();
  // this round's, and any of an earlier one that was opened again
  const round = comments.filter(
    (comment) => comment.from === "client" && (comment.version === script.version || !comment.resolved)
  );
  const done = round.filter((comment) => comment.resolved).length;
  const open = round.length - done;
  if (round.length === 0 || (script.status !== "changes" && open === 0)) return null;
  const finished = open === 0;
  return (
    <ProgressBar
      title={
        finished
          ? script.unsent_changes
            ? t("zil_scripts.comments.all_done", { count: round.length })
            : t("zil_scripts.comments.nothing_new")
          : t("zil_scripts.comments.to_fix", { count: open })
      }
      done={done}
      total={round.length}
    >
      <Link href={script.issue_path} className="text-13 text-secondary hover:text-primary">
        {t("zil_scripts.open_post")}
      </Link>
      {finished && (!script.unsent_changes || (toReview && (!askable || !!script.check))) ? null : finished &&
        toReview ? (
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          icon={<UserCheck className="size-3.5" />}
          label={t(approves ? "zil_scripts.check.approve" : "zil_scripts.check.ask_one")}
          onClick={() => (approves ? onAnswer("approved") : onAsk())}
        />
      ) : finished ? (
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          icon={<Send className="size-3.5" />}
          label={t("zil_scripts.comments.send_version", { version: script.version + 1 })}
          onClick={onSend}
        />
      ) : (
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          icon={<ArrowDown className="size-3.5" />}
          label={t("zil_scripts.comments.next")}
          onClick={onNext}
        />
      )}
    </ProgressBar>
  );
}

type TextProps = {
  editorRef: RefObject<EditorRefApi | null>;
  scriptId: string;
  initial: string;
  workspaceSlug: string;
  workspaceId: string;
  projectId: string;
  textComments: TTextComments;
  onReady: (ready: boolean) => void;
  onWrite: (html: string) => void;
};

/** The text itself. It doesn't render with the page around it: each render of the editor puts the cursor
 * back where it last knew it was, and a selection being made with the keyboard would lose steps. */
const ScriptText = memo(function ScriptText(props: TextProps) {
  const { editorRef, scriptId, initial, workspaceSlug, workspaceId, projectId, textComments, onReady, onWrite } = props;
  const { t } = useTranslation();
  return (
    <RichTextEditor
      ref={editorRef}
      id={`zil-script-${scriptId}`}
      editable
      initialValue={initial}
      workspaceSlug={workspaceSlug}
      workspaceId={workspaceId}
      projectId={projectId}
      extensions={[textComments.extension]}
      // what is written here goes to the client as plain text: "@Caro" is only that
      disabledExtensions={["image", "issue-embed", "ai", "slash-commands", "mention"]}
      bubbleMenuEnabled={false}
      // ⌘ Enter goes to the next script: here it would also leave a line break behind
      editorProps={{ handleKeyDown: (_view, event) => event.key === "Enter" && (event.metaKey || event.ctrlKey) }}
      displayConfig={{ fontSize: "small-font" }}
      containerClassName="script-document mt-6 min-h-80 p-0 pb-10"
      placeholder={t("zil_scripts.document_placeholder")}
      searchMentionCallback={() => Promise.resolve({})}
      // a script is text: the videos go as links under "Referencias"
      uploadFile={() => Promise.reject(new Error("Scripts take no files"))}
      duplicateFile={() => Promise.reject(new Error("Scripts take no files"))}
      handleEditorReady={onReady}
      onChange={(_json, html, options) => {
        // the ids the editor gives each block on opening are not an edit
        if (!options?.isMigrationUpdate) onWrite(html);
      }}
    />
  );
});

export type TCommentDraft = TPassage & { id: string; text: string };

export type TCommentChange =
  | { add: Partial<TPassage> & { id: string; text: string; parent?: string } }
  | { settle: string; to: { resolved: true; quote: string | null } | { resolved: false } };

type Props = {
  workspaceSlug: string;
  projectId: string;
  script: TZilScript;
  onChange: (script: TZilScript) => void;
  /** the text the server kept of this panel's last save, once (its HTML can differ from the editor's) */
  takeOwnSave: (id: string) => string | undefined;
  /** the text changed somewhere else before this one was open: the document has to open again with it */
  onStale: (id: string) => void;
  /** a comment being written, kept by the panel: it outlives the document opening again */
  draft: TCommentDraft | null;
  onDraft: (draft: TCommentDraft | null) => void;
  /** the notes being written under a comment, by comment: also kept by the panel */
  notes: Map<string, string>;
  /** saves a change to the comments; whether it was saved. `now`: how they look until the answer comes */
  onComments: (
    change: TCommentChange,
    now?: (comments: TZilScriptComment[]) => TZilScriptComment[]
  ) => Promise<boolean>;
  /** sends this script to the client (asks first) */
  onSend: () => void;
  /** the review inside the team: whether the person approves, asking for it again and answering it */
  approves: boolean;
  approver?: string;
  /** saves what is written now; whether the server kept it */
  onKeep: () => Promise<boolean>;
  /** complete, and still to be approved before it can go to the client */
  toReview: boolean;
  /** its review can be asked for */
  askable: boolean;
  onAsk: (straight?: boolean) => void;
  onAnswer: (answer: "approved" | "returned") => void;
};

/**
 * A script written like a document: the title and its details on top, one page of text under them, the
 * comments beside the passage they are about. The client's comments have to be taken care of, one by
 * one, before the script goes back; what each asked for and how it ended stays on the comment.
 */
export function ZilScriptEditor(props: Props) {
  const { workspaceSlug, projectId, script, onChange, takeOwnSave, onStale, draft, onDraft, onComments, onSend } =
    props;
  const { t } = useTranslation();
  const { getWorkspaceBySlug } = useWorkspace();
  const { data: user } = useUser();
  const editorRef = useRef<EditorRefApi | null>(null);
  const page = useRef<HTMLElement>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const [ready, setReady] = useState(false);
  const [tick, setTick] = useState(0);
  // where the passage being selected is, for the button at the sheet's edge
  const [selectionTop, setSelectionTop] = useState<number | null>(null);
  const frame = useRef<number | null>(null);
  useEffect(
    () => () => {
      if (frame.current !== null) window.cancelAnimationFrame(frame.current);
      frame.current = null;
    },
    []
  );
  const [textComments] = useState(() =>
    createTextComments({
      onPick: setActiveId,
      // once per frame, however fast the text changes: typing never waits for the page around it
      onUpdate: () => {
        frame.current ??= window.requestAnimationFrame(() => {
          frame.current = null;
          setTick((value) => value + 1);
          const selection = textComments.selection();
          const top = page.current?.getBoundingClientRect().top ?? 0;
          setSelectionTop(selection ? selection.top - top : null);
        });
      },
    })
  );
  const [initial] = useState(() => documentOf(script));
  const readOut = useRef<ReturnType<typeof scriptReader> | null>(null);
  readOut.current ??= scriptReader(script, initial);

  // the editor's callbacks outlive a render: they always start from the script as it is now
  const latest = useRef(script);
  const report = useRef(onChange);
  useEffect(() => {
    latest.current = script;
    report.current = onChange;
  }, [script, onChange]);
  const update = useCallback((changes: Partial<TZilScript>) => {
    latest.current = { ...latest.current, ...changes };
    report.current(latest.current);
  }, []);
  // the comments whose mark was looked for, and how many times another person's text came in
  const tied = useRef(new Set<string>());
  const [taken, setTaken] = useState(0);
  // the text open here, as it came in and as it was last written
  const openText = useRef({ came: textKey(script), written: "" });
  const textNow = textKey(script);
  const stale = useRef(onStale);
  stale.current = onStale;
  useEffect(() => {
    const own = takeOwnSave(script.id);
    const { came, written } = openText.current;
    if ([came, written, own].some((text) => sameText(textNow, text))) {
      openText.current.came = textNow;
      return;
    }
    // another person's: it comes in under whoever is here, without opening the sheet again
    const html = documentOf(latest.current);
    const were = Array.from(tied.current).filter((id) => textComments.textOf(id) !== null);
    if (!textComments.take(html)) {
      stale.current(script.id);
      return;
    }
    openText.current = { came: textNow, written: "" };
    readOut.current = scriptReader(latest.current, html);
    // a passage they wrote over may have lost its mark: it is looked for again
    for (const id of were) if (textComments.textOf(id) === null) tied.current.delete(id);
    setTaken((value) => value + 1);
  }, [script.id, textNow, takeOwnSave, textComments]);
  const onWrite = useCallback(
    (html: string) => {
      openText.current.written = html;
      if (!readOut.current) return;
      const { parts, questions, boxes } = readOut.current(html);
      const kept = latest.current.boxes;
      update({
        body_html: html,
        parts,
        questions,
        boxes: {
          copy: { ...kept.copy, text: boxes.copy },
          references: { ...kept.references, text: boxes.references },
          production: { ...kept.production, text: boxes.production },
        },
      });
    },
    [update]
  );

  const comments = commentsOf(script);
  // accepted, and its text on its way to being kept: its card is gone from the start, and back if it wasn't
  const [accepting, setAccepting] = useState<ReadonlySet<string>>(new Set());
  const open = comments.filter((comment) => !comment.resolved && !accepting.has(comment.id));
  const resolved = comments.filter((comment) => comment.resolved);
  const shown = showResolved ? comments : open;
  const author = user?.display_name ?? "";
  const pick = (id: string | null) => {
    setActiveId(id);
    if (!id) return;
    // a comment whose passage was deleted is found by its card
    const target = textComments.elementOf(id) ?? document.querySelector(`[data-card="${CSS.escape(id)}"]`);
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const next = (after?: string) => {
    const marked = new Set(openMarks(latest.current).map((comment) => comment.id));
    const waiting = orderBy(
      commentsOf(latest.current).filter(
        (comment) =>
          (comment.from === "client" || marked.has(comment.id)) &&
          !comment.resolved &&
          !accepting.has(comment.id) &&
          comment.id !== after
      ),
      (comment) => textComments.elementOf(comment.id)?.getBoundingClientRect().top ?? 0
    );
    const at = waiting.findIndex((comment) => comment.id === activeId);
    const target = waiting[(at + 1) % waiting.length];
    // the cursor first: moving it would cut the scroll short
    if (target) textComments.focus(target.id);
    pick(target?.id ?? null);
  };
  const resolve = (id: string, quote: string | null) => {
    const ending = { by: author, at: new Date().toISOString(), quote };
    void onComments({ settle: id, to: { resolved: true, quote } }, (now) =>
      now.map((item) => (item.id === id ? { ...item, resolved: ending } : item))
    );
  };
  const settle = (id: string) => {
    resolve(id, textComments.textOf(id));
    next(id);
  };
  // what was accepted here, as it read before: undone with ⌘Z, it is to be done again
  const accepted = useRef(new Map<string, string>());
  useEffect(() => {
    for (const [id, before] of accepted.current) {
      if (textComments.textOf(id) !== before) continue;
      accepted.current.delete(id);
      void onComments({ settle: id, to: { resolved: false } }, (now) =>
        now.map((item) => (item.id === id ? { ...item, resolved: null } : item))
      );
    }
  }, [tick, textComments, onComments]);
  const startComment = () => {
    // one at a time: the one being written isn't thrown away
    const selection = draft ? null : textComments.selection();
    if (!selection) return;
    const { top: _top, ...passage } = selection;
    const id = uuidv4();
    if (!textComments.add(id)) return;
    onDraft({ ...passage, id, text: "" });
    setActiveId(id);
    setSelectionTop(null);
  };
  const cancelDraft = () => {
    if (draft) {
      // back to the text, where the person was
      textComments.focus(draft.id);
      textComments.remove(draft.id);
    }
    onDraft(null);
    setActiveId(null);
  };

  // A comment without its mark (the client's just came in, or a teammate who hadn't seen it saved over it)
  // is tied to where its passage reads. Once tied here, a mark that goes is a passage that was taken out.
  const waiting = [...open.map((comment) => ({ id: comment.id, ...passageOf(comment) })), ...(draft ? [draft] : [])];
  const untied = useRef(waiting);
  untied.current = waiting;
  const waitingIds = waiting.map((item) => item.id).join();
  useEffect(() => {
    if (!ready) return;
    for (const item of untied.current) {
      if (tied.current.has(item.id)) continue;
      tied.current.add(item.id);
      if (textComments.textOf(item.id) === null) textComments.tie(item.id, item);
    }
  }, [ready, waitingIds, taken, textComments]);

  // the passages take the look of their comment
  const looks = JSON.stringify([
    ...shown.map((comment) => [
      comment.id,
      comment.resolved ? PASSAGE.team : PASSAGE[`${comment.from}${comment.id === activeId ? "_active" : ""}`],
    ]),
    ...(draft ? [[draft.id, PASSAGE.team_active]] : []),
  ]);
  useEffect(() => {
    if (ready) textComments.setStyles(Object.fromEntries(JSON.parse(looks)));
  }, [ready, looks, textComments]);

  const workspaceId = getWorkspaceBySlug(workspaceSlug)?.id;
  const references = script.boxes.references.text;
  // the bars over the sheet already say where it is: what came back and is still to do, or whose turn it is
  const state = script.check?.state;
  const barSays =
    (state === "returned" && (openMarks(script).length > 0 || props.askable)) ||
    (state === "approver" && props.approves) ||
    (script.status === "changes" && (!state || state === "returned"));
  const withColumn = shown.length > 0 || resolved.length > 0 || !!draft;
  return (
    <div className="flex min-h-full flex-col bg-surface-2">
      <div className="sticky top-0 z-[5]">
        <div className="flex h-11 items-center overflow-x-auto border-b border-subtle bg-surface-1 px-4">
          <ZilScriptToolbar
            editorRef={editorRef}
            comments={textComments}
            tick={tick}
            canComment={selectionTop !== null && !draft}
            onComment={startComment}
          />
          {resolved.length > 0 && (
            <button
              type="button"
              aria-pressed={showResolved}
              onClick={() => setShowResolved((value) => !value)}
              className="ml-auto rounded-sm px-2 py-1 text-12 whitespace-nowrap text-secondary hover:bg-layer-1"
            >
              {t(showResolved ? "zil_scripts.comments.hide_resolved" : "zil_scripts.comments.show_resolved", {
                count: resolved.length,
              })}
            </button>
          )}
        </div>
        <ReviewBar
          script={script}
          comments={comments}
          toReview={props.toReview}
          askable={props.askable}
          approves={props.approves}
          onNext={() => next()}
          onSend={onSend}
          onAsk={props.onAsk}
          onAnswer={props.onAnswer}
        />
        <CheckBar
          script={script}
          comments={comments}
          approves={props.approves}
          approver={props.approver}
          askable={props.askable}
          onNext={() => next()}
          onAsk={props.onAsk}
          onAnswer={props.onAnswer}
        />
      </div>

      <div className="flex flex-1 items-start justify-center-safe gap-3 px-4 py-6 xl:gap-5 xl:px-6">
        <article
          ref={page}
          className="relative w-full max-w-3xl min-w-80 rounded-md border border-subtle bg-surface-1 px-6 py-10 xl:px-12"
        >
          <header className="space-y-1">
            <div className="flex items-center gap-2">
              <input
                value={script.code}
                onChange={(event) => update({ code: event.target.value })}
                aria-label={t("zil_scripts.code")}
                className="-ml-1 w-9 rounded-sm bg-transparent px-1 py-0.5 text-12 text-tertiary outline-none hover:bg-layer-1 focus:bg-layer-1"
              />
              {!barSays && <StatusLine script={script} toReview={props.toReview} />}
              {props.approver &&
                (script.check?.state === "agent" ||
                  (props.approves && props.askable && !script.check && script.status !== "changes")) && (
                  <button
                    type="button"
                    onClick={() => (props.approves ? props.onAnswer("approved") : props.onAsk(true))}
                    className="text-12 whitespace-nowrap text-tertiary underline-offset-2 hover:underline"
                  >
                    {props.approves
                      ? t("zil_scripts.check.approve")
                      : t("zil_scripts.check.pass_on", { name: props.approver })}
                  </button>
                )}
            </div>
            <div className="flex w-full">
              <TextArea
                value={script.title}
                onChange={(event) => update({ title: event.target.value })}
                maxLength={255}
                onKeyDown={(event) => {
                  // from the title, Enter goes to the text like in a doc
                  if (event.key !== "Enter" || event.metaKey || event.ctrlKey) return;
                  event.preventDefault();
                  textComments.focusText();
                }}
                placeholder={script.auto_title || t("zil_scripts.title_placeholder")}
                aria-label={t("zil_scripts.title_placeholder")}
                size="2xl"
                surface="inline"
                autoResize
                rows={1}
              />
            </div>
            <ZilScriptDetails script={script} onChange={update} />
          </header>

          {workspaceId && (
            <ScriptText
              editorRef={editorRef}
              scriptId={script.id}
              initial={initial}
              workspaceSlug={workspaceSlug}
              workspaceId={workspaceId}
              projectId={projectId}
              textComments={textComments}
              onReady={setReady}
              onWrite={onWrite}
            />
          )}

          {references && (
            <VideoReferences lines={references.split("\n")} reactions={script.reference_reactions} compact />
          )}

          {selectionTop !== null && !draft && (
            <button
              type="button"
              // keeps the selection: the comment is about it
              onMouseDown={(event) => event.preventDefault()}
              onClick={startComment}
              aria-label={t("zil_scripts.comments.add")}
              title={t("zil_scripts.comments.add")}
              style={{ top: selectionTop }}
              className="absolute right-0 grid size-8 translate-x-1/2 place-items-center rounded-full border border-subtle bg-surface-1 text-accent-primary shadow-raised-200 hover:bg-layer-1"
            >
              <MessageSquarePlus className="size-4" />
            </button>
          )}
        </article>

        {withColumn && (
          <aside className="w-60 flex-shrink-0 xl:w-72" aria-label={t("zil_scripts.comments.title")}>
            <ZilScriptComments
              comments={shown}
              textComments={textComments}
              page={page}
              activeId={activeId}
              draft={draft}
              tick={tick}
              onPick={pick}
              onAdd={async (text) => {
                if (!draft) return false;
                const saved = await onComments({ add: { ...draft, text } });
                if (saved) onDraft(null);
                return saved;
              }}
              notes={props.notes}
              onType={(text) => draft && onDraft({ ...draft, text })}
              onCancelDraft={cancelDraft}
              onReply={(id, text) => onComments({ add: { id: uuidv4(), text, parent: id } })}
              onAccept={(id) => {
                const suggestion = comments.find((item) => item.id === id)?.suggestion;
                const before = textComments.textOf(id);
                if (!suggestion || !textComments.replace(id, suggestion)) return;
                // on to the next one now: by the time it is kept, the person is already writing somewhere
                next(id);
                setAccepting((now) => new Set([...now, id]));
                // done once the text is kept: if another person's came in instead, it is still to do
                void props.onKeep().then((kept) => {
                  if (kept) {
                    resolve(id, suggestion);
                    if (before !== null && before !== suggestion) accepted.current.set(id, before);
                  }
                  setAccepting((now) => new Set([...now].filter((item) => item !== id)));
                });
              }}
              onResolve={settle}
              onReopen={(id) =>
                void onComments({ settle: id, to: { resolved: false } }, (now) =>
                  now.map((item) => (item.id === id ? { ...item, resolved: null } : item))
                )
              }
            />
          </aside>
        )}
      </div>
    </div>
  );
}
