/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import type { ReactNode } from "react";
import { pickBy } from "lodash-es";
import { v4 as uuidv4 } from "uuid";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { TextArea } from "@makeplane/propel/components/text-area";
import { cn, renderFormattedPayloadDate } from "@plane/utils";
import type { useZilKnowledge } from "@/hooks/use-zil-brands";
import { ZIL_KNOWLEDGE_TOPICS } from "@/services/zil-brand.service";
import type { TZilKnowledge, TZilKnowledgeTopic } from "@/services/zil-brand.service";

type TTranslate = ReturnType<typeof useTranslation>["t"];

const ERRORS: Record<string, string> = {
  knowledge_closed: "zil_brand.knowledge.error_closed",
  knowledge_missing: "zil_brand.knowledge.error_closed",
  written_by_person: "zil_brand.knowledge.error_person",
  quote_missing: "zil_brand.knowledge.error_quote",
  quote_not_found: "zil_brand.knowledge.error_quote",
  quote_ambiguous: "zil_brand.knowledge.error_quote",
};

/** Why a change to what is known of the brand wasn't saved, for the person. */
export const knowledgeError = (t: TTranslate, failure: unknown) =>
  t(ERRORS[(failure as { code?: string } | undefined)?.code ?? ""] ?? "zil_brand.knowledge.error");

/** What is known of the brand by topic, one at a time (picking it again clears it when it can be). */
export function TopicPills({
  topics,
  value,
  onChange,
}: {
  topics: { key: TZilKnowledgeTopic; count?: number }[];
  value: TZilKnowledgeTopic | null;
  onChange: (topic: TZilKnowledgeTopic) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap gap-1">
      {topics.map(({ key, count }) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={cn(
            "rounded-sm border px-2 py-0.5 text-12 transition-colors",
            value === key ? "border-strong bg-layer-1 text-primary" : "border-subtle text-secondary hover:bg-layer-1"
          )}
        >
          {t(`zil_brand.knowledge.topic.${key}`)}
          {count !== undefined && <span className="ml-1 text-tertiary">{count}</span>}
        </button>
      ))}
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-13 text-tertiary">{label}</span>
      {children}
    </label>
  );
}

function Text(props: {
  value: string;
  onChange: (value: string) => void;
  rows: number;
  maxLength: number;
  placeholder?: string;
}) {
  return (
    <div className="flex w-full rounded-md border border-subtle">
      <TextArea
        size="md"
        surface="field"
        autoResize
        maxRows={8}
        {...props}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </div>
  );
}

export type TKnowledgeEditing =
  | { mode: "add"; fact?: undefined }
  | { mode: "correct" | "replace" | "retire"; fact: TZilKnowledge };

type Props = {
  editing: TKnowledgeEditing;
  knowledge: Pick<ReturnType<typeof useZilKnowledge>, "add" | "correct" | "replace" | "retire">;
  onClose: () => void;
  onSaved: () => void;
};

/**
 * Add a fact, correct how one is written, replace it because the client changed their mind, or retire it.
 * Who said it is asked only when it was the client: otherwise it is the person's own.
 */
