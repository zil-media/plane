/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { memo, useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, Check, CircleAlert, Clock, MessageSquare, MessageSquarePlus, Send, X } from "lucide-react";
import { orderBy } from "lodash-es";
import Link from "next/link";
// plane imports
import { createTextComments } from "@plane/editor";
import type { EditorRefApi, TTextComments } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { TextArea } from "@makeplane/propel/components/text-area";
import { VideoReferences } from "@plane/blocks/video-references";
import { cn } from "@plane/utils";
// components
import { RichTextEditor } from "@/components/editor/rich-text";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser } from "@/hooks/store/user";
// services
import type { TZilScript, TZilScriptComment } from "@/services/zil-scripts.service";
import { WorkspaceService } from "@/services/workspace.service";
// local imports
import { ZilScriptComments } from "./script-comments";
import { ZilScriptDetails } from "./script-details";
import { commentsOf, documentOf, missingOf, readDocument } from "./script-document";
import { ZilScriptToolbar } from "./script-toolbar";

const workspaceService = new WorkspaceService();

/** How a commented passage looks in the text: the client's, the team's, and the picked one stronger. */
const PASSAGE = {
  client: "cursor-pointer border-b-2 border-warning-strong bg-warning-subtle",
  client_active: "cursor-pointer rounded-xs bg-warning-subtle outline-2 outline-(--border-color-warning-strong)",
  team: "cursor-pointer border-b border-accent-strong",
  team_active: "cursor-pointer border-b border-accent-strong bg-accent-subtle",
};

