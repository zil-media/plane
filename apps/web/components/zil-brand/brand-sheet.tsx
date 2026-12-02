/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { format } from "date-fns";
import { observer } from "mobx-react";
import { Check, ExternalLink, FileText, FolderOpen, Pencil, Phone, Plus, Trash2, UserRound, X } from "lucide-react";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Input } from "@makeplane/propel/components/input";
import { MemberSelect } from "@plane/blocks/property-select";
import type { MemberOption } from "@plane/blocks/property-select";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import type { TZilClientAssetInput } from "@plane/types";
import { getFileURL, renderFormattedDate } from "@plane/utils";
// components
import { getZilErrorMessage, ZilClientAssetModal } from "@/components/pages/folder/zil-client-asset-modal";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
import { useZilProjectBrand } from "@/hooks/use-zil-brands";
import type {
  TZilBrandAsset,
  TZilBrandCover,
  TZilBrandLink,
  TZilBrandOpsChanges,
  TZilBrandPerson,
  TZilBrandResponsible,
  TZilBrandSheet,
} from "@/services/zil-brand.service";
// local imports
import { ZilBrandLogo } from "./brand-logo";
import { ZilClientPortalSection } from "./client-portal";
import { MetricoolAccountField } from "./metricool-account";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-13 font-medium text-tertiary">{title}</h3>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-13 text-placeholder">{children}</p>;
}

function Notice({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-subtle bg-layer-1 px-4 py-3 text-13 text-secondary">{children}</p>;
}

function OpsCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-subtle p-4">
      <span className="text-11 font-medium tracking-wide text-tertiary uppercase">{label}</span>
      {children}
    </div>
  );
}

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

type TLinkFormProps = {
  initial: TZilBrandLink;
  isSaving: boolean;
  onSubmit: (link: TZilBrandLink) => void;
  onCancel: () => void;
};