export function KnowledgeModal({ editing, knowledge, onClose, onSaved }: Props) {
  const { t } = useTranslation();
  const { mode, fact } = editing;
  // the same one on every try: sending it again after a cut doesn't add it twice
  const [id] = useState(() => uuidv4());
  const [topic, setTopic] = useState<TZilKnowledgeTopic | null>(fact?.topic ?? null);
  const [text, setText] = useState(mode === "correct" ? fact.text : "");
  const [fixed, setFixed] = useState(fact?.fixed ?? false);
  const [fromClient, setFromClient] = useState(mode === "replace" && fact.side === "client");
  const [quote, setQuote] = useState("");
  const [saidBy, setSaidBy] = useState(mode === "replace" && fact.side === "client" ? fact.said_by : "");
  const [saidOn, setSaidOn] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async () => {
    if (mode === "retire") return knowledge.retire(fact.id, reason.trim());
    if (!topic) return;
    const written = { topic, text: text.trim(), fixed };
    // only what changed: a teammate may have corrected the rest meanwhile
    if (mode === "correct")
      return knowledge.correct(
        fact.id,
        pickBy(written, (value, key) => value !== fact[key as keyof typeof written]),
        { topic: fact.topic, text: fact.text, fixed: fact.fixed }
      );
    const input = {
      id,
      ...written,
      ...(fromClient && {
        side: "client" as const,
        quote: quote.trim(),
        said_by: saidBy.trim(),
        said_on: saidOn || null,
      }),
    };
    if (mode === "replace") return knowledge.replace(fact.id, { ...input, reason: reason.trim() });
    return knowledge.add(input);
  };

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await save();
      onSaved();
    } catch (failure) {
      setError(knowledgeError(t, failure));
      setSaving(false);
    }
  };

  // a stray click or Esc doesn't throw away what was written: Cancel does
  const typed = text !== (mode === "correct" ? fact.text : "") || !!quote || !!reason;
  return (
    <Dialog open onOpenChange={(open) => !open && !typed && !saving && onClose()}>
      <DialogContent size="md">
        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-5">
            <div className="space-y-1">
              <h3 className="text-16 font-medium text-primary">
                {t(mode === "add" ? "zil_brand.knowledge.add_title" : `zil_brand.knowledge.${mode}`)}
              </h3>
              {mode === "correct" && fact.quote && (
                <p className="text-13 text-secondary">{t("zil_brand.knowledge.correct_text")}</p>
              )}
              {mode === "retire" && <p className="text-13 text-secondary">{t("zil_brand.knowledge.retire_text")}</p>}
            </div>
            {(mode === "replace" || mode === "retire") && (
              <p className="rounded-md bg-layer-1 px-3 py-2 text-13 break-words whitespace-pre-line text-secondary">
                {fact.text}
              </p>
            )}
            {mode !== "retire" && (
              <>
                <Field label={t("zil_brand.knowledge.field_text")}>
                  <Text
                    value={text}
                    onChange={setText}
                    rows={2}
                    maxLength={600}
                    placeholder={t("zil_brand.knowledge.text_placeholder")}
                  />
                </Field>
                <div className="space-y-1">
                  <span className="block text-13 text-tertiary">{t("zil_brand.knowledge.field_topic")}</span>
                  <TopicPills topics={ZIL_KNOWLEDGE_TOPICS.map((key) => ({ key }))} value={topic} onChange={setTopic} />
                </div>
                <div className="flex flex-col items-start gap-2">
                  <Checkbox
                    checked={fixed}
                    onCheckedChange={(checked) => setFixed(checked)}
                    label={t("zil_brand.knowledge.field_fixed")}
                  />
                  {mode !== "correct" && (
                    <Checkbox
                      checked={fromClient}
                      onCheckedChange={(checked) => setFromClient(checked)}
                      label={t("zil_brand.knowledge.field_client")}
                    />
                  )}
                </div>
              </>
            )}
            {fromClient && (
              <>
                <Field label={t("zil_brand.knowledge.field_quote")}>
                  <Text
                    value={quote}
                    onChange={setQuote}
                    rows={2}
                    maxLength={3000}
                    placeholder={t("zil_brand.knowledge.quote_placeholder")}
                  />
                </Field>
                <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-3">
                  <Field label={t("zil_brand.knowledge.field_who")}>
                    <InputGroup size="md">
                      <Input
                        size="md"
                        value={saidBy}
                        onChange={(event) => setSaidBy(event.target.value)}
                        maxLength={255}
                        autoComplete="off"
                      />
                    </InputGroup>
                  </Field>
                  <Field label={t("zil_brand.knowledge.field_when")}>
                    <InputGroup size="md">
                      <Input
                        type="date"
                        size="md"
                        max={renderFormattedPayloadDate(new Date())}
                        value={saidOn}
                        onChange={(event) => setSaidOn(event.target.value)}
                      />
                    </InputGroup>
                  </Field>
                </div>
              </>
            )}
            {(mode === "replace" || mode === "retire") && (
              <Field label={t("zil_brand.knowledge.field_reason")}>
                <Text value={reason} onChange={setReason} rows={1} maxLength={600} />
              </Field>
            )}
          </div>
          {error && (
            <p className="px-5 pb-3 text-13 text-danger-primary" role="alert">
              {error}
            </p>
          )}
          <div className="mx-5 flex justify-end gap-2 border-t border-subtle py-4">
            <Button variant="secondary" size="lg" stretch="auto" type="button" label={t("cancel")} onClick={onClose} />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              type="submit"
              loading={saving}
              disabled={mode !== "retire" && (!topic || !text.trim())}
              label={t(mode === "add" ? "add" : mode === "correct" ? "save" : `zil_brand.knowledge.${mode}`)}
            />
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
