/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { format } from "date-fns";
import { observer } from "mobx-react";
import { Check, Plus, Trash2, UserRound, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Input } from "@makeplane/propel/components/input";
import { MemberSelect } from "@plane/blocks/property-select";
import type { MemberOption } from "@plane/blocks/property-select";
import { getFileURL, renderFormattedDate } from "@plane/utils";
import type {
  TZilBrandCover,
  TZilBrandPerson,
  TZilBrandResponsible,
  TZilBrandSheet,
} from "@/services/zil-brand.service";
// local imports
import { BrandLoader, Empty, OpsCard, Section, SheetNotice } from "./brand-parts";
import { useBrandPage } from "./use-brand-page";

/**
 * The people picked for a role, by name: clicking the list opens the picker when editable. They come
 * from the brand's team, so someone who works the brand from another workspace shows too.
 */
function PeopleList({ memberIds, team }: { memberIds: string[]; team: Map<string, TZilBrandPerson> }) {
  const { t } = useTranslation();

  if (memberIds.length === 0)
    return (
      <span className="flex items-center gap-2 py-0.5 text-13 text-placeholder">
        <UserRound className="size-4 flex-shrink-0" />
        {t("zil_brand.unassigned")}
      </span>
    );
  return (
    <ul className="flex flex-col gap-1.5">
      {memberIds.map((memberId) => {
        const member = team.get(memberId);
        return (
          <li key={memberId} className="flex min-w-0 items-center gap-2">
            <Avatar
              alt={member?.display_name}
              fallback={member?.display_name?.[0]?.toUpperCase()}
              src={getFileURL(member?.avatar_url ?? "")}
              size="md"
            />
            <span className="truncate text-13 text-primary">{member?.display_name ?? "…"}</span>
          </li>
        );
      })}
    </ul>
  );
}

type TPeopleFieldProps = {
  memberIds: string[];
  team: Map<string, TZilBrandPerson>;
  isEditable: boolean;
  onChange: (memberIds: string[]) => void;
};

/**
 * The picker offers the whole brand team, so a CM who works the brand from another unit can be picked.
 * Options come from the brand's team rather than the member store, which only knows this workspace.
 * Read-only, it shows the people by name.
 */
function PeopleField({ memberIds, team, isEditable, onChange }: TPeopleFieldProps) {
  const { t } = useTranslation();
  if (!isEditable) return <PeopleList memberIds={memberIds} team={team} />;

  const toOption = (id: string): MemberOption => {
    const person = team.get(id);
    return { id, display_name: person?.display_name ?? "", avatar_url: getFileURL(person?.avatar_url ?? "") };
  };
  const getValues = async ({ search }: { search?: string }) => {
    const query = search?.trim().toLowerCase();
    const results = [...team.keys()]
      .map(toOption)
      .filter((option) => !query || option.display_name.toLowerCase().includes(query));
    return { results, next_page_results: false };
  };

  return (
    <MemberSelect
      multiple
      value={memberIds.map(toOption)}
      onChange={onChange}
      getValues={getValues}
      variant="select-ghost-md"
      placeholder={t("zil_brand.unassigned")}
      className="w-full"
    />
  );
}

type TResponsiblesFieldProps = {
  responsibles: TZilBrandResponsible[];
  team: Map<string, TZilBrandPerson>;
  isEditable: boolean;
  /** gets only the unit that changed: the others are left as they are on the server */
  onChange: (responsibles: TZilBrandResponsible[]) => void;
};