/** Where the script stands, in one quiet line over its title. */
function StatusLine({ script }: { script: TZilScript }) {
  const { t } = useTranslation();
  const missing = missingOf(script);
  const [Icon, tone, text] =
    script.status === "discarded"
      ? [X, "text-tertiary", t("zil_scripts.discarded_hint")]
      : script.unsent_changes && script.status !== "draft"
        ? [
            Send,
            "text-accent-primary",
            t("zil_scripts.unsent_hint", { version: script.version, next: script.version + 1 }),
          ]
        : missing.length > 0
          ? [CircleAlert, "text-warning-primary", missing.map((item) => t(`zil_scripts.missing.${item}`)).join(" · ")]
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

/** What the client asked for and how much of it is done; once it all is, the next step is sending it. */
function ReviewBar({
  script,
  comments,
  onNext,
  onSend,
}: {
  script: TZilScript;
  comments: TZilScriptComment[];
  onNext: () => void;
  onSend: () => void;
}) {
  const { t } = useTranslation();
  // this round's, and any of an earlier one that was opened again
  const round = comments.filter(
    (comment) => comment.from === "client" && (comment.version === script.version || !comment.resolved)
  );
  const done = round.filter((comment) => comment.resolved).length;
  const open = round.length - done;
  if (round.length === 0 || script.status !== "changes") return null;
  const finished = open === 0;
  return (
    <div
      className={cn(
        "flex items-center gap-4 border-b px-6 py-2.5",
        finished ? "border-success-strong bg-success-subtle" : "border-warning-strong bg-warning-subtle"
      )}
    >
      {finished ? (
        <Check className="size-4 flex-shrink-0 text-success-primary" aria-hidden="true" />
      ) : (
        <MessageSquare className="size-4 flex-shrink-0 text-warning-primary" aria-hidden="true" />
      )}
      <p className={cn("text-13 font-medium", finished ? "text-success-primary" : "text-warning-primary")}>
        {finished
          ? script.unsent_changes
            ? t("zil_scripts.comments.all_done", { count: round.length })
            : t("zil_scripts.comments.nothing_new")
          : t("zil_scripts.comments.to_fix", { count: open })}
      </p>
      <div className="flex items-center gap-1" aria-hidden="true">
        {round.map((comment, at) => (
          <span
            key={comment.id}
            className={cn("h-1.5 w-6 rounded-full", at < done ? "bg-success-primary" : "bg-surface-1")}
          />
        ))}
      </div>
      <span className="flex-1 text-12 text-secondary">
        {t("zil_scripts.comments.progress", { done, total: round.length })}
      </span>
      <Link href={script.issue_path} className="text-13 text-secondary hover:text-primary">
        {t("zil_scripts.open_post")}
      </Link>
      {finished && !script.unsent_changes ? null : finished ? (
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
    </div>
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
      disabledExtensions={["image", "issue-embed", "ai"]}
      bubbleMenuEnabled={false}
      // ⌘ Enter goes to the next script: here it would also leave a line break behind
      editorProps={{ handleKeyDown: (_view, event) => event.key === "Enter" && (event.metaKey || event.ctrlKey) }}
      displayConfig={{ fontSize: "small-font" }}
      containerClassName="script-document mt-6 min-h-80 p-0 pb-10"
      placeholder={t("zil_scripts.document_placeholder")}
      searchMentionCallback={(payload) =>
        workspaceService.searchEntity(workspaceSlug, { ...payload, project_id: projectId })
      }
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

export type TCommentChange =
  | { add: { id: string; text: string; quote?: string; parent?: string } }
  | { settle: string; to: { resolved: true; quote: string | null } | { resolved: false } };

type Props = {
  workspaceSlug: string;
  projectId: string;
  script: TZilScript;
  onChange: (script: TZilScript) => void;
  /** whether a text is what the server kept of this panel's own last save */
  isOwnSave: (body: string) => boolean;
  /** the text changed somewhere else (another person's edit): the document has to open again with it */
  onStale: () => void;
  /** saves a change to the comments; whether it was saved. `now`: how they look until the answer comes */
  onComments: (
    change: TCommentChange,
    now?: (comments: TZilScriptComment[]) => TZilScriptComment[]
  ) => Promise<boolean>;
  /** sends this script to the client (asks first) */
  onSend: () => void;
};

/**
 * A script written like a document: the title and its details on top, one page of text under them, the
 * comments beside the passage they are about. The client's comments have to be taken care of, one by
 * one, before the script goes back; what each asked for and how it ended stays on the comment.
 */
export function ZilScriptEditor(props: Props) {
  const { workspaceSlug, projectId, script, onChange, isOwnSave, onStale, onComments, onSend } = props;
  const { t } = useTranslation();
  const { getWorkspaceBySlug } = useWorkspace();
  const { data: user } = useUser();
  const editorRef = useRef<EditorRefApi | null>(null);
  const page = useRef<HTMLElement>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ id: string; quote: string } | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const [ready, setReady] = useState(false);
  const [tick, setTick] = useState(0);
  // where the passage being selected is, for the button at the sheet's edge
  const [selectionTop, setSelectionTop] = useState<number | null>(null);
  const [textComments] = useState(() =>
    createTextComments({
      onPick: setActiveId,
      onUpdate: () => {
        setTick((value) => value + 1);
        const selection = textComments.selection();
        const top = page.current?.getBoundingClientRect().top ?? 0;
        setSelectionTop(selection ? selection.top - top : null);
      },
    })
  );
  const [initial] = useState(() => documentOf(script));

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
  // the text as this editor has it: one that comes from anywhere else is another person's
  const written = useRef(script.body_html);
  const onWrite = useCallback(
    (html: string) => {
      written.current = html;
      update({ body_html: html, ...readDocument(html, latest.current) });
    },
    [update]
  );
  useEffect(() => {
    if (script.body_html === written.current) return;
    if (isOwnSave(script.body_html)) {
      // our own save read back (the server writes the same text its way): what was typed since stays
      const html = written.current;
      latest.current = { ...latest.current, body_html: html, ...readDocument(html, latest.current) };
      return;
    }
    written.current = script.body_html;
    onStale();
  }, [script, isOwnSave, onStale]);

  const comments = commentsOf(script);
  const open = comments.filter((comment) => !comment.resolved);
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
    const waiting = orderBy(
      commentsOf(latest.current).filter(
        (comment) => comment.from === "client" && !comment.resolved && comment.id !== after
      ),
      (comment) => textComments.elementOf(comment.id)?.getBoundingClientRect().top ?? 0
    );
    const at = waiting.findIndex((comment) => comment.id === activeId);
    const target = waiting[(at + 1) % waiting.length];
    // the cursor first: moving it would cut the scroll short
    if (target) textComments.focus(target.id);
    pick(target?.id ?? null);
  };
  const startComment = () => {
    const selection = textComments.selection();
    if (!selection) return;
    const id = crypto.randomUUID();
    if (!textComments.add(id)) return;
    setDraft({ id, quote: selection.text });
    setActiveId(id);
    setSelectionTop(null);
  };
  const cancelDraft = () => {
    if (draft) textComments.remove(draft.id);
    setDraft(null);
    setActiveId(null);
  };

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
  const withColumn = shown.length > 0 || resolved.length > 0 || !!draft;
  return (
    <div className="flex min-h-full flex-col bg-surface-2">
      <div className="sticky top-0 z-[5]">
        <div className="flex h-11 items-center border-b border-subtle bg-surface-1 px-4">
          <ZilScriptToolbar
            editorRef={editorRef}
            comments={textComments}
            tick={tick}
            canComment={selectionTop !== null}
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
        <ReviewBar script={script} comments={comments} onNext={() => next()} onSend={onSend} />
      </div>

      <div className="flex flex-1 items-start justify-center gap-5 px-6 py-6">
        <article
          ref={page}
          className="relative w-full max-w-3xl min-w-96 rounded-md border border-subtle bg-surface-1 px-12 py-10"
        >
          <header className="space-y-1">
            <div className="flex items-center gap-2">
              <input
                value={script.code}
                onChange={(event) => update({ code: event.target.value })}
                aria-label={t("zil_scripts.code")}
                className="-ml-1 w-9 rounded-sm bg-transparent px-1 py-0.5 text-12 text-tertiary outline-none hover:bg-layer-1 focus:bg-layer-1"
              />
              {script.status !== "changes" && <StatusLine script={script} />}
            </div>
            <div className="flex w-full">
              <TextArea
                value={script.title}
                onChange={(event) => update({ title: event.target.value })}
                onKeyDown={(event) => {
                  // from the title, Enter goes to the text like in a doc
                  if (event.key !== "Enter" || event.metaKey || event.ctrlKey) return;
                  event.preventDefault();
                  editorRef.current?.focus("start");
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
          <aside className="w-72 flex-shrink-0" aria-label={t("zil_scripts.comments.title")}>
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
                const saved = await onComments({ add: { id: draft.id, text, quote: draft.quote } });
                if (saved) setDraft(null);
                return saved;
              }}
              onCancelDraft={cancelDraft}
              onReply={(id, text) => onComments({ add: { id: crypto.randomUUID(), text, parent: id } })}
              onResolve={(id) => {
                const quote = textComments.textOf(id);
                const ending = { by: author, at: new Date().toISOString(), quote };
                void onComments({ settle: id, to: { resolved: true, quote } }, (now) =>
                  now.map((item) => (item.id === id ? { ...item, resolved: ending } : item))
                );
                next(id);
              }}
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
