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
// services
import { ZilScriptsService } from "@/services/zil-scripts.service";
import type { TZilScriptDraft, TZilScriptImport } from "@/services/zil-scripts.service";

const service = new ZilScriptsService();
const ACCEPT = ".docx,.pdf,.txt,.md";
// how often the panel asks whether Claude finished sorting the document
const POLL_MS = 2500;

/** A script of the preview, with a key of its own (the team removes rows) */
type TRow = TZilScriptDraft & { key: string };

type Props = {
  workspaceSlug: string;
  projectId: string;
  isOpen: boolean;
  onClose: () => void;
  onCreate: (data: { title: string; scripts: TZilScriptDraft[] }) => Promise<void>;
  /** the name it hints at when the document doesn't say (the month after the last tab) */
  suggestedTitle: string;
};

/**
 * "Importar guiones": the team pastes a whole document of scripts, or uploads it, and gets one script
 * per piece with Hook, Cuerpo and Cierre, the ficha, the date and the client's questions in place.
 * The template Claude fills ("Instrucciones para Claude") reads at once and word for word.
 */
export function ZilImportScriptsModal({ workspaceSlug, projectId, isOpen, onClose, onCreate, suggestedTitle }: Props) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [job, setJob] = useState<TZilScriptImport | null>(null);
  const [starting, setStarting] = useState(false);
  const [title, setTitle] = useState("");
  const [scripts, setScripts] = useState<TRow[]>([]);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const reset = () => {
    setText("");
    setJob(null);
    setTitle("");
    setScripts([]);
    setError(null);
  };
  const close = () => {
    reset();
    onClose();
  };

  const settle = (next: TZilScriptImport) => {
    setJob(next);
    if (next.status === "done") {
      setScripts(next.scripts.map((script) => ({ ...script, key: crypto.randomUUID() })));
      setTitle(next.batch_title);
    }
    if (next.status === "failed") setError(t(`zil_scripts.import.error_${next.error || "claude"}`));
  };

  // Claude sorts a free-form document in the background: ask until it's done
  useEffect(() => {
    if (!job || job.status !== "working") return;
    const timer = window.setTimeout(() => {
      service
        .importStatus(workspaceSlug, projectId, job.id)
        .then(settle)
        .catch(() => setJob({ ...job, status: "failed", error: "claude" }));
    }, POLL_MS);
    return () => window.clearTimeout(timer);
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [job, workspaceSlug, projectId]);

  const start = async (input: { text: string } | { file: File }) => {
    setError(null);
    setStarting(true);
    try {
      settle(await service.startImport(workspaceSlug, projectId, input));
    } catch (failure) {
      const code = (failure as { code?: string } | undefined)?.code;
      setError(t(`zil_scripts.import.error_${code || "claude"}`));
    } finally {
      setStarting(false);
    }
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

  const create = async () => {
    if (!title.trim()) return setError(t("zil_scripts.batch_name_required"));
    setCreating(true);
    try {
      await onCreate({ title: title.trim(), scripts: scripts.map(({ key: _key, ...script }) => script) });
      close();
    } catch {
      setError(t("zil_scripts.import.create_error"));
    } finally {
      setCreating(false);
    }
  };

  const working = starting || job?.status === "working";
  const preview = job?.status === "done";

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent size="lg">
        <div className="flex max-h-[85vh] flex-col">
          <div className="space-y-1 p-5 pb-3">
            <h3 className="text-16 font-medium text-primary">{t("zil_scripts.import.title")}</h3>
            <p className="text-13 text-secondary">
              {preview ? t("zil_scripts.import.preview_text") : t("zil_scripts.import.text")}
            </p>
          </div>

          {!preview && (
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 pb-4">
              <div className="flex w-full rounded-md border border-subtle">
                <TextArea
                  value={text}
                  onChange={(event) => {
                    setText(event.target.value);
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
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) void start({ file });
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
                <span className="text-12 text-tertiary">{t("zil_scripts.import.upload_hint")}</span>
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
                      setTitle(event.target.value);
                      setError(null);
                    }}
                    placeholder={suggestedTitle || t("zil_scripts.batch_name_placeholder")}
                    autoComplete="off"
                  />
                </InputGroup>
              </label>
              <ul className="divide-y divide-subtle rounded-md border border-subtle">
                {scripts.map((script, at) => (
                  <DraftRow
                    key={script.key}
                    code={String(at + 1).padStart(2, "0")}
                    script={script}
                    onRemove={() => setScripts((now) => now.filter((row) => row.key !== script.key))}
                  />
                ))}
              </ul>
            </div>
          )}

          {error && <p className="px-5 pb-3 text-13 text-danger-primary">{error}</p>}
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
                  onClick={() => {
                    setJob(null);
                    setError(null);
                  }}
                />
                <Button
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  loading={creating}
                  disabled={scripts.length === 0}
                  label={t("zil_scripts.import.create", { count: scripts.length })}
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
                  onClick={close}
                />
                <Button
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  loading={working}
                  disabled={working || !text.trim()}
                  label={t("zil_scripts.import.sort")}
                  onClick={() => void start({ text })}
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