/** One Responsable per unit that works the brand, picked among who works the brand in that unit. */
function ResponsiblesField({ responsibles, team, isEditable, onChange }: TResponsiblesFieldProps) {
  const { t } = useTranslation();

  if (responsibles.length === 0) return <Empty>{t("zil_brand.unassigned")}</Empty>;

  const toOption = (id: string): MemberOption => {
    const person = team.get(id);
    return { id, display_name: person?.display_name ?? "", avatar_url: getFileURL(person?.avatar_url ?? "") };
  };

  return (
    <ul className="flex flex-col gap-2">
      {responsibles.map((unit) => {
        const memberIds = [...team.values()]
          .filter((person) => person.business_unit_ids.includes(unit.workspace_id))
          .map((person) => person.id);
        const getValues = async ({ search }: { search?: string }) => {
          const query = search?.trim().toLowerCase();
          const results = memberIds
            .map(toOption)
            .filter((option) => !query || option.display_name.toLowerCase().includes(query));
          return { results, next_page_results: false };
        };
        return (
          <li key={unit.workspace_id} className="flex min-w-0 flex-col gap-1">
            <span className="text-11 text-tertiary">{unit.business_unit}</span>
            {isEditable ? (
              <MemberSelect
                value={unit.member_id ? toOption(unit.member_id) : null}
                onChange={(memberId) =>
                  onChange([{ ...unit, member_id: !memberId || memberId === unit.member_id ? null : memberId }])
                }
                getValues={getValues}
                variant="select-ghost-md"
                placeholder={t("zil_brand.unassigned")}
                clearable
                clearLabel={t("zil_brand.unassigned")}
                className="w-full"
              />
            ) : (
              <PeopleList memberIds={unit.member_id ? [unit.member_id] : []} team={team} />
            )}
          </li>
        );
      })}
    </ul>
  );
}

type TCoversFieldProps = {
  covers: TZilBrandCover[];
  /** who gets the brand's notices: only they can be covered */
  notifiedIds: string[];
  team: Map<string, TZilBrandPerson>;
  isEditable: boolean;
  onSave: (covers: TZilBrandCover[]) => Promise<boolean>;
};

const NO_COVER: TZilBrandCover = { member_id: "", cover_id: "", starts_on: "", ends_on: "" };

