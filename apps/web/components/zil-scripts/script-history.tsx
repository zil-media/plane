/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { History, MessageSquare, RotateCcw, Send, X } from "lucide-react";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { VIDEO_REACTIONS } from "@plane/blocks/video-references";
import { cn } from "@plane/utils";
// services
import { ZilScriptsService } from "@/services/zil-scripts.service";
import type { TZilScript, TZilScriptComment, TZilScriptVersion } from "@/services/zil-scripts.service";
// local imports
import { commentsOf } from "./script-document";

const service = new ZilScriptsService();

const when = (iso: string, locale: string) =>
  new Date(iso).toLocaleString(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

type TContent = TZilScriptVersion["content"];

/** Whether a part changed against the copy before (new, or what is said / read / shown is different). */
const partChange = (part: TContent["parts"][number], before?: TContent) => {
  if (!before) return null;
  const was = (before.parts ?? []).find((item) => item.id === part.id);
  if (!was) return "new";
  return (["voice", "screen", "visual"] as const).some((field) => (was[field] ?? "") !== (part[field] ?? ""))
    ? "changed"
    : null;
};

/** A tag that says something changed in this version. */
function ChangeTag({ kind }: { kind: "new" | "changed" }) {
  const { t } = useTranslation();
  return (
    <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 text-11 font-medium text-accent-primary">
      {kind === "new" ? t("zil_scripts.history.new_part") : t("zil_scripts.history.changed")}
    </span>
  );
}

/**
 * The text of one copy of the script, read-only and clean: title, goal, the parts (what is said, what reads
 * on screen, what is shown) and what is left to confirm with the client. With `before`, the parts that
 * changed against it are marked as a whole (never word by word), like a doc's version history.
 */
export function ZilScriptContentView({
  content,
  before,
  showTitle = true,
}: {
  content: TContent;
  before?: TContent;
  showTitle?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <>
      {showTitle && (
        <div className="flex flex-wrap items-center gap-2">
          {/* an untitled script goes by the title Claude suggested for it */}
          <h2 className="text-20 font-medium text-primary">{content.title || content.auto_title}</h2>
          {before && (before.title || before.auto_title) !== (content.title || content.auto_title) && (
            <ChangeTag kind="changed" />
          )}
        </div>
      )}
      {content.objective && (
        <p className="text-13 text-secondary">
          <span className="text-tertiary">{t("zil_scripts.objective")}: </span>
          {content.objective}
          {before && before.objective !== content.objective && (
            <span className="ml-2">
              <ChangeTag kind="changed" />
            </span>
          )}
        </p>
      )}
      <div className="space-y-4">
        {(content.parts ?? []).map((part) => {
          const change = partChange(part, before);
          return (
            <div key={part.id} className={cn("-mx-3 px-3 py-1", change && "rounded-md bg-accent-subtle/40 py-2")}>
              <p className="flex items-center gap-2 text-12 font-medium text-tertiary">
                <span>
                  {part.label}
                  {part.time && ` · ${part.time}`}
                </span>
                {change && <ChangeTag kind={change} />}
              </p>
              {part.voice && (
                <p className="mt-1 text-14 leading-relaxed whitespace-pre-wrap text-primary">{part.voice}</p>
              )}
              {part.screen && (
                <p className="mt-1 text-13 text-secondary">
                  <span className="text-tertiary">{t("zil_scripts.screen")}: </span>
                  {part.screen}
                </p>
              )}
              {part.visual && (
                <p className="mt-1 text-13 text-secondary">
                  <span className="text-tertiary">{t("zil_scripts.visual")}: </span>
                  {part.visual}
                </p>
              )}
            </div>
          );
        })}
      </div>
      {(content.questions ?? []).length > 0 && (
        <ul className="space-y-1">
          {(content.questions ?? []).map((question) => (
            <li key={question.id} className="text-13 text-secondary">
              {t("zil_scripts.questions")}: {question.text}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** One copy of the script in the history: its text and, on a copy sent to the client, what they said. */
function VersionView({
  version,
  before,
  showChanges,
  comments,
}: {
  version: TZilScriptVersion;
  /** the script's comments: how what the client asked for on this copy ended */
  comments: TZilScriptComment[];
  before?: TZilScriptVersion;
  showChanges: boolean;
}) {
  const { t, currentLocale } = useTranslation();
  const feedback = version.feedback ?? {};
  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 px-8 py-6">
      <ZilScriptContentView content={version.content} before={showChanges ? before?.content : undefined} />
      {(["copy", "references", "production"] as const).map((box) => {
        const text = version.content.boxes?.[box]?.text;
        if (!text) return null;
        const changed = showChanges && before && before.content.boxes?.[box]?.text !== text;
        return (
          <section key={box} className="space-y-1">
            <h3 className="flex items-center gap-2 text-12 font-medium text-tertiary">
              {t(`zil_scripts.${box}`)}
              {changed && <ChangeTag kind="changed" />}
            </h3>
            <p className="text-13 break-words whitespace-pre-wrap text-secondary">{text}</p>
          </section>
        );
      })}
      {version.kind === "sent" &&
      (feedback.comments?.length || feedback.answers?.length || feedback.reactions?.length || feedback.reason) ? (
        <section className="space-y-2 rounded-md border border-subtle bg-layer-1 p-4">
          <h3 className="flex items-center gap-1.5 text-13 font-medium text-primary">
            <MessageSquare className="size-4" aria-hidden="true" />
            {t("zil_scripts.history.client_said", { version: version.number ?? 1 })}
          </h3>
          {feedback.comments?.map((comment) => {
            const ending = comments.find(
              (item) => item.version === version.number && item.quote === comment.quote && item.text === comment.text
            )?.resolved;
            return (
              <div
                key={`${comment.part_id}-${comment.quote}-${comment.text}`}
                className="space-y-1 text-13 text-secondary"
              >
                <p>
                  <span className="font-medium text-primary">«{comment.quote}»</span> {comment.text}
                </p>
                {ending && (
                  <div className="rounded-sm bg-success-subtle px-2 py-1.5">
                    <p className="text-12 text-success-primary">
                      {t("zil_scripts.comments.resolved_by", {
                        author: ending.by,
                        date: when(ending.at, currentLocale),
                      })}
                    </p>
                    {ending.quote !== comment.quote && <p>{ending.quote || t("zil_scripts.comments.text_removed")}</p>}
                  </div>
                )}
              </div>
            );
          })}
          {feedback.answers?.map((answer) => (
            <p key={answer.question} className="text-13 text-secondary">
              <span className="font-medium text-primary">{answer.question}</span> {answer.answer}
            </p>
          ))}
          {feedback.reactions?.map((item) => (
            <p key={item.link} className="flex min-w-0 items-center gap-1.5 text-13 text-secondary">
              <span>{VIDEO_REACTIONS.find((r) => r.key === item.reaction)?.emoji}</span>
              <span className="shrink-0">{t(`zil_video.reaction.${item.reaction}`)}:</span>
              <a
                href={item.link}
                target="_blank"
                rel="noopener noreferrer"
                className="truncate text-accent-primary underline"
              >
                {item.link}
              </a>
            </p>
          ))}
          {feedback.reason && <p className="text-13 text-secondary">{feedback.reason}</p>}
        </section>
      ) : null}
    </div>
  );
}

type Props = {
  workspaceSlug: string;
  projectId: string;
  batchId: string;
  script: TZilScript;
  onClose: () => void;
  /** saves what is on screen; whether it did: without it, restoring would lose it */
  onBeforeRestore: () => Promise<boolean>;
  onRestored: (script: TZilScript) => void;
};

/**
 * The script's history, like a doc's: on the right every copy (the ones sent to the client, v1, v2…,
 * and each person's stretches of work, with who and when); in the middle the picked one with what
 * changed against the one before (marked as whole parts), and "Restaurar esta versión".
 */
export function ZilScriptHistory(props: Props) {
  const { workspaceSlug, projectId, batchId, script, onClose, onBeforeRestore, onRestored } = props;
  const { t, currentLocale } = useTranslation();
  const { data, mutate } = useSWR(`ZIL_SCRIPT_VERSIONS_${script.id}`, () =>
    service.versions(workspaceSlug, projectId, batchId, script.id)
  );
  const [picked, setPicked] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [showChanges, setShowChanges] = useState(true);
  const versions = data?.versions ?? [];
  const version =
    versions.find((item) => item.id === picked) ?? versions.find((item) => item.kind !== "aside") ?? versions[0];
  // what this version changed: a copy sent to the client against the one sent before it (v2 against
  // v1); a stretch of work against whatever came right before it
  const older = (version ? versions.slice(versions.indexOf(version) + 1) : []).filter((item) => item.kind !== "aside");
  const before = version?.kind === "sent" ? older.find((item) => item.kind === "sent") : older[0];
  useEffect(() => setPicked(null), [script.id]);

  const restore = async () => {
    if (!version) return;
    setRestoring(true);
    if (!(await onBeforeRestore())) {
      setRestoring(false);
      setConfirming(false);
      setToast({ type: "error", title: t("zil_scripts.history.restore_unsaved") });
      return;
    }
    try {
      const restored = await service.restoreVersion(workspaceSlug, projectId, batchId, script.id, version.id);
      onRestored(restored);
      await mutate();
      setConfirming(false);
      setToast({ type: "success", title: t("zil_scripts.history.restored") });
      onClose();
    } catch {
      setToast({ type: "error", title: t("zil_scripts.load_error") });
    } finally {
      setRestoring(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 overflow-hidden">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-shrink-0 flex-wrap items-center gap-3 border-b border-subtle px-6 py-2.5">
          <History className="size-4 text-tertiary" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate text-13 text-secondary">
            {version
              ? version.kind === "sent"
                ? t("zil_scripts.history.sent_title", { version: version.number ?? 1 })
                : t(version.kind === "aside" ? "zil_scripts.history.aside_title" : "zil_scripts.history.edit_title", {
                    author: version.author ?? "—",
                  })
              : t("zil_scripts.history.title")}
          </span>
          {version && before && (
            <label className="flex cursor-pointer items-center gap-1.5 text-13 text-secondary">
              <input
                type="checkbox"
                checked={showChanges}
                onChange={(event) => setShowChanges(event.target.checked)}
                className="accent-(--color-accent-primary)"
              />
              {t("zil_scripts.history.show_changes")}
            </label>
          )}
          {version && (
            <Button
              variant="secondary"
              size="lg"
              stretch="auto"
              icon={<RotateCcw className="size-3.5" />}
              label={t("zil_scripts.history.restore")}
              onClick={() => setConfirming(true)}
            />
          )}
          <Button
            variant="ghost"
            size="lg"
            stretch="auto"
            icon={<X className="size-3.5" />}
            label={t("zil_scripts.history.back")}
            onClick={onClose}
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {!data ? (
            <Loader className="space-y-3 p-6">
              <Loader.Item height="30px" />
              <Loader.Item height="160px" />
            </Loader>
          ) : version ? (
            <VersionView version={version} before={before} showChanges={showChanges} comments={commentsOf(script)} />
          ) : (
            <p className="p-6 text-13 text-tertiary">{t("zil_scripts.history.empty")}</p>
          )}
        </div>
      </div>
      <aside className="flex w-72 flex-shrink-0 flex-col border-l border-subtle">
        <p className="px-4 pt-4 pb-2 text-12 font-medium text-tertiary">{t("zil_scripts.history.title")}</p>
        <ul className="flex-1 overflow-y-auto pb-2">
          {versions.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => setPicked(item.id)}
                className={cn(
                  "w-full px-4 py-2 text-left",
                  item.id === version?.id ? "bg-layer-1" : "hover:bg-layer-1"
                )}
              >
                <p className="flex items-center gap-1.5 text-13 text-primary">
                  {item.kind === "sent" && <Send className="size-3 text-accent-primary" aria-hidden="true" />}
                  {item.kind === "sent"
                    ? t("zil_scripts.history.sent_item", { version: item.number ?? 1 })
                    : when(item.updated_at, currentLocale)}
                </p>
                <p className="text-11 text-tertiary">
                  {item.kind === "sent" ? when(item.created_at, currentLocale) : item.author}
                  {item.kind === "aside" && ` · ${t("zil_scripts.history.aside")}`}
                  {item.kind === "sent" && item.feedback?.decision
                    ? ` · ${t(`zil_scripts.status.${item.feedback.decision}`)}`
                    : ""}
                </p>
              </button>
            </li>
          ))}
        </ul>
      </aside>
      <ConfirmDialog
        isOpen={confirming}
        variant="primary"
        title={t("zil_scripts.history.restore_title")}
        content={t("zil_scripts.history.restore_text")}
        primaryButtonText={{ default: t("zil_scripts.history.restore"), loading: t("zil_scripts.saving") }}
        secondaryButtonText={t("cancel")}
        isSubmitting={restoring}
        handleClose={() => !restoring && setConfirming(false)}
        handleSubmit={() => void restore()}
      />
    </div>
  );
}
