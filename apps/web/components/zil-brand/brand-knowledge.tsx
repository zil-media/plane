/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { ChevronDown, Phone } from "lucide-react";
import { observer } from "mobx-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { InputField } from "@makeplane/propel/components/input-field";
import { SearchOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { cn } from "@plane/utils";
// hooks
import { useZilKnowledge, useZilProjectBrand } from "@/hooks/use-zil-brands";
import { ZIL_KNOWLEDGE_TOPICS } from "@/services/zil-brand.service";
import type { TZilBrandSheet, TZilKnowledge, TZilKnowledgeTopic } from "@/services/zil-brand.service";
// local imports
import { BrandLoader, Empty, Section, SheetNotice } from "./brand-parts";
import { dayOf, KnowledgeItem } from "./knowledge-item";
import type { TKnowledgeAction } from "./knowledge-item";
import { knowledgeError, KnowledgeModal, TopicPills } from "./knowledge-modal";
import type { TKnowledgeEditing } from "./knowledge-modal";

/** From here on, reading them all to find one takes longer than looking for it. */
const SEARCH_FROM = 13;

const plain = (text: string) =>
  text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();

/**
 * A call's summary comes from Tactiq as markdown ("## Overview", "- point", "**bold**"): the list
 * shows it as plain prose, without the headings, so its first lines say what the call was about.
 */
const summaryPreview = (markdown: string) =>
  markdown
    .split("\n")
    .filter((line) => !/^\s*#{1,6}\s/.test(line))
    .map((line) =>
      line
        .replace(/^\s*(?:[-*+]|\d+[.)])\s+/, "")
        .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/(\*\*|__|\*|`)(.+?)\1/g, "$2")
        .trim()
    )
    .filter(Boolean)
    .join(" ");

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** What is known of the brand, by topic: the limits first, and in each one what is fixed before what is preferred. */
function Knowledge({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const { data, error, restore, ...changes } = useZilKnowledge(workspaceSlug, projectId);
  const [editing, setEditing] = useState<TKnowledgeEditing | null>(null);
  const [query, setQuery] = useState("");
  const [topic, setTopic] = useState<TZilKnowledgeTopic | null>(null);
  const [retiredOpen, setRetiredOpen] = useState(false);

  const items = data?.items;
  const topics = useMemo(
    () =>
      ZIL_KNOWLEDGE_TOPICS.map((key) => ({
        key,
        facts: orderBy(
          (items ?? []).filter((fact) => fact.topic === key),
          (fact) => !fact.fixed
        ),
      })).filter(({ facts }) => facts.length > 0),
    [items]
  );

  if (error && !data)
    return (
      <p className="text-13 text-danger-primary" role="alert">
        {t("zil_brand.knowledge.load_error")}
      </p>
    );
  if (!data) return <BrandLoader />;

  const searchable = data.items.length >= SEARCH_FROM;
  const words = searchable ? plain(query).split(/\s+/).filter(Boolean) : [];
  const matches = (fact: TZilKnowledge) => {
    const all = plain([fact.text, fact.quote, fact.said_by, fact.source_label].join(" "));
    return words.every((word) => all.includes(word));
  };
  const picked = searchable && topics.some(({ key }) => key === topic) ? topic : null;
  const shown = topics
    .filter(({ key }) => !picked || key === picked)
    .map(({ key, facts }) => ({ key, facts: facts.filter(matches) }))
    .filter(({ facts }) => facts.length > 0);

  const bringBack = async (fact: TZilKnowledge) => {
    try {
      await restore(fact.id);
      setToast({ type: "success", title: t("saved") });
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: knowledgeError(t, failure) });
    }
  };
  const act = (action: TKnowledgeAction, fact: TZilKnowledge) =>
    action === "restore" ? void bringBack(fact) : setEditing({ mode: action, fact });
  const list = (facts: TZilKnowledge[]) => (
    <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
      {facts.map((fact) => (
        <KnowledgeItem key={fact.id} fact={fact} canEdit={data.can_edit} onAction={act} />
      ))}
    </ul>
  );

  return (
    <>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-13 text-tertiary">
            {data.pass
              ? t("zil_brand.knowledge.reviewed", {
                  date: dayOf(data.pass.read_until) ?? "",
                  name: data.pass.by,
                })
              : t("zil_brand.knowledge.not_reviewed")}
          </p>
          {data.can_edit && (
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("add")}
              onClick={() => setEditing({ mode: "add" })}
            />
          )}
        </div>
        {searchable && (
          <div className="flex flex-wrap items-center gap-3">
            <div className="w-full sm:w-72">
              <InputField
                type="search"
                size="lg"
                orientation="vertical"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("common.search.label")}
                aria-label={t("common.search.label")}
                startIcon={<Icon icon={SearchOutline} tint="tertiary" />}
              />
            </div>
            <TopicPills
              topics={topics.map(({ key, facts }) => ({ key, count: facts.length }))}
              value={picked}
              onChange={(key) => setTopic(key === picked ? null : key)}
            />
          </div>
        )}
      </div>

      {data.items.length === 0 ? (
        <div className="flex flex-col gap-1 rounded-md border border-subtle p-6">
          <p className="text-13 text-primary">{t("zil_brand.knowledge.empty")}</p>
          <p className="text-13 text-tertiary">{t("zil_brand.knowledge.empty_hint")}</p>
        </div>
      ) : shown.length === 0 ? (
        <Empty>{t("common.search.no_matching_results")}</Empty>
      ) : (
        shown.map(({ key, facts }) => (
          <Section key={key} title={t(`zil_brand.knowledge.topic.${key}`)}>
            {list(facts)}
          </Section>
        ))
      )}

      {data.retired.length > 0 && (
        <div className="flex flex-col gap-2">
          <button
            type="button"
            aria-expanded={retiredOpen}
            onClick={() => setRetiredOpen(!retiredOpen)}
            className="flex w-fit items-center gap-1 text-13 text-tertiary hover:text-primary"
          >
            {t("zil_brand.knowledge.retired", { count: data.retired.length })}
            <ChevronDown className={cn("size-3.5 transition-transform", retiredOpen && "rotate-180")} />
          </button>
          {retiredOpen && list(data.retired)}
        </div>
      )}

      {editing && (
        <KnowledgeModal
          editing={editing}
          knowledge={changes}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setToast({ type: "success", title: t("saved") });
          }}
        />
      )}
    </>
  );
}

/** The brand in numbers (its specifications strip) and its calls, read live from Zil. */
function SpecsAndCalls({ sheet }: { sheet: TZilBrandSheet }) {
  const { t } = useTranslation();
  const strip = sheet.specs?.strip?.slice(0, 3) ?? [];
  const purposeLabel = (purpose: string) =>
    purpose === "kickoff" || purpose === "operations" ? t(`zil_brand.purpose_${purpose}`) : purpose;

  return (
    <>
      <Section title={t("zil_brand.specs")}>
        {strip.length === 0 ? (
          <Empty>{t("zil_brand.no_specs")}</Empty>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {strip.map((item) => (
              <div key={item.key} className="flex flex-col gap-1 rounded-md border border-subtle p-4">
                <span className="text-11 text-tertiary">{item.label}</span>
                <span className="text-18 font-semibold text-primary">{item.value}</span>
                {item.hint && <span className="text-11 text-tertiary">{item.hint}</span>}
              </div>
            ))}
          </div>
        )}
      </Section>

      <Section title={t("zil_brand.calls")}>
        {!sheet.calls?.length ? (
          <Empty>{t("zil_brand.no_calls")}</Empty>
        ) : (
          <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
            {sheet.calls.map((call) => (
              <li key={call.id} className="flex flex-col gap-1 px-3 py-2">
                <div className="flex items-center gap-2">
                  <Phone className="size-3.5 flex-shrink-0 text-tertiary" />
                  <span className="truncate text-13 text-primary">{call.title}</span>
                  <span className="ml-auto flex-shrink-0 text-11 text-tertiary">
                    {formatDate(call.date)}
                    {call.purpose && ` · ${purposeLabel(call.purpose)}`}
                  </span>
                </div>
                {call.summary && <p className="line-clamp-3 text-12 text-secondary">{summaryPreview(call.summary)}</p>}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

/** "Conocimiento": what whoever writes for the brand has to know, its specifications and its calls. */
export const ZilBrandKnowledge = observer(function ZilBrandKnowledge({ workspaceSlug, projectId }: Props) {
  const { data } = useZilProjectBrand(workspaceSlug, projectId);
  return (
    <div className="flex flex-col gap-6">
      <Knowledge workspaceSlug={workspaceSlug} projectId={projectId} />
      {data ? (
        <>
          <SheetNotice sheet={data.sheet} unavailable={data.unavailable} />
          {data.sheet && <SpecsAndCalls sheet={data.sheet} />}
        </>
      ) : (
        <BrandLoader />
      )}
    </div>
  );
});