/** Who gets the brand's notices instead of a CM or Responsable who is away, from one day to another. */
function CoversField({ covers, notifiedIds, team, isEditable, onSave }: TCoversFieldProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<TZilBrandCover | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const nameOf = (id: string) => team.get(id)?.display_name ?? "…";
  const today = format(new Date(), "yyyy-MM-dd");
  const isComplete =
    !!draft?.member_id &&
    !!draft.cover_id &&
    !!draft.starts_on &&
    draft.ends_on >= draft.starts_on &&
    draft.ends_on >= today;

  const save = async (next: TZilBrandCover[]) => {
    setIsSaving(true);
    const saved = await onSave(next);
    setIsSaving(false);
    if (saved) setDraft(null);
  };
  const person = (field: "member_id" | "cover_id", ids: string[]) => {
    const toOption = (id: string): MemberOption => ({
      id,
      display_name: nameOf(id),
      avatar_url: getFileURL(team.get(id)?.avatar_url ?? ""),
    });
    const id = draft?.[field];
    return (
      <MemberSelect
        value={id ? toOption(id) : null}
        onChange={(memberId) => setDraft((now) => now && { ...now, [field]: memberId ?? "" })}
        getValues={async ({ search }: { search?: string }) => {
          const query = search?.trim().toLowerCase();
          const results = ids
            .map(toOption)
            .filter((option) => !query || option.display_name.toLowerCase().includes(query));
          return { results, next_page_results: false };
        }}
        variant="select-ghost-md"
        placeholder={t(field === "member_id" ? "zil_brand.publications.cover_away" : "zil_brand.publications.cover_by")}
        className="w-full"
      />
    );
  };

  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-12 text-tertiary">{t("zil_brand.publications.cover_hint")}</p>
      {covers.map((cover) => (
        <div
          key={`${cover.member_id}|${cover.cover_id}|${cover.starts_on}`}
          className="flex min-w-0 items-center gap-1.5"
        >
          <span className="min-w-0 text-13 text-primary">
            {t("zil_brand.publications.cover_row", {
              cover: nameOf(cover.cover_id),
              member: nameOf(cover.member_id),
              from: renderFormattedDate(cover.starts_on, "d MMM") ?? "",
              to: renderFormattedDate(cover.ends_on, "d MMM") ?? "",
            })}
          </span>
          {isEditable && draft === null && (
            <button
              type="button"
              disabled={isSaving}
              onClick={() => void save(covers.filter((current) => current !== cover))}
              className="ml-auto flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
              aria-label={t("zil_brand.publications.cover_remove")}
            >
              <Trash2 className="size-3.5" />
            </button>
          )}
        </div>
      ))}
      {draft && (
        <form
          className="flex flex-col gap-1.5 rounded-md border border-subtle bg-layer-1 p-2"
          onSubmit={(event) => {
            event.preventDefault();
            void save([...covers, draft]);
          }}
        >
          {person("member_id", notifiedIds)}
          {person(
            "cover_id",
            [...team.keys()].filter((id) => id !== draft.member_id)
          )}
          <div className="flex items-center gap-1.5">
            <Input
              type="date"
              size="md"
              aria-label={t("zil_brand.publications.cover_from")}
              value={draft.starts_on}
              onChange={(event) => setDraft({ ...draft, starts_on: event.target.value })}
              disabled={isSaving}
            />
            <Input
              type="date"
              size="md"
              aria-label={t("zil_brand.publications.cover_to")}
              min={draft.starts_on > today ? draft.starts_on : today}
              value={draft.ends_on}
              onChange={(event) => setDraft({ ...draft, ends_on: event.target.value })}
              disabled={isSaving}
            />
            <button
              type="submit"
              disabled={isSaving || !isComplete}
              className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary disabled:opacity-50"
              aria-label={t("zil_brand.publications.cover_save")}
            >
              <Check className="size-4" />
            </button>
            <button
              type="button"
              disabled={isSaving}
              onClick={() => setDraft(null)}
              className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary"
              aria-label={t("cancel")}
            >
              <X className="size-4" />
            </button>
          </div>
        </form>
      )}
      {isEditable && draft === null && notifiedIds.length > 0 && (
        <button
          type="button"
          onClick={() => setDraft({ ...NO_COVER, starts_on: today })}
          className="mt-1 flex w-fit items-center gap-1 rounded-sm px-1 py-0.5 text-12 text-tertiary hover:bg-layer-1 hover:text-primary"
        >
          <Plus className="size-3.5" />
          {t("zil_brand.publications.cover_add")}
        </button>
      )}
    </div>
  );
}

type TTeamCard = {
  key: string;
  name: string;
  avatarUrl: string;
  detail: string;
  businessUnits: string[];
  isCommunityManager: boolean;
  isResponsible: boolean;
};

const emailKey = (email: string | null | undefined) => (email ?? "").toLowerCase();

const teamRank = (card: TTeamCard) => (card.isCommunityManager ? 0 : card.isResponsible ? 1 : 2);

/**
 * Everyone on the brand with their photo: the team in Ops (every workspace that works the brand),
 * with the role Zil gives them, plus whoever Zil lists who has not signed in to Ops yet. CMs and
 * Responsables first.
 */
