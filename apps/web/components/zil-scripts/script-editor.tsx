/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, CircleHelp, Eye, EyeOff, Plus, Trash2 } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { TextArea } from "@makeplane/propel/components/text-area";
import { DateSelect } from "@plane/blocks/property-select";
import { VideoReferences } from "@plane/blocks/video-references";
import { cn, getDate, renderFormattedPayloadDate } from "@plane/utils";
// services
import type { TZilScript, TZilScriptBox, TZilScriptDetails, TZilScriptPart } from "@/services/zil-scripts.service";

/** The same choices the brand's posts have as labels (network and format). */
const FORMATS = ["Reel", "Post", "Carrusel", "Historia"];
const NETWORKS = ["Instagram", "TikTok", "Facebook", "LinkedIn", "YouTube"];

const FIELD =
  "w-full rounded-md border-[0.5px] border-subtle-1 bg-layer-2 px-2 py-1 text-13 text-primary outline-none placeholder:text-placeholder focus:border-accent-strong";

/** What a script still needs before it can go to the client (the API checks the same). */
export function missingOf(script: TZilScript): ("title" | "publish_date" | "hook" | "voice")[] {
  const missing: ("title" | "publish_date" | "hook" | "voice")[] = [];
  // the suggested title counts, as in the API
  if (!script.title.trim() && !script.auto_title) missing.push("title");
  // a post without a date never shows on the calendar
  if (!script.publish_date) missing.push("publish_date");
  if (!script.parts[0]?.voice.trim()) missing.push("hook");
  else if (script.parts.some((part) => !part.voice.trim() && !part.screen.trim() && !part.visual.trim()))
    missing.push("voice");
  return missing;
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <div>
        <h3 className="text-13 font-medium text-tertiary">{title}</h3>
        {hint && <p className="text-12 text-placeholder">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

/** A row of choices as pills (one at a time; clicking the chosen one clears it). */
function Pills({ options, value, onChange }: { options: string[]; value: string; onChange: (value: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          onClick={() => onChange(value === option ? "" : option)}
          className={cn(
            "rounded-sm border px-2 py-0.5 text-12 transition-colors",
            value === option
              ? "border-accent-strong bg-accent-subtle text-accent-primary"
              : "border-subtle text-secondary hover:bg-layer-1"
          )}
        >
          {option}
        </button>
      ))}
    </div>
  );
}

type PartProps = {
  part: TZilScriptPart;
  first: boolean;
  last: boolean;
  onChange: (part: TZilScriptPart) => void;
  onMove: (step: -1 | 1) => void;
  onRemove: () => void;
};

/** One timed part, written the way the client reads it in the portal: name and time on the rail, what
 * is said big, then the on-screen text and the shot as "En pantalla:" and "Imagen:" lines. */
function PartEditor({ part, first, last, onChange, onMove, onRemove }: PartProps) {
  const { t } = useTranslation();
  const set = (field: keyof TZilScriptPart) => (value: string) => onChange({ ...part, [field]: value });
  return (
    <div className="group border-l-2 border-subtle py-0.5 pl-4 focus-within:border-accent-strong">
      <div className="flex items-center gap-2">
        <input
          value={part.label}
          data-focus-id={part.id}
          onChange={(event) => set("label")(event.target.value)}
          placeholder={t("zil_scripts.part_label")}
          aria-label={t("zil_scripts.part_label")}
          className="w-40 rounded-sm bg-transparent px-1 py-0.5 text-12 font-medium text-secondary outline-none placeholder:text-placeholder hover:bg-layer-1 focus:bg-layer-1"
        />
        <input
          value={part.time}
          onChange={(event) => set("time")(event.target.value)}
          placeholder="0–3 s"
          aria-label={t("zil_scripts.part_time")}
          className="w-20 rounded-sm bg-transparent px-1 py-0.5 text-12 text-tertiary outline-none placeholder:text-placeholder hover:bg-layer-1 focus:bg-layer-1"
        />
        <div className="ml-auto flex items-center gap-0.5 text-tertiary opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
          <button
            type="button"
            onClick={() => onMove(-1)}
            disabled={first}
            aria-label={t("zil_scripts.move_up")}
            className="rounded-sm p-1 hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
          >
            <ArrowUp className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onMove(1)}
            disabled={last}
            aria-label={t("zil_scripts.move_down")}
            className="rounded-sm p-1 hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
          >
            <ArrowDown className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={onRemove}
            aria-label={t("zil_scripts.remove_part")}
            className="rounded-sm p-1 hover:bg-layer-1 hover:text-danger-primary"
          >
            <Trash2 className="size-3.5" />
          </button>
        </div>
      </div>
      <div className="mt-1 space-y-1.5 pl-1">
        <div className="flex w-full">
          <TextArea
            value={part.voice}
            onChange={(event) => set("voice")(event.target.value)}
            placeholder={t("zil_scripts.voice_placeholder")}
            aria-label={t("zil_scripts.voice")}
            size="lg"
            surface="inline"
            autoResize
            rows={1}
          />
        </div>
        {(
          [
            ["screen", "zil_portal.scripts.part_on_screen", "zil_scripts.screen_placeholder"],
            ["visual", "zil_portal.scripts.part_visual", "zil_scripts.visual_placeholder"],
          ] as const
        ).map(([field, label, placeholder]) => (
          <div key={field} className="flex w-full items-start gap-1">
            <span className="flex-shrink-0 text-caption-md-regular leading-tight text-tertiary">{t(label)}:</span>
            <TextArea
              value={part[field]}
              onChange={(event) => set(field)(event.target.value)}
              placeholder={t(placeholder)}
              aria-label={t(label)}
              size="md"
              surface="inline"
              autoResize
              rows={1}
            />
          </div>
        ))}
      </div>
    </div>
  );
}

