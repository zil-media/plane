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
  /** the tab's name now (the field starts with it: renaming means editing it) */
  title: string;
  onRename: (title: string) => Promise<void>;
};

/** Renames a tab of scripts ("Enero" → "Enero 2027"). */
export function ZilRenameBatchModal({ isOpen, onClose, title, onRename }: Props) {
  const { t } = useTranslation();
  const [value, setValue] = useState(title);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (isOpen) {
      setValue(title);
      setError(null);
    }
  }, [isOpen, title]);

  const submit = async () => {
    if (!value.trim()) return setError(t("zil_scripts.batch_name_required"));
    setSaving(true);
    try {
      await onRename(value.trim());
      onClose();
    } catch {
      setError(t("zil_scripts.rename_error"));
    } finally {
      setSaving(false);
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
            <h3 className="text-16 font-medium text-primary">{t("zil_scripts.rename_batch_title")}</h3>
            <p className="text-13 text-secondary">{t("zil_scripts.rename_batch_text")}</p>
          </div>
          <label className="block space-y-1">
            <span className="text-13 text-tertiary">{t("zil_scripts.batch_name")}</span>
            <InputGroup size="md">
              <Input
                size="md"
                value={value}
                onChange={(event) => {
                  setValue(event.target.value);
                  setError(null);
                }}
                aria-invalid={error !== null}
                autoComplete="off"
              />
            </InputGroup>
          </label>
          {error && <p className="text-13 text-danger-primary">{error}</p>}
          <div className="flex justify-end gap-2 border-t border-subtle pt-4">
            <Button variant="secondary" size="lg" stretch="auto" type="button" label={t("cancel")} onClick={onClose} />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              type="submit"
              loading={saving}
              label={saving ? t("zil_scripts.saving") : t("zil_scripts.rename_batch_save")}
            />
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