function TeamSection({
  team,
  sheetTeam,
  communityManagerIds,
  responsibleIds,
}: {
  team: TZilBrandPerson[];
  sheetTeam: TZilBrandSheet["team"];
  communityManagerIds: string[];
  responsibleIds: string[];
}) {
  const { t } = useTranslation();
  const roleByEmail = new Map((sheetTeam ?? []).map((person) => [emailKey(person.email), person]));
  const cards: TTeamCard[] = team.map((person) => {
    const fromZil = roleByEmail.get(emailKey(person.email));
    roleByEmail.delete(emailKey(person.email));
    return {
      key: person.id,
      name: person.display_name,
      avatarUrl: getFileURL(person.avatar_url) ?? "",
      detail: fromZil?.role || person.email,
      businessUnits: person.business_units,
      isCommunityManager: communityManagerIds.includes(person.id),
      isResponsible: responsibleIds.includes(person.id),
    };
  });
  for (const person of roleByEmail.values()) {
    cards.push({
      key: person.email || person.name,
      name: person.name || person.email,
      avatarUrl: "",
      detail: person.role || person.email,
      businessUnits: [],
      isCommunityManager: false,
      isResponsible: false,
    });
  }
  cards.sort((a, b) => teamRank(a) - teamRank(b) || a.name.localeCompare(b.name));

  return (
    <Section title={t("zil_brand.team")}>
      {cards.length === 0 ? (
        <Empty>{t("zil_brand.no_team")}</Empty>
      ) : (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {cards.map((card) => (
            <li key={card.key} className="flex min-w-0 items-center gap-3 rounded-md border border-subtle p-4">
              <Avatar alt={card.name} fallback={card.name?.[0]?.toUpperCase()} src={card.avatarUrl} size="lg" />
              <div className="flex min-w-0 flex-col gap-1">
                <span className="truncate text-13 font-medium text-primary">{card.name}</span>
                <span className="truncate text-11 text-tertiary">{card.detail}</span>
                {(card.isCommunityManager || card.isResponsible || card.businessUnits.length > 0) && (
                  <div className="flex flex-wrap gap-1">
                    {card.isCommunityManager && (
                      <span className="inline-flex items-center rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-primary">
                        {t("zil_brand.community_manager")}
                      </span>
                    )}
                    {card.isResponsible && (
                      <span className="inline-flex items-center rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-primary">
                        {t("zil_brand.responsible")}
                      </span>
                    )}
                    {card.businessUnits.map((unit) => (
                      <span
                        key={unit}
                        className="inline-flex items-center rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-secondary"
                      >
                        {unit}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** "Equipo": who runs the brand and who covers for them, everyone on it, and the other units that work it. */
export const ZilBrandTeam = observer(function ZilBrandTeam({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const { data, isEditable, saveOps } = useBrandPage(workspaceSlug, projectId);
  if (!data) return <BrandLoader />;

  const { ops, sheet, unavailable } = data;
  const team = new Map(ops.team.map((person) => [person.id, person]));
  const notifiedIds = [
    ...new Set([
      ...ops.community_manager_ids,
      ...ops.responsibles.flatMap((unit) => (unit.member_id ? [unit.member_id] : [])),
    ]),
  ].filter((id) => team.has(id));
  const otherProjects = sheet?.projects ?? [];

  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <OpsCard label={t("zil_brand.community_manager")}>
          <PeopleField
            memberIds={ops.community_manager_ids}
            team={team}
            isEditable={isEditable}
            onChange={(memberIds) => void saveOps({ community_manager_ids: memberIds })}
          />
        </OpsCard>
        <OpsCard label={t("zil_brand.responsible")}>
          <ResponsiblesField
            responsibles={ops.responsibles}
            team={team}
            isEditable={isEditable}
            onChange={(responsibles) => void saveOps({ responsibles })}
          />
        </OpsCard>
        <OpsCard label={t("zil_brand.publications.cover_title")}>
          <CoversField
            covers={ops.covers}
            notifiedIds={notifiedIds}
            team={team}
            isEditable={isEditable}
            onSave={(covers) => saveOps({ covers })}
          />
        </OpsCard>
      </div>

      <TeamSection
        team={ops.team}
        sheetTeam={sheet?.team ?? null}
        communityManagerIds={ops.community_manager_ids}
        responsibleIds={ops.responsibles.flatMap((unit) => (unit.member_id ? [unit.member_id] : []))}
      />

      <SheetNotice sheet={sheet} unavailable={unavailable} />

      {otherProjects.length > 0 && (
        <Section title={t("zil_brand.other_bus")}>
          <div className="flex flex-wrap gap-1.5">
            {otherProjects.map((other) => (
              <span
                key={other.workspaceSlug}
                className="inline-flex items-center rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-secondary"
              >
                {other.businessUnit || other.workspaceSlug}
              </span>
            ))}
          </div>
        </Section>
      )}
    </div>
  );
});
