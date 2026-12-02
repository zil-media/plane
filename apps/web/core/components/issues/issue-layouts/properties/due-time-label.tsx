/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import { Tooltip } from "@plane/propel/tooltip";
import { cn } from "@plane/utils";
import { useFeatureFlag } from "@/hooks/use-feature-flag";
import { usePlatformOS } from "@/hooks/use-platform-os";

type Props = {
  targetDate: string | null | undefined;
  targetTime: string | null | undefined;
  className?: string;
};

// Formats a stored "HH:MM[:SS]" due time as "HH:MM". Returns null when there is nothing to show.
export const formatDueTime = (targetDate: string | null | undefined, targetTime: string | null | undefined) =>
  targetDate && targetTime ? targetTime.slice(0, 5) : null;

// Read-only due time shown next to the due date in list, kanban and spreadsheet layouts.
// Hidden until the issueDueTimeInList flag is on and the work item has both a due date and a time.
export function IssueDueTimeLabel({ targetDate, targetTime, className }: Props) {
  const { t } = useTranslation();
  const { isMobile } = usePlatformOS();
  const enabled = useFeatureFlag("issueDueTimeInList");
  const time = formatDueTime(targetDate, targetTime);

  if (!enabled || !time) return null;

  return (
    <Tooltip tooltipContent={time} tooltipHeading={t("issue.due_time_label")} isMobile={isMobile}>
      <span
        aria-label={`${t("issue.due_time_label")}: ${time}`}
        className={cn("shrink-0 text-caption-sm-regular whitespace-nowrap tabular-nums", className)}
      >
        {time}
      </span>
    </Tooltip>
  );
}
