/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { CircleCheck, CircleX, Clock3, FileText, Info, Pause, Smartphone, TriangleAlert, Video } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { cn } from "@plane/utils";
// services
import type { TZilProblem, TZilSheet, TZilTargetState } from "@/services/zil-publications.service";
// local imports
import { isDoubtful, isVideo, networkName, problemText } from "./helpers";

/** The chosen cover, or what kind of file it is: the list never downloads the videos. */
export function SheetThumb({ sheet, mediaUrl }: { sheet: TZilSheet; mediaUrl: (key: string) => string }) {
  const [file] = sheet.files;
  const picture = sheet.cover.file ?? file;
  const image = sheet.cover_preview || (picture?.type.startsWith("image/") && !picture.broken && mediaUrl(picture.key));
  if (image)
    return (
      <img
        src={image}
        alt=""
        loading="lazy"
        className="size-10 flex-shrink-0 rounded-sm border border-subtle object-cover"
      />
    );
  const Mark = !file || file.broken ? TriangleAlert : isVideo(file) ? Video : FileText;
  return (
    <span className="flex size-10 flex-shrink-0 items-center justify-center rounded-sm border border-subtle bg-layer-1">
      <Mark className={cn("size-4", !file || file.broken ? "text-danger-primary" : "text-tertiary")} />
    </span>
  );
}

const LEVEL = { block: "text-danger-primary", warn: "text-warning-primary", note: "text-tertiary" };

/** What is wrong with one part of the post, each with what can be done about it. */
export function Problems({
  problems,
  action,
}: {
  problems: TZilProblem[];
  action?: (problem: TZilProblem) => React.ReactNode;
}) {
  const { t } = useTranslation();
  if (problems.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1">
      {problems.map((problem) => (
        <li
          key={`${problem.code}-${problem.network}-${JSON.stringify(problem.data)}`}
          className="flex flex-wrap items-center gap-x-2 gap-y-1 text-12"
        >
          <span className={cn("flex min-w-0 items-start gap-1.5", LEVEL[problem.level])}>
            {problem.level === "note" ? (
              <Info className="mt-0.5 size-3.5 flex-shrink-0" />
            ) : (
              <TriangleAlert className="mt-0.5 size-3.5 flex-shrink-0" />
            )}
            {problemText(t, problem)}
          </span>
          {action?.(problem)}
        </li>
      ))}
    </ul>
  );
}

const STATE: Record<TZilTargetState, { icon: typeof Clock3; color: string }> = {
  sending: { icon: Clock3, color: "text-tertiary" },
  scheduled: { icon: CircleCheck, color: "text-success-primary" },
  published: { icon: CircleCheck, color: "text-success-primary" },
  paused: { icon: Pause, color: "text-warning-primary" },
  by_hand: { icon: Smartphone, color: "text-secondary" },
  unconfirmed: { icon: TriangleAlert, color: "text-danger-primary" },
  failed: { icon: CircleX, color: "text-danger-primary" },
};

export function TargetIcon({ state, className }: { state: TZilTargetState; className?: string }) {
  const { icon: Mark, color } = STATE[state];
  return <Mark className={cn("size-4 flex-shrink-0", color, className)} aria-hidden="true" />;
}

/** A network refused it before, so someone says they looked at the account before it goes again. */
export function LookedCheck({
  sheet,
  checked,
  onChange,
}: {
  sheet: TZilSheet;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation();
  if (!isDoubtful(sheet)) return null;
  const networks = sheet.targets
    .filter((target) => target.state === "failed" && target.cause === "network")
    .map((target) => networkName(target.network))
    .join(", ");
  const id = `looked-${sheet.issue.id}`;
  return (
    <label htmlFor={id} className="flex cursor-pointer items-start gap-2 text-13 text-primary">
      <Checkbox id={id} checked={checked} onCheckedChange={(next) => onChange(next === true)} />
      {t("zil_brand.publish.looked", { networks, title: sheet.issue.name })}
    </label>
  );
}
