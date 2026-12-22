/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { Copy, Download, FileUp, Loader2, Sparkles, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { TextArea } from "@makeplane/propel/components/text-area";
import { setToast } from "@plane/blocks/toast";
import { renderFormattedDate } from "@plane/utils";
// hooks
import { useFileSize } from "@/hooks/use-file-size";
// services
import { ZilScriptsService } from "@/services/zil-scripts.service";
import type { TZilImportedBatch, TZilScriptDraft, TZilScriptImport } from "@/services/zil-scripts.service";
// local imports
import { EMPTY_DRAFT, readImportDraft, saveImportDraft } from "./import-draft";
import type { TZilImportDraft } from "./import-draft";

const service = new ZilScriptsService();
const ACCEPT = ".docx,.pdf,.txt,.md";
// how often the panel asks whether Claude finished sorting the document
const POLL_MS = 2500;
// answers after which it's taking longer than usual (a minute) and going on without Claude is offered
const SLOW_POLLS = 24;
// answers missed in a row (a deploy, no connection) before it stops asking: about three minutes
const MAX_MISSES = 60;

/** Why sorting a document failed, as the API names it, or what the browser saw. */
type TFailure = { status?: number; data?: { code?: string } } | undefined;

type Props = {
  workspaceSlug: string;
  projectId: string;
  userId: string | undefined;
  isOpen: boolean;
  onClose: () => void;
  onCreate: (data: { title: string; scripts: TZilScriptDraft[]; import_id: string }) => Promise<TZilImportedBatch>;
  /** shows the new tab, once the import is over: a brand's first tab mounts this dialog anew, and what
   * it reads then must not be the import that was just saved */
  onCreated: (batch: TZilImportedBatch) => Promise<void>;
  /** the tab's name when the document doesn't say (the month after the last tab) */
  suggestedTitle: string;
};

/**
 * "Importar guiones": the team pastes a whole document of scripts, or uploads it, and gets one script
 * per piece with Hook, Cuerpo and Cierre, the ficha, the date and the client's questions in place.
 * The template Claude fills ("Instrucciones para Claude") reads at once and word for word.
 * What they pasted and what came out of it stay (import-draft) until the tab is created.
 */
export function ZilImportScriptsModal({
  workspaceSlug,
  projectId,
  userId,
  isOpen,
  onClose,
  onCreate,
  onCreated,
  suggestedTitle,
}: Props) {
  const { t } = useTranslation();
  const { maxFileSize } = useFileSize();
  const [draft, setDraft] = useState(() => readImportDraft(userId, projectId));
  const latest = useRef(draft);
  // an import sent before a reload: its status says where it is
  const [job, setJob] = useState<Pick<TZilScriptImport, "id" | "status" | "batch_title" | "scripts" | "plain"> | null>(
    () =>
      draft.importId ? { id: draft.importId, status: "working", batch_title: "", scripts: [], plain: false } : null
  );
  // a file whose text isn't in the box (a PDF, or one that didn't get there), to send it again
  const [file, setFile] = useState<File | null>(null);
  const [starting, setStarting] = useState(false);
  const [polls, setPolls] = useState(0);
  const [misses, setMisses] = useState(0);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const { text } = draft;

  // written at once, not in an effect: an expired session leaves the page on the next request
  const keep = (change: Partial<TZilImportDraft>) => {
    latest.current = { ...latest.current, ...change };
    saveImportDraft(userId, projectId, latest.current);
    setDraft(latest.current);
  };
  useEffect(() => {
    keep({ open: isOpen });
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  const fail = (code: string) =>
    setError(t(`zil_scripts.import.error_${code}`, { size: Math.floor(maxFileSize / 1024 / 1024) }));

  const settle = (next: TZilScriptImport) => {
    setJob(next);
    if (next.status !== "failed") return;
    keep({ importId: null });
    fail(next.error || "claude");
  };

  // Claude sorts a free-form document in the background: ask until it's done
  useEffect(() => {
    if (!job || job.status !== "working") return;
    let current = true;
    const timer = window.setTimeout(async () => {
      try {
        const next = await service.importStatus(workspaceSlug, projectId, job.id);
        if (!current) return;
        setMisses(0);
        setPolls(polls + 1);
        settle(next);
      } catch (failure) {
        if (!current) return;
        if ((failure as TFailure)?.status === 404) {
          setJob(null);
          keep({ importId: null });
          fail("expired");
        } else if (misses + 1 >= MAX_MISSES) {
          // Ops still has it: "Ordenar guiones" goes back to asking for it
          setJob({ ...job, status: "failed" });
          fail("network");
        } else setMisses(misses + 1);
      }
    }, POLL_MS);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [job, misses, workspaceSlug, projectId]);

  const start = async (input: { text: string; plain?: boolean } | { file: File }) => {
    setError(null);
    setMisses(0);
    setPolls(0);
    // over this the server doesn't even read it
    if ("file" in input && input.file.size > maxFileSize) {
      setFile(null);
      return fail("too_big");
    }
    if ("text" in input && new Blob([input.text]).size > maxFileSize) return fail("too_long");
    setStarting(true);
    try {
      const { text: read, ...next } = await service.startImport(workspaceSlug, projectId, input);
      keep({ importId: next.id, title: null, removed: [], ...(read ? { text: read } : {}) });
      // from here a Word or text file is its text in the box
      if (read) setFile(null);
      settle(next);
    } catch (failure) {
      const { status, data } = (failure as TFailure) ?? {};
      setJob(null);
      keep({ importId: null });
      // a file Ops can't take is let go, so what's in the box can be sorted; no answer keeps it to try again
      if (status === 413 || data?.code) setFile(null);
      if (status === 413) fail("file" in input ? "too_big" : "too_long");
      else fail(data?.code || "network");
    } finally {
      setStarting(false);
    }
  };

  const sort = () => {
    if (job?.status === "failed" && draft.importId) {
      // the connection dropped while it was being sorted
      setError(null);
      setMisses(0);
      setJob({ ...job, status: "working" });
      return;
    }
    void start(file ? { file } : { text });
  };

  const instructions = async (mode: "copy" | "download") => {
    try {
      const template = await service.importTemplate(workspaceSlug, projectId);
      if (mode === "copy") {
        await navigator.clipboard.writeText(template.text);
        setToast({ type: "success", title: t("zil_scripts.import.instructions_copied") });
        return;
      }
      const url = URL.createObjectURL(new Blob([template.text], { type: "text/markdown;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = template.filename;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setToast({ type: "error", title: t("zil_scripts.import.instructions_error") });
    }
  };

  const working = starting || job?.status === "working";
  const preview = !starting && job?.status === "done";
  const title = draft.title ?? (job?.batch_title || suggestedTitle);
  const rows = (job?.scripts ?? [])
    .map((script, at) => ({ script, at }))
    .filter(({ at }) => !draft.removed.includes(at));
  // Claude failed or is taking long: the document can go in as it is
  const withoutClaude = !preview && !file && !!text.trim() && (working ? !starting && polls >= SLOW_POLLS : !!error);

  const create = async () => {
    if (!job || creating) return;
    if (!title.trim()) return setError(t("zil_scripts.batch_name_required"));
    setError(null);
    setCreating(true);
    try {
      const batch = await onCreate({
        title: title.trim(),
        scripts: rows.map(({ script }) => script),
        import_id: job.id,
      });
      keep(EMPTY_DRAFT);
      setJob(null);
      setFile(null);
      onClose();
      await onCreated(batch);
    } catch {
      setError(t("zil_scripts.import.create_error"));
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open && !creating) onClose();
      }}
    >
      <DialogContent size="lg">
        {/* as tall as the dialog leaves it: a height of its own pushed the buttons out of the window */}
        <div className="flex min-h-0 flex-col">
          <div className="space-y-1 p-5 pb-3">
            <h3 className="text-16 font-medium text-primary">{t("zil_scripts.import.title")}</h3>
            <p className="text-13 text-secondary">
              {!preview
                ? t("zil_scripts.import.text")
                : job?.plain
                  ? t("zil_scripts.import.plain_text")
                  : t("zil_scripts.import.preview_text")}
            </p>
          </div>

          {!preview && (
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 pb-4">
              <div className="flex w-full rounded-md border border-subtle">
                <TextArea
                  value={text}
                  onChange={(event) => {
                    // another document: whatever the last one was sent as is over
                    keep({ text: event.target.value, importId: null });
                    setJob(null);
                    setFile(null);
                    setError(null);
                  }}
                  placeholder={t("zil_scripts.import.paste_placeholder")}
                  aria-label={t("zil_scripts.import.paste_label")}
                  size="md"
                  surface="field"
                  rows={12}
                  disabled={working}
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInput}
                  type="file"
                  accept={ACCEPT}
                  className="hidden"
                  onChange={(event) => {
                    const chosen = event.target.files?.[0];
                    event.target.value = "";
                    if (!chosen) return;
                    setFile(chosen);
                    void start({ file: chosen });
                  }}
                />
                <Button
                  variant="secondary"
                  size="lg"
                  stretch="auto"
                  icon={<FileUp className="size-3.5" />}
                  label={t("zil_scripts.import.upload")}
                  disabled={working}
                  onClick={() => fileInput.current?.click()}
                />
                <span className="text-12 text-tertiary">{file?.name ?? t("zil_scripts.import.upload_hint")}</span>
              </div>
              {/* B: the team asks Claude in their own chat, with the template, and pastes the answer here */}
              <div className="space-y-2 rounded-md border border-subtle bg-layer-1 p-4">
                <div className="flex items-center gap-2 text-13 font-medium text-primary">
                  <Sparkles className="size-3.5" />
                  {t("zil_scripts.import.claude_title")}
                </div>
                <p className="text-13 text-secondary">{t("zil_scripts.import.claude_text")}</p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    size="lg"
                    stretch="auto"
                    icon={<Copy className="size-3.5" />}
                    label={t("zil_scripts.import.copy_instructions")}
                    onClick={() => void instructions("copy")}
                  />
                  <Button
                    variant="ghost"
                    size="lg"
                    stretch="auto"
                    icon={<Download className="size-3.5" />}
                    label={t("zil_scripts.import.download_template")}
                    onClick={() => void instructions("download")}
                  />
                </div>
              </div>
            </div>
          )}

          {preview && (
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 pb-4">
              <label className="block space-y-1">
                <span className="text-13 text-tertiary">{t("zil_scripts.batch_name")}</span>
                <InputGroup size="md">
                  <Input
                    size="md"
                    value={title}
                    onChange={(event) => {
                      keep({ title: event.target.value });
                      setError(null);
                    }}
                    placeholder={suggestedTitle || t("zil_scripts.batch_name_placeholder")}
                    autoComplete="off"
                  />
                </InputGroup>
              </label>
              <ul className="divide-y divide-subtle rounded-md border border-subtle">
                {rows.map(({ script, at }, row) => (
                  <DraftRow
                    key={at}
                    code={String(row + 1).padStart(2, "0")}
                    script={script}
                    onRemove={() => keep({ removed: [...draft.removed, at] })}
                  />
                ))}
              </ul>
            </div>
          )}

          {error && <p className="px-5 pb-3 text-13 text-danger-primary">{error}</p>}
          {working && !starting && (
            <p className="px-5 pb-3 text-13 text-secondary">
              {misses > 0
                ? t("zil_scripts.import.reconnecting")
                : withoutClaude
                  ? t("zil_scripts.import.slow")
                  : t("zil_scripts.import.working_hint")}
            </p>
          )}
          <div className="flex items-center justify-end gap-2 border-t border-subtle p-4">
            {working && (
              <span className="mr-auto flex items-center gap-2 text-13 text-secondary">
                <Loader2 className="size-3.5 animate-spin" />
                {t("zil_scripts.import.working")}
              </span>
            )}
            {preview ? (
              <>
                <Button
                  variant="secondary"
                  size="lg"
                  stretch="auto"
                  type="button"
                  label={t("zil_scripts.import.back")}
                  disabled={creating}
                  onClick={() => {
                    setJob(null);
                    keep({ importId: null, title: null, removed: [] });
                    setError(null);
                  }}
                />
                <Button
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  loading={creating}
                  disabled={rows.length === 0}
                  label={t("zil_scripts.import.create", { count: rows.length })}
                  onClick={() => void create()}
                />
              </>
            ) : (
              <>
                <Button
                  variant="secondary"
                  size="lg"
                  stretch="auto"
                  type="button"
                  label={t("cancel")}
                  onClick={onClose}
                />
                {withoutClaude && (
                  <Button
                    variant="secondary"
                    size="lg"
                    stretch="auto"
                    label={t("zil_scripts.import.without_claude")}
                    onClick={() => void start({ text, plain: true })}
                  />
                )}
                <Button
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  loading={working}
                  disabled={working || (!text.trim() && !file && !draft.importId)}
                  label={t("zil_scripts.import.sort")}
                  onClick={sort}
                />
              </>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** One script of the preview: what Ops read, so a wrong split shows before anything is created. */
function DraftRow({ code, script, onRemove }: { code: string; script: TZilScriptDraft; onRemove: () => void }) {
  const { t } = useTranslation();
  const hook = script.parts[0]?.voice || script.parts[0]?.screen || "";
  const facts = [script.details.format, script.details.network, script.details.duration].filter(Boolean);
  return (
    <li className="flex gap-3 px-4 py-3">
      <span className="w-6 flex-shrink-0 pt-0.5 text-11 text-tertiary">{code}</span>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <span className={script.title ? "text-13 font-medium text-primary" : "text-13 text-placeholder"}>
            {script.title || t("zil_scripts.untitled")}
          </span>
          <span className={script.publish_date ? "text-12 text-secondary" : "text-12 text-danger-primary"}>
            {script.publish_date ? renderFormattedDate(script.publish_date) : t("zil_scripts.import.no_date")}
          </span>
        </div>
        {hook && <p className="line-clamp-2 text-13 text-secondary">{hook}</p>}
        <div className="flex flex-wrap gap-1">
          {facts.map((fact) => (
            <span key={fact} className="rounded-sm border border-subtle px-1.5 text-11 text-tertiary">
              {fact}
            </span>
          ))}
          <span className="rounded-sm border border-subtle px-1.5 text-11 text-tertiary">
            {script.parts.map((part) => part.label).join(" · ")}
          </span>
          {script.questions.length > 0 && (
            <span className="rounded-sm border border-subtle px-1.5 text-11 text-tertiary">
              {t("zil_scripts.import.questions", { count: script.questions.length })}
            </span>
          )}
        </div>
      </div>
      <button
        type="button"
        onClick={onRemove}
        aria-label={t("zil_scripts.import.remove")}
        className="h-fit rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
      >
        <X className="size-3.5" />
      </button>
    </li>
  );
}
