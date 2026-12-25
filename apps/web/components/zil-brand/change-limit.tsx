/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Input, InputGroup } from "@makeplane/propel/components/input";

/** A whole number of the brand's settings, saved on leaving it. */
export function ChangeLimit(props: {
  id: string;
  label: string;
  value: number;
  min?: number;
  max: number;
  disabled: boolean;
  onSave: (value: number) => Promise<void> | void;
}) {
  const { id, label, value, min = 0, max, disabled, onSave } = props;
  const [draft, setDraft] = useState(String(value));
  const commit = () => {
    const next = Number(draft);
    if (!Number.isInteger(next) || next < min || next > max) {
      setDraft(String(value));
      return;
    }
    if (next !== value) void onSave(next);
  };
  return (
    <label htmlFor={id} className="flex flex-col gap-1 text-13 text-secondary">
      {label}
      <div className="w-28">
        <InputGroup size="xl">
          <Input
            id={id}
            type="number"
            size="xl"
            min={min}
            max={max}
            value={draft}
            disabled={disabled}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={commit}
          />
        </InputGroup>
      </div>
    </label>
  );
}
