/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { useTranslation } from "@plane/i18n";
import { Switch } from "@makeplane/propel/components/switch";
import { MemberSelect } from "@plane/blocks/property-select";
import type { MemberOption } from "@plane/blocks/property-select";
import type { TZilScriptReviewers } from "@plane/types";
import { getFileURL } from "@plane/utils";
// hooks
import { useZilProjectBrand } from "@/hooks/use-zil-brands";
// local imports
import { ChangeLimit } from "./change-limit";

type Props = {
  workspaceSlug: string;
  projectId: string;
  reviewers: TZilScriptReviewers;
  disabled: boolean;
  onChange: (change: { agent?: boolean; rounds?: number; approver?: string | null }) => void;
};

/** Who reads the scripts before they go to the client: first the agent, then the person who approves. */
export function ZilScriptReviewers({ workspaceSlug, projectId, reviewers, disabled, onChange }: Props) {
  const { t } = useTranslation();
  const { data } = useZilProjectBrand(workspaceSlug, projectId);
  const { agent, rounds, approver } = reviewers;
  const options: MemberOption[] = (data?.ops.team ?? []).map((person) => ({
    id: person.id,
    display_name: person.display_name,
    avatar_url: getFileURL(person.avatar_url),
  }));

  return (
    <div className="flex flex-col gap-4 rounded-md border border-subtle p-4">
      <span className="text-13 text-primary">{t("zil_brand.script_review.title")}</span>
      {agent && (
        <div className="flex items-start gap-3">
          <Switch
            size="sm"
            checked={agent.on}
            disabled={disabled}
            onCheckedChange={() => onChange({ agent: !agent.on })}
            aria-label={t("zil_brand.script_review.agent", { name: agent.name })}
          />
          <div className="flex flex-col">
            <span className="text-13 text-secondary">{t("zil_brand.script_review.agent", { name: agent.name })}</span>
            <span className="text-11 text-placeholder">{t("zil_brand.script_review.agent_hint")}</span>
          </div>
        </div>
      )}
      {agent?.on && (
        <div className="flex flex-col gap-1">
          <ChangeLimit
            key={rounds}
            id="script-review-rounds"
            label={t("zil_brand.script_review.rounds")}
            value={rounds}
            min={1}
            max={5}
            disabled={disabled}
            onSave={(value) => onChange({ rounds: value })}
          />
          <span className="text-11 text-placeholder">
            {t("zil_brand.script_review.rounds_hint", { name: agent.name })}
          </span>
        </div>
      )}
      <div className="flex flex-col gap-1">
        <span className="text-13 text-secondary">{t("zil_brand.script_review.approver")}</span>
        <div className="w-64">
          <MemberSelect
            value={
              approver
                ? (options.find((option) => option.id === approver.id) ?? {
                    id: approver.id,
                    display_name: approver.name,
                  })
                : null
            }
            onChange={(id) => onChange({ approver: !id || id === approver?.id ? null : id })}
            getValues={async ({ search }: { search?: string }) => {
              const query = search?.trim().toLowerCase();
              return {
                results: options.filter((option) => !query || option.display_name.toLowerCase().includes(query)),
                next_page_results: false,
              };
            }}
            disabled={disabled}
            variant="select-md"
            placeholder={t("zil_brand.script_review.nobody")}
            clearable
            clearLabel={t("zil_brand.script_review.nobody")}
            className="w-full"
          />
        </div>
        <span className="text-11 text-placeholder">{t("zil_brand.script_review.approver_hint")}</span>
      </div>
    </div>
  );
}