/** A box under the script (copy, references, production) with its "visible to the client" switch. */
function BoxEditor({
  kind,
  box,
  reactions,
  onChange,
}: {
  kind: TZilScriptBox;
  box: { text: string; client_visible: boolean };
  /** what the client thought of each reference video */
  reactions?: Record<string, "fire" | "like" | "doubt" | "dislike">;
  onChange: (box: { text: string; client_visible: boolean }) => void;
}) {
  const { t } = useTranslation();
  const placeholder = {
    copy: undefined,
    references: t("zil_scripts.references_placeholder"),
    production: t("zil_scripts.production_placeholder"),
  }[kind];
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <h4 className="text-13 text-secondary">{t(`zil_scripts.${kind}`)}</h4>
        <button
          type="button"
          onClick={() => onChange({ ...box, client_visible: !box.client_visible })}
          className={cn(
            "flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-11",
            box.client_visible ? "text-secondary hover:bg-layer-1" : "bg-layer-1 text-tertiary hover:bg-layer-1-hover"
          )}
        >
          {box.client_visible ? <Eye className="size-3" /> : <EyeOff className="size-3" />}
          {box.client_visible ? t("zil_scripts.visible_to_client") : t("zil_scripts.hidden_from_client")}
        </button>
      </div>
      <div className="flex w-full">
        <TextArea
          value={box.text}
          onChange={(event) => onChange({ ...box, text: event.target.value })}
          placeholder={placeholder}
          size="md"
          surface="field"
          autoResize
          rows={2}
        />
      </div>
      {kind === "references" && <VideoReferences lines={box.text.split("\n")} reactions={reactions} compact />}
    </div>
  );
}

type Props = {
  script: TZilScript;
  onChange: (script: TZilScript) => void;
};

/**
 * A script written straight in Ops, laid out like the page the client will read: number and title,
 * the details as pills, the goal, the script part by part, what to confirm, and the boxes under it.
 */
