/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { Input, InputGroup } from "@makeplane/propel/components/input";

type Props = {
  isOpen: boolean;
  onClose: () => void;
  onCreate: (data: { title: string; count: number }) => Promise<void>;
  /** the name it suggests (the month after the last tab) */
  suggestedTitle: string;
};

/** A new tab of scripts ("Enero"): its name and how many scripts it starts with. */
export function ZilNewBatchModal({ isOpen, onClose, onCreate, suggestedTitle }: Props) {
  const { t } = useTranslation();
  const [title, setTitle] = useState("");
  const [count, setCount] = useState("10");
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  // each time it opens, the name of the month that comes next
  useEffect(() => {
    if (isOpen) setTitle(suggestedTitle);
  }, [isOpen, suggestedTitle]);

  const submit = async () => {
    const amount = Number(count);
    if (!title.trim()) return setError(t("zil_scripts.batch_name_required"));
    if (!Number.isInteger(amount) || amount < 1 || amount > 60) return setError(t("zil_scripts.batch_count_invalid"));
    setCreating(true);
    try {
      await onCreate({ title: title.trim(), count: amount });
      setTitle("");
      setCount("10");
      onClose();
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="md">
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
              <InputGroup size="md">
                <Input
                  size="md"
                  value={title}
                  onChange={(event) => {
                    setTitle(event.target.value);
                    setError(null);
                  }}
                  placeholder={t("zil_scripts.batch_name_placeholder")}
                  aria-invalid={error === t("zil_scripts.batch_name_required")}
                  autoComplete="off"
                />
              </InputGroup>
            </label>
            <label className="space-y-1">
              <span className="text-13 text-tertiary">{t("zil_scripts.batch_count")}</span>
              <InputGroup size="md">
                <Input
                  size="md"
                  type="number"
                  min={1}
                  max={60}
                  value={count}
                  onChange={(event) => {
                    setCount(event.target.value);
                    setError(null);
                  }}
                  aria-invalid={error === t("zil_scripts.batch_count_invalid")}
                />
              </InputGroup>
            </label>
          </div>
          {error && <p className="text-13 text-danger-primary">{error}</p>}
          <div className="flex justify-end gap-2 border-t border-subtle pt-4">
            <Button variant="secondary" size="lg" stretch="auto" type="button" label={t("cancel")} onClick={onClose} />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              type="submit"
              loading={creating}
              label={creating ? t("zil_scripts.creating") : t("zil_scripts.create_batch")}
            />
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
