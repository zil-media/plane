/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
// components
import { ZilScriptContentView } from "@/components/zil-scripts/script-history";
// hooks
import { useZilProjectBrandProject } from "@/hooks/use-zil-brands";
// services
import { ZilScriptsService } from "@/services/zil-scripts.service";

const service = new ZilScriptsService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
};

/**
 * The script of a brand's post, read-only on the post's own page: its parts (what is said, what reads on
 * screen, what is shown), its version and where the client has it. Collapsible; "Editar en Guiones" opens it
 * in the Guiones tab. Nothing for a work item without a script.
 */
export function IssueZilScript({ workspaceSlug, projectId, issueId }: Props) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(true);
  const isBrand = !!useZilProjectBrandProject(workspaceSlug, projectId);
  const { data } = useSWR(
    isBrand ? `ZIL_ISSUE_SCRIPT_${projectId}_${issueId}` : null,
    () => service.byIssue(workspaceSlug, projectId, issueId),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  const script = data?.script;
  if (!script) return null;

  const hasText = script.parts.some((part) => part.voice || part.screen || part.visual) || !!script.objective;
  return (
    <section className="flex flex-col gap-3 rounded-md border border-subtle p-3">
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          <ChevronDown
            className={cn("size-4 shrink-0 text-tertiary transition-transform", { "-rotate-90": !open })}
            aria-hidden="true"
          />
          <span className="text-body-sm-semibold text-primary">{t("zil_scripts.inline.title")}</span>
          <span className="min-w-0 truncate text-caption-sm-regular text-tertiary">
            {t("zil_scripts.inline.version_status", {
              version: script.version,
              status: t(`zil_scripts.status.${script.status}`),
            })}
            {script.unsent_changes && ` · ${t("zil_scripts.unsent")}`}
          </span>
        </button>
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          label={t("zil_scripts.inline.edit")}
          nativeButton={false}
          render={<Link href={`/${workspaceSlug}/projects/${projectId}/script-batches/?script=${script.id}`} />}
        />
      </div>
      {open && (
        <div className="space-y-4 break-words">
          {hasText ? (
            <ZilScriptContentView content={script} showTitle={false} />
          ) : (
            <p className="text-body-xs-regular text-placeholder">{t("zil_scripts.inline.none_written")}</p>
          )}
        </div>
      )}
    </section>
  );
}
