/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ChevronDown, Eye, EyeOff } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { TextArea } from "@makeplane/propel/components/text-area";
import { DateSelect } from "@plane/blocks/property-select";
import { cn, getDate, renderFormattedDate, renderFormattedPayloadDate } from "@plane/utils";
// services
import type { TZilScript, TZilScriptDetails } from "@/services/zil-scripts.service";

/** The same choices the brand's posts have as labels (network and format). */
const FORMATS = ["Reel", "Post", "Carrusel", "Historia"];
const NETWORKS = ["Instagram", "TikTok", "Facebook", "LinkedIn", "YouTube"];

const FIELD =
  "w-full rounded-md border-[0.5px] border-subtle-1 bg-layer-2 px-2 py-1 text-13 text-primary outline-none placeholder:text-placeholder focus:border-accent-strong";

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

type Props = {
  script: TZilScript;
  onChange: (changes: Partial<TZilScript>) => void;
};

/**
 * The script's details in one line under the title (format, network, length, date); clicking it opens
 * the whole sheet, with what the client can see of the document.
 */
export function ZilScriptDetails({ script, onChange }: Props) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const { details } = script;
  const setDetails = (field: keyof TZilScriptDetails) => (value: string) =>
    onChange({ details: { ...details, [field]: value } });
  const kind = details.kind ? t(`zil_scripts.${details.kind}`) : "";
  const line = [details.format, details.network, kind, details.duration, details.speaker].filter(Boolean);
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="-ml-1.5 flex max-w-full flex-wrap items-center gap-x-1.5 rounded-sm px-1.5 py-1 text-left text-13 text-tertiary hover:bg-layer-1"
      >
        <span>{line.length > 0 ? line.join(" · ") : t("zil_scripts.details")}</span>
        <span aria-hidden="true">·</span>
        <span className={cn(!script.publish_date && "text-warning-primary")}>
          {script.publish_date ? renderFormattedDate(script.publish_date) : t("zil_scripts.import.no_date")}
        </span>
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} aria-hidden="true" />
      </button>
      {open && (
        <div className="mt-2 grid grid-cols-[7rem_1fr] items-center gap-x-4 gap-y-2.5 rounded-md border border-subtle p-4">
          <span className="text-13 text-tertiary">{t("zil_scripts.publish_date")}</span>
          <div className="w-fit">
            <DateSelect
              value={getDate(script.publish_date) ?? null}
              onChange={(date) => onChange({ publish_date: date ? (renderFormattedPayloadDate(date) ?? null) : null })}
              variant="pill-md"
              clearable
              placeholder={t("zil_scripts.publish_date")}
            />
          </div>
          <span className="text-13 text-tertiary">{t("zil_scripts.format")}</span>
          <Pills options={FORMATS} value={details.format} onChange={setDetails("format")} />
          <span className="text-13 text-tertiary">{t("zil_scripts.network")}</span>
          <Pills options={NETWORKS} value={details.network} onChange={setDetails("network")} />
          <span className="text-13 text-tertiary">{t("zil_scripts.kind")}</span>
          <Pills
            options={[t("zil_scripts.paid"), t("zil_scripts.organic")]}
            value={kind}
            onChange={(value) =>
              setDetails("kind")(value === "" ? "" : value === t("zil_scripts.paid") ? "paid" : "organic")
            }
          />
          <span className="text-13 text-tertiary">{t("zil_scripts.duration")}</span>
          <input
            value={details.duration}
            onChange={(event) => setDetails("duration")(event.target.value)}
            placeholder={t("zil_scripts.duration_placeholder")}
            aria-label={t("zil_scripts.duration")}
            className={cn(FIELD, "w-28")}
          />
          <span className="text-13 text-tertiary">{t("zil_scripts.speaker")}</span>
          <input
            value={details.speaker}
            onChange={(event) => setDetails("speaker")(event.target.value)}
            placeholder={t("zil_scripts.speaker_placeholder")}
            aria-label={t("zil_scripts.speaker")}
            className={cn(FIELD, "w-60")}
          />
          <span className="self-start pt-1.5 text-13 text-tertiary">{t("zil_scripts.objective")}</span>
          <div className="flex w-full">
            <TextArea
              value={script.objective}
              onChange={(event) => onChange({ objective: event.target.value })}
              placeholder={t("zil_scripts.objective_placeholder")}
              aria-label={t("zil_scripts.objective")}
              size="md"
              surface="field"
              autoResize
              rows={1}
            />
          </div>
          <span className="self-start pt-1 text-13 text-tertiary">{t("zil_scripts.client_sees")}</span>
          <div className="flex flex-wrap gap-1">
            {(["copy", "references", "production"] as const).map((box) => {
              const visible = script.boxes[box].client_visible;
              return (
                <button
                  key={box}
                  type="button"
                  aria-pressed={visible}
                  onClick={() =>
                    onChange({
                      boxes: { ...script.boxes, [box]: { ...script.boxes[box], client_visible: !visible } },
                    })
                  }
                  title={t(visible ? "zil_scripts.visible_to_client" : "zil_scripts.hidden_from_client")}
                  className={cn(
                    "flex items-center gap-1 rounded-sm border border-subtle px-2 py-0.5 text-12 hover:bg-layer-1",
                    visible ? "text-secondary" : "text-placeholder line-through"
                  )}
                >
                  {visible ? <Eye className="size-3" /> : <EyeOff className="size-3" />}
                  {t(`zil_scripts.${box}`)}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