export function ZilScriptEditor({ script, onChange }: Props) {
  const { t } = useTranslation();
  const setDetails = (field: keyof TZilScriptDetails) => (value: string) =>
    onChange({ ...script, details: { ...script.details, [field]: value } });
  const setPart = (index: number) => (part: TZilScriptPart) =>
    onChange({ ...script, parts: script.parts.map((item, at) => (at === index ? part : item)) });
  const movePart = (index: number) => (step: -1 | 1) => {
    const parts = [...script.parts];
    const [moved] = parts.splice(index, 1);
    parts.splice(index + step, 0, moved);
    onChange({ ...script, parts });
  };
  // what was just added: its field takes the focus once it is on screen, so typing goes there
  const root = useRef<HTMLElement>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  useEffect(() => {
    if (!focusId) return;
    const field = root.current?.querySelector<HTMLElement>(`[data-focus-id="${focusId}"]`);
    if (!field) return;
    field.focus();
    setFocusId(null);
  }, [focusId, script.parts.length, script.questions.length]);
  const addPart = () => {
    const id = crypto.randomUUID();
    onChange({ ...script, parts: [...script.parts, { id, label: "", time: "", voice: "", screen: "", visual: "" }] });
    setFocusId(id);
  };
  const addQuestion = () => {
    const id = crypto.randomUUID();
    onChange({ ...script, questions: [...script.questions, { id, text: "" }] });
    setFocusId(id);
  };

  return (
    <article ref={root} className="mx-auto w-full max-w-3xl space-y-8 px-8 py-8">
      {/* number and title */}
      <header className="flex items-start gap-3">
        <input
          value={script.code}
          onChange={(event) => onChange({ ...script, code: event.target.value })}
          aria-label={t("zil_scripts.code")}
          className="mt-1.5 w-14 rounded-sm bg-transparent px-1 py-0.5 text-13 text-tertiary outline-none hover:bg-layer-1 focus:bg-layer-1"
        />
        <div className="flex w-full">
          <TextArea
            value={script.title}
            onChange={(event) => onChange({ ...script, title: event.target.value })}
            placeholder={script.auto_title || t("zil_scripts.title_placeholder")}
            aria-label={t("zil_scripts.title_placeholder")}
            size="2xl"
            surface="inline"
            autoResize
            rows={1}
          />
        </div>
      </header>

      {/* the script */}
      <Section title={t("zil_scripts.script")}>
        <div className="space-y-5">
          {script.parts.map((part, index) => (
            <PartEditor
              key={part.id}
              part={part}
              first={index === 0}
              last={index === script.parts.length - 1}
              onChange={setPart(index)}
              onMove={movePart(index)}
              onRemove={() => onChange({ ...script, parts: script.parts.filter((item) => item.id !== part.id) })}
            />
          ))}
        </div>
        <button
          type="button"
          onClick={addPart}
          className="flex items-center gap-1 rounded-sm px-1.5 py-1 text-13 text-secondary hover:bg-layer-1"
        >
          <Plus className="size-3.5" />
          {t("zil_scripts.add_part")}
        </button>
      </Section>

      {/* to confirm with the client */}
      <Section title={t("zil_scripts.questions")} hint={t("zil_scripts.questions_hint")}>
        {script.questions.length > 0 && (
          <ul className="space-y-2">
            {script.questions.map((question) => (
              <li key={question.id} className="flex items-center gap-2">
                <CircleHelp className="size-4 flex-shrink-0 text-warning-primary" aria-hidden="true" />
                <input
                  value={question.text}
                  data-focus-id={question.id}
                  onChange={(event) =>
                    onChange({
                      ...script,
                      questions: script.questions.map((item) =>
                        item.id === question.id ? { ...item, text: event.target.value } : item
                      ),
                    })
                  }
                  placeholder={t("zil_scripts.question_placeholder")}
                  className={FIELD}
                />
                <button
                  type="button"
                  onClick={() =>
                    onChange({ ...script, questions: script.questions.filter((item) => item.id !== question.id) })
                  }
                  aria-label={t("delete")}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                >
                  <Trash2 className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <button
          type="button"
          onClick={addQuestion}
          className="flex items-center gap-1 rounded-sm px-1.5 py-1 text-13 text-secondary hover:bg-layer-1"
        >
          <Plus className="size-3.5" />
          {t("zil_scripts.add_question")}
        </button>
      </Section>

      {/* the boxes under the script */}
      <div className="space-y-5 border-t border-subtle pt-6">
        {(["copy", "references", "production"] as const).map((kind) => (
          <BoxEditor
            key={kind}
            kind={kind}
            box={script.boxes[kind]}
            reactions={script.reference_reactions}
            onChange={(box) => onChange({ ...script, boxes: { ...script.boxes, [kind]: box } })}
          />
        ))}
      </div>

      {/* the sheet, last: once the script is written, Claude fills what was left empty */}
      <div className="border-t border-subtle pt-6">
        <Section title={t("zil_scripts.details")}>
          <div className="grid grid-cols-[7rem_1fr] items-center gap-x-4 gap-y-2.5">
            <span className="text-13 text-tertiary">{t("zil_scripts.format")}</span>
            <Pills options={FORMATS} value={script.details.format} onChange={setDetails("format")} />
            <span className="text-13 text-tertiary">{t("zil_scripts.network")}</span>
            <Pills options={NETWORKS} value={script.details.network} onChange={setDetails("network")} />
            <span className="text-13 text-tertiary">{t("zil_scripts.kind")}</span>
            <Pills
              options={[t("zil_scripts.paid"), t("zil_scripts.organic")]}
              value={
                script.details.kind === "paid"
                  ? t("zil_scripts.paid")
                  : script.details.kind === "organic"
                    ? t("zil_scripts.organic")
                    : ""
              }
              onChange={(value) =>
                setDetails("kind")(
                  value === t("zil_scripts.paid") ? "paid" : value === t("zil_scripts.organic") ? "organic" : ""
                )
              }
            />
            <span className="text-13 text-tertiary">{t("zil_scripts.duration")}</span>
            <input
              value={script.details.duration}
              onChange={(event) => setDetails("duration")(event.target.value)}
              placeholder={t("zil_scripts.duration_placeholder")}
              className={cn(FIELD, "w-28")}
            />
            <span className="text-13 text-tertiary">{t("zil_scripts.speaker")}</span>
            <input
              value={script.details.speaker}
              onChange={(event) => setDetails("speaker")(event.target.value)}
              placeholder={t("zil_scripts.speaker_placeholder")}
              className={cn(FIELD, "w-60")}
            />
            <span className="text-13 text-tertiary">{t("zil_scripts.publish_date")}</span>
            <div className="w-fit">
              <DateSelect
                value={getDate(script.publish_date) ?? null}
                onChange={(date) =>
                  onChange({ ...script, publish_date: date ? (renderFormattedPayloadDate(date) ?? null) : null })
                }
                variant="pill-md"
                clearable
                placeholder={t("zil_scripts.publish_date")}
              />
            </div>
            <span className="self-start pt-1.5 text-13 text-tertiary">{t("zil_scripts.objective")}</span>
            <div className="flex w-full">
              <TextArea
                value={script.objective}
                onChange={(event) => onChange({ ...script, objective: event.target.value })}
                placeholder={t("zil_scripts.objective_placeholder")}
                size="md"
                surface="field"
                autoResize
                rows={1}
              />
            </div>
          </div>
        </Section>
      </div>
    </article>
  );
}
