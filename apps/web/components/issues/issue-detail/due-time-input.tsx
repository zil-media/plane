/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { Button } from "@makeplane/propel/elements/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { CloseOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
import { useFeatureFlag } from "@/hooks/use-feature-flag";

type Props = {
  targetDate: string | null;
  targetTime: string | null | undefined;
  disabled?: boolean;
  onChange: (time: string | null) => void;
};

// Whether the issueDueTime flag is on: the sidebar hides the whole row (label included) while it is off.
export const useIssueDueTimeEnabled = () => useFeatureFlag("issueDueTime");

// Optional hour for a work item's due date. Empty it reads "Agregar hora" like the other empty properties
// ("Agregar padre"): a click opens the time field. A native time field reports "" while it is half typed, so
// only a complete time is saved; the time is removed with the cross.
export function IssueDueTimeInput({ targetDate, targetTime, disabled, onChange }: Props) {
  const { t } = useTranslation();
  const enabled = useIssueDueTimeEnabled();
  const [editing, setEditing] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const time = targetTime ? targetTime.slice(0, 5) : "";

  useEffect(() => {
    if (editing) inputRef.current?.focus();
  }, [editing]);

  if (!enabled || !targetDate) return null;

  if (!time && !editing) {
    return (
      <Button
        type="button"
        variant="ghost"
        size="md"
        stretch="full"
        onClick={() => setEditing(true)}
        disabled={disabled}
      >
        <span className="grow text-left text-body-xs-regular text-placeholder">{t("issue.add.due_time")}</span>
      </Button>
    );
  }

  return (
    <div className="flex items-center gap-1">
      <input
        ref={inputRef}
        type="time"
        aria-label={t("issue.due_time_label")}
        title={t("issue.due_time_label")}
        value={time}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value) onChange(e.target.value);
        }}
        onBlur={() => setEditing(false)}
        className={cn(
          "h-7 w-24 shrink-0 rounded-sm border border-subtle bg-transparent px-1 text-body-xs-regular outline-none hover:bg-layer-transparent-hover",
          { "text-placeholder": !time }
        )}
      />
      {time && !disabled && (
        <IconButton
          variant="ghost"
          size="xs"
          aria-label={t("common.remove")}
          icon={<Icon icon={CloseOutline} />}
          onClick={() => {
            setEditing(false);
            onChange(null);
          }}
        />
      )}
    </div>
  );
}