function LinkForm({ initial, isSaving, onSubmit, onCancel }: TLinkFormProps) {
  const { t } = useTranslation();
  const [name, setName] = useState(initial.name);
  const [url, setUrl] = useState(initial.url);
  const urlRef = useRef<HTMLInputElement>(null);
  useEffect(() => urlRef.current?.focus(), []);
  const cancelOnEscape = (event: KeyboardEvent<HTMLInputElement>) => event.key === "Escape" && onCancel();

  return (
    <form
      className="flex flex-col gap-1.5 rounded-md border border-subtle bg-layer-1 p-2"
      onSubmit={(event) => {
        event.preventDefault();
        const link = url.trim();
        onSubmit({ name: name.trim(), url: /^https?:\/\//i.test(link) ? link : `https://${link}` });
      }}
    >
      <Input
        ref={urlRef}
        type="text"
        inputMode="url"
        required
        value={url}
        onChange={(event) => setUrl(event.target.value)}
        onKeyDown={cancelOnEscape}
        placeholder="https://drive.google.com/…"
        size="md"
        disabled={isSaving}
      />
      <div className="flex items-center gap-1.5">
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={cancelOnEscape}
          placeholder={t("zil_brand.link_name_placeholder")}
          size="md"
          maxLength={120}
          disabled={isSaving}
        />
        <button
          type="submit"
          disabled={isSaving}
          className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary"
          aria-label={t("zil_brand.save_link")}
        >
          <Check className="size-4" />
        </button>
        <button
          type="button"
          disabled={isSaving}
          onClick={onCancel}
          className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary"
          aria-label={t("zil_brand.cancel_link")}
        >
          <X className="size-4" />
        </button>
      </div>
    </form>
  );
}

type TLinksFieldProps = {
  links: TZilBrandLink[];
  isEditable: boolean;
  onSave: (links: TZilBrandLink[]) => Promise<boolean>;
};

/** A list of Drive links (materiales, finales): each opens in a new tab; members add, edit and remove them. */
function LinksField({ links, isEditable, onSave }: TLinksFieldProps) {
  const { t } = useTranslation();
  // the index of the link being edited, "new" while adding one
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const save = async (next: TZilBrandLink[]) => {
    setIsSaving(true);
    const saved = await onSave(next);
    setIsSaving(false);
    if (saved) setEditing(null);
  };

  return (
    <div className="flex flex-col gap-1">
      {links.length === 0 && editing !== "new" && (
        <span className="py-0.5 text-13 text-placeholder">{t("zil_brand.no_links")}</span>
      )}
      {links.map((link, index) =>
        editing === index ? (
          <LinkForm
            key={`${link.url}|${link.name}`}
            initial={link}
            isSaving={isSaving}
            onSubmit={(edited) => void save(links.map((current, i) => (i === index ? edited : current)))}
            onCancel={() => setEditing(null)}
          />
        ) : (
          <div key={`${link.url}|${link.name}`} className="group flex min-w-0 items-center gap-1.5 rounded-sm py-0.5">
            <a
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="flex min-w-0 items-center gap-1.5 text-13 text-accent-primary hover:underline"
              title={link.url}
            >
              <FolderOpen className="size-4 flex-shrink-0" />
              <span className="truncate">{link.name || link.url.replace(/^https?:\/\//, "")}</span>
              <ExternalLink className="size-3.5 flex-shrink-0" />
            </a>
            {isEditable && editing === null && (
              <div className="ml-auto flex flex-shrink-0 items-center opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
                <button
                  type="button"
                  onClick={() => setEditing(index)}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
                  aria-label={t("zil_brand.edit_link")}
                >
                  <Pencil className="size-3.5" />
                </button>
                <button
                  type="button"
                  disabled={isSaving}
                  onClick={() => void save(links.filter((_, i) => i !== index))}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                  aria-label={t("zil_brand.remove_link")}
                >
                  <Trash2 className="size-3.5" />
                </button>
              </div>
            )}
          </div>
        )
      )}
      {editing === "new" && (
        <LinkForm
          initial={{ name: "", url: "" }}
          isSaving={isSaving}
          onSubmit={(added) => void save([...links, added])}
          onCancel={() => setEditing(null)}
        />
      )}
      {isEditable && editing === null && (
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="mt-1 flex w-fit items-center gap-1 rounded-sm px-1 py-0.5 text-12 text-tertiary hover:bg-layer-1 hover:text-primary"
        >
          <Plus className="size-3.5" />
          {t("zil_brand.add_link")}
        </button>
      )}
    </div>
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

type TAssetsSectionProps = {
  assets: TZilBrandAsset[];
  isEditable: boolean;
  onCreate: (data: TZilClientAssetInput) => Promise<void>;
  onUpdate: (assetId: string, changes: TZilClientAssetInput) => Promise<void>;
  onDelete: (assetId: string) => Promise<void>;
};

/** The brand's assets and useful links, kept in Zil and the same in every unit that works the brand. */
function AssetsSection({ assets, isEditable, onCreate, onUpdate, onDelete }: TAssetsSectionProps) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<TZilBrandAsset | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<TZilBrandAsset | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const openModal = (asset: TZilBrandAsset | null) => {
    setEditing(asset);
    setIsModalOpen(true);
  };

  const handleDelete = async () => {
    if (!pendingDelete) return;
    setIsDeleting(true);
    try {
      await onDelete(pendingDelete.id);
      setToast({ type: "success", title: t("page_tree.zil_client.assets.deleted") });
      setPendingDelete(null);
    } catch (error) {
      setToast({
        type: "error",
        title: t("page_tree.zil_client.assets.delete_error"),
        message: getZilErrorMessage(error),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  const modalAsset = useMemo(
    () =>
      editing?.kind
        ? {
            id: editing.id,
            kind: editing.kind,
            label: editing.name,
            url: editing.url ?? "",
            externalId: editing.externalId ?? "",
            notes: editing.notes ?? "",
          }
        : null,
    [editing]
  );

  return (
    <Section title={t("zil_brand.assets")}>
      {assets.length === 0 ? (
        <Empty>{t("zil_brand.no_assets")}</Empty>
      ) : (
        <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
          {assets.map((asset) => (
            <li key={asset.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-13 text-primary">{asset.name}</span>
                <span className="text-11 text-tertiary">
                  {asset.kind ? t(`page_tree.zil_client.assets.kinds.${asset.kind}`) : asset.type}
                </span>
                {asset.notes && <span className="text-11 whitespace-pre-line text-secondary">{asset.notes}</span>}
              </div>
              <div className="flex flex-shrink-0 items-center gap-1">
                {isEditable && asset.kind && (
                  <>
                    <button
                      type="button"
                      onClick={() => openModal(asset)}
                      className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
                      aria-label={t("page_tree.zil_client.assets.edit")}
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setPendingDelete(asset)}
                      className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                      aria-label={t("page_tree.zil_client.assets.delete")}
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </>
                )}
                {asset.url && (
                  <a
                    href={asset.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-1 text-tertiary hover:text-primary"
                    aria-label={asset.name}
                  >
                    <ExternalLink className="size-4" />
                  </a>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {isEditable && (
        <button
          type="button"
          onClick={() => openModal(null)}
          className="flex w-fit items-center gap-1 rounded-sm px-1 py-0.5 text-12 text-tertiary hover:bg-layer-1 hover:text-primary"
        >
          <Plus className="size-3.5" />
          {t("page_tree.zil_client.assets.add")}
        </button>
      )}
      <ZilClientAssetModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        asset={modalAsset}
        onCreate={onCreate}
        onUpdate={onUpdate}
      />
      <ConfirmDialog
        isOpen={!!pendingDelete}
        handleClose={() => setPendingDelete(null)}
        handleSubmit={handleDelete}
        isSubmitting={isDeleting}
        title={t("page_tree.zil_client.assets.delete")}
        content={t("page_tree.zil_client.assets.delete_confirm", { name: pendingDelete?.name ?? "" })}
      />
    </Section>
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

/**
 * A call's summary comes from Tactiq as markdown ("## Overview", "- point", "**bold**"): the list
 * shows it as plain prose, without the headings, so its first lines say what the call was about.
 */
const summaryPreview = (markdown: string) =>
  markdown
    .split("\n")
    .filter((line) => !/^\s*#{1,6}\s/.test(line))
    .map((line) =>
      line
        .replace(/^\s*(?:[-*+]|\d+[.)])\s+/, "")
        .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/(\*\*|__|\*|`)(.+?)\1/g, "$2")
        .trim()
    )
    .filter(Boolean)
    .join(" ");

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

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

/**
 * The "Marca" tab: who runs the brand and its Drive folders (kept in Ops, shared by every workspace
 * that works the brand), its team with their photos, then its specifications strip, assets, files
 * and calls, read live from Zil.
 */
export const ZilBrandSheet = observer(function ZilBrandSheet({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const { data, isLoading, updateOps, createAsset, updateAsset, deleteAsset } = useZilProjectBrand(
    workspaceSlug,
    projectId
  );
  const { allowPermissions } = useUserPermissions();
  const isEditable = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );

  const saveOps = async (changes: TZilBrandOpsChanges) => {
    try {
      await updateOps(changes);
      return true;
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.ops_save_error") });
      return false;
    }
  };

  if (isLoading || !data) {
    return (
      <Loader className="flex flex-col gap-4 p-6">
        <Loader.Item height="56px" width="320px" />
        <Loader.Item height="88px" />
        <Loader.Item height="200px" />
      </Loader>
    );
  }

  const { brand, ops, sheet, unavailable } = data;
  const team = new Map(ops.team.map((person) => [person.id, person]));
  const notifiedIds = [
    ...new Set([
      ...ops.community_manager_ids,
      ...ops.responsibles.flatMap((unit) => (unit.member_id ? [unit.member_id] : [])),
    ]),
  ].filter((id) => team.has(id));
  const strip = sheet?.specs?.strip?.slice(0, 3) ?? [];
  const otherProjects = sheet?.projects ?? [];
  const purposeLabel = (purpose: string) =>
    purpose === "kickoff" || purpose === "operations" ? t(`zil_brand.purpose_${purpose}`) : purpose;

  return (
    <div className="flex flex-col gap-6 p-6">
      <div className="flex items-center gap-4">
        <ZilBrandLogo
          name={brand.name}
          logoUrl={sheet?.brand.logoUrl || brand.logo_url}
          color={sheet?.brand.color || brand.color}
          size={56}
        />
        <div className="flex flex-col gap-1">
          <h2 className="text-18 font-semibold text-primary">{sheet?.brand.name || brand.name}</h2>
          <span className="text-13 text-tertiary">
            {brand.identifier}
            {brand.archived && ` · ${t("zil_brand.archived")}`}
          </span>
        </div>
      </div>

      <Section title={t("zil_brand.ops_section")}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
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
          <OpsCard label={t("zil_brand.materials")}>
            <LinksField
              links={ops.materials_links}
              isEditable={isEditable}
              onSave={(links) => saveOps({ materials_links: links })}
            />
          </OpsCard>
          <OpsCard label={t("zil_brand.finals")}>
            <LinksField
              links={ops.finals_links}
              isEditable={isEditable}
              onSave={(links) => saveOps({ finals_links: links })}
            />
          </OpsCard>
          <OpsCard label="Metricool">
            <MetricoolAccountField workspaceSlug={workspaceSlug} projectId={projectId} brandName={brand.name} />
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
      </Section>

      <TeamSection
        team={ops.team}
        sheetTeam={sheet?.team ?? null}
        communityManagerIds={ops.community_manager_ids}
        responsibleIds={ops.responsibles.flatMap((unit) => (unit.member_id ? [unit.member_id] : []))}
      />

      <Section title={t("zil_brand.portal")}>
        <ZilClientPortalSection workspaceSlug={workspaceSlug} projectId={projectId} isEditable={isEditable} />
      </Section>

      {unavailable && <Notice>{t("zil_brand.unavailable")}</Notice>}
      {!unavailable && !sheet && <Notice>{t("zil_brand.no_sheet")}</Notice>}

      {sheet && (
        <>
          <Section title={t("zil_brand.specs")}>
            {strip.length === 0 ? (
              <Empty>{t("zil_brand.no_specs")}</Empty>
            ) : (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                {strip.map((item) => (
                  <div key={item.key} className="flex flex-col gap-1 rounded-md border border-subtle p-4">
                    <span className="text-11 text-tertiary">{item.label}</span>
                    <span className="text-18 font-semibold text-primary">{item.value}</span>
                    {item.hint && <span className="text-11 text-tertiary">{item.hint}</span>}
                  </div>
                ))}
              </div>
            )}
          </Section>

          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            <AssetsSection
              assets={sheet.assets ?? []}
              isEditable={isEditable}
              onCreate={createAsset}
              onUpdate={updateAsset}
              onDelete={deleteAsset}
            />

            <Section title={t("zil_brand.files")}>
              {!sheet.files?.length ? (
                <Empty>{t("zil_brand.no_files")}</Empty>
              ) : (
                <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
                  {sheet.files.map((file) => (
                    <li key={file.id} className="flex items-center justify-between gap-3 px-3 py-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <FileText className="size-3.5 flex-shrink-0 text-tertiary" />
                        <span className="truncate text-13 text-primary">{file.name}</span>
                      </div>
                      {file.url && (
                        <a
                          href={file.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="flex-shrink-0 text-tertiary hover:text-primary"
                          aria-label={file.name}
                        >
                          <ExternalLink className="size-4" />
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </div>

          <Section title={t("zil_brand.calls")}>
            {!sheet.calls?.length ? (
              <Empty>{t("zil_brand.no_calls")}</Empty>
            ) : (
              <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
                {sheet.calls.map((call) => (
                  <li key={call.id} className="flex flex-col gap-1 px-3 py-2">
                    <div className="flex items-center gap-2">
                      <Phone className="size-3.5 flex-shrink-0 text-tertiary" />
                      <span className="truncate text-13 text-primary">{call.title}</span>
                      <span className="ml-auto flex-shrink-0 text-11 text-tertiary">
                        {formatDate(call.date)}
                        {call.purpose && ` · ${purposeLabel(call.purpose)}`}
                      </span>
                    </div>
                    {call.summary && (
                      <p className="line-clamp-3 text-12 text-secondary">{summaryPreview(call.summary)}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Section>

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
        </>
      )}
    </div>
  );
});
