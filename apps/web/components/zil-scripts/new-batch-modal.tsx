/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@plane/propel/button";
import { EModalPosition, EModalWidth, Input, ModalCore } from "@plane/ui";
import { cn } from "@plane/utils";
// services
import type { TZilScriptStructure } from "@/services/zil-scripts.service";

/** The structures the team's scripts already use (from the brands' script docs in Drive). */
const STRUCTURES: TZilScriptStructure[] = ["short", "ad", "product"];

type Props = {
  isOpen: boolean;
  onClose: () => void;
  onCreate: (data: { title: string; count: number; structure: TZilScriptStructure }) => Promise<void>;
};

/** "Nuevo lote": a name, how many scripts, and the parts each one starts with. */
export function ZilNewBatchModal({ isOpen, onClose, onCreate }: Props) {
  const { t } = useTranslation();
  const [title, setTitle] = useState("");
  const [count, setCount] = useState("10");
  const [structure, setStructure] = useState<TZilScriptStructure>("short");
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const submit = async () => {
    const amount = Number(count);
    if (!title.trim()) return setError(t("zil_scripts.batch_name_required"));
    if (!Number.isInteger(amount) || amount < 1 || amount > 60) return setError(t("zil_scripts.batch_count_invalid"));
    setCreating(true);
    try {
      await onCreate({ title: title.trim(), count: amount, structure });
      setTitle("");
      setCount("10");
      onClose();
    } finally {
      setCreating(false);
    }
  };

  return (
    <ModalCore isOpen={isOpen} handleClose={onClose} position={EModalPosition.TOP} width={EModalWidth.XL}>
      <form
        className="space-y-5 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div className="space-y-1">
          <h3 className="text-16 font-medium text-primary">{t("zil_scripts.new_batch_title")}</h3>
          <p className="text-13 text-secondary">{t("zil_scripts.new_batch_text")}</p>
        </div>
        <div className="grid grid-cols-[1fr_8rem] gap-3">
          <label className="space-y-1">
            <span className="text-13 text-tertiary">{t("zil_scripts.batch_name")}</span>
            <Input
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                setError(null);
              }}
              placeholder={t("zil_scripts.batch_name_placeholder")}
              hasError={error === t("zil_scripts.batch_name_required")}
              className="w-full"
              autoComplete="off"
            />
          </label>
          <label className="space-y-1">
            <span className="text-13 text-tertiary">{t("zil_scripts.batch_count")}</span>
            <Input
              type="number"
              min={1}
              max={60}
              value={count}
              onChange={(event) => {
                setCount(event.target.value);
                setError(null);
              }}
              hasError={error === t("zil_scripts.batch_count_invalid")}
              className="w-full"
            />
          </label>
        </div>
        <fieldset className="space-y-2">
          <legend className="text-13 text-tertiary">{t("zil_scripts.structure")}</legend>
          <p className="text-12 text-placeholder">{t("zil_scripts.structure_hint")}</p>
          <div className="space-y-1.5">
            {STRUCTURES.map((option) => (
              <label
                key={option}
                className={cn(
                  "flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-13",
                  structure === option
                    ? "border-accent-strong bg-accent-subtle text-primary"
                    : "border-subtle text-secondary"
                )}
              >
                <input
                  type="radio"
                  name="structure"
                  checked={structure === option}
                  onChange={() => setStructure(option)}
                  className="accent-(--color-accent-primary)"
                />
                {t(`zil_scripts.structures.${option}`)}
              </label>
            ))}
          </div>
        </fieldset>
        {error && <p className="text-13 text-danger-primary">{error}</p>}
        <div className="flex justify-end gap-2 border-t border-subtle pt-4">
          <Button variant="secondary" size="lg" type="button" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button variant="primary" size="lg" type="submit" loading={creating}>
            {creating ? t("zil_scripts.creating") : t("zil_scripts.create_batch")}
          </Button>
        </div>
      </form>
    </ModalCore>
  );
}
