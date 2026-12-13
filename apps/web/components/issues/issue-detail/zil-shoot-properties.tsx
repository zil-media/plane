/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import useSWR from "swr";
import { CalendarDays, Clapperboard, ExternalLink, FolderOpen, Layers, MapPin, Video } from "lucide-react";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { Select } from "@plane/blocks/select";
import { setToast } from "@plane/blocks/toast";
import { cn, renderFormattedDate } from "@plane/utils";
// components
import { SidebarPropertyListItem } from "@/components/common/layout/sidebar/property-list-item";
// services
import type { TZilCollaborator, TZilIssueShoot, TZilShootChange } from "@/services/zil.service";
import { ZilService } from "@/services/zil.service";
// local imports
import { IssueDetailSidebarGroup } from "./sidebar-group";

const zilService = new ZilService();
const NONE = "__none__";

type TOption = { id: string; name: string; subtitle?: string; isNone?: boolean };

const inputClass =
  "h-7 w-full min-w-0 rounded-sm border-none bg-transparent px-2 text-body-xs-regular text-primary outline-none hover:bg-layer-transparent-hover focus:bg-layer-transparent-hover";

type Props = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
  /** a sub-item: it can only be a piece of a tanda, never a tanda itself */
  isPiece: boolean;
  disabled: boolean;
};

/**
 * A work item as a tanda: one shooting day of the brand with its pieces as sub-items. Its date, place
 * and filmmaker (a production collaborator of the brand, who sees it in the portal and presses
 * "Grabado"); the editor is its assignee. Moving the tanda moves its pieces up to "Revisión interna"
 * (Ops does it, plane.utils.zil_shoots). Only in brand projects.
 */
export function IssueZilShootProperties({ workspaceSlug, projectId, issueId, isPiece, disabled }: Props) {
  const { t } = useTranslation();
  const key = `ZIL_ISSUE_SHOOT_${issueId}`;
  const { data, mutate } = useSWR(key, () => zilService.getIssueShoot(workspaceSlug, projectId, issueId), {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
  });
  const [saving, setSaving] = useState(false);
  const [location, setLocation] = useState("");
  const shoot = data?.shoot ?? null;

  useEffect(() => setLocation(shoot?.location ?? ""), [shoot?.location]);

  if (!data?.is_brand || (isPiece && !shoot)) return null;

  const run = async (request: Promise<TZilIssueShoot>) => {
    setSaving(true);
    try {
      await mutate(await request, { revalidate: false });
    } catch {
      setToast({ type: "error", title: t("zil_shoot.error_title"), message: t("zil_shoot.error") });
    } finally {
      setSaving(false);
    }
  };
  const save = (change: TZilShootChange) => run(zilService.saveIssueShoot(workspaceSlug, projectId, issueId, change));

  const options: TOption[] = [
    { id: NONE, name: t("common.none"), isNone: true },
    ...data.collaborators.map((person: TZilCollaborator) => ({
      id: person.id,
      name: person.name,
      subtitle: t(`zil_shoot.kind.${person.kind}`),
    })),
  ];
  const current = shoot?.filmmaker ?? null;
  const selected = options.find((option) => option.id === (current?.id ?? NONE)) ?? {
    id: current?.id ?? NONE,
    name: current?.name ?? t("common.none"),
  };
  const busy = disabled || saving;

  return (
    <>
      <div className="w-full border-t border-subtle" />
      <IssueDetailSidebarGroup label={t("zil_shoot.title")}>
        {!shoot ? (
          <div className="flex flex-col gap-2">
            <p className="text-caption-md-regular text-tertiary">{t("zil_shoot.make_hint")}</p>
            <div className="flex">
              <Button
                stretch="auto"
                variant="secondary"
                size="sm"
                disabled={busy}
                onClick={() => void save({})}
                label={t("zil_shoot.make")}
              />
            </div>
          </div>
        ) : (
          <>
            <SidebarPropertyListItem icon={CalendarDays} label={t("zil_shoot.date")}>
              <input
                type="date"
                aria-label={t("zil_shoot.date")}
                value={shoot.shoot_date ?? ""}
                disabled={busy}
                onChange={(event) => void save({ shoot_date: event.target.value || null })}
                className={cn(inputClass, { "text-placeholder": !shoot.shoot_date })}
              />
            </SidebarPropertyListItem>
            <SidebarPropertyListItem icon={Clapperboard} label={t("zil_shoot.filmmaker")}>
              <Select<TOption>
                getValues={() => options}
                value={selected}
                onChange={(value: string) => {
                  if (value !== (current?.id ?? NONE)) void save({ filmmaker_id: value === NONE ? null : value });
                }}
                getOptionValue={(option) => option.id}
                getOptionLabel={(option) => option.name}
                getOptionSearchText={(option) => `${option.name} ${option.subtitle ?? ""}`}
                getOptionDescription={(option) => option.subtitle}
                disabled={busy}
                emptyMessage={t("zil_shoot.no_collaborators")}
                pinSelected={false}
                placeholder={t("common.none")}
              >
                <Select.Trigger variant="select-ghost-lg" className="w-full min-w-0 grow">
                  <span className={cn("truncate text-left", !current && "text-placeholder")}>
                    {current?.name ?? t("common.none")}
                  </span>
                </Select.Trigger>
              </Select>
            </SidebarPropertyListItem>
            <SidebarPropertyListItem icon={MapPin} label={t("zil_shoot.location")}>
              <input
                type="text"
                aria-label={t("zil_shoot.location")}
                placeholder={t("zil_shoot.location_placeholder")}
                value={location}
                maxLength={255}
                disabled={busy}
                onChange={(event) => setLocation(event.target.value)}
                onBlur={() => {
                  if (location.trim() !== (shoot.location ?? "")) void save({ location: location.trim() });
                }}
                className={inputClass}
              />
            </SidebarPropertyListItem>
            <SidebarPropertyListItem icon={FolderOpen} label={t("zil_shoot.folder")}>
              {shoot.drive_folder_url ? (
                <a
                  href={shoot.drive_folder_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex min-w-0 items-center gap-1 px-2 text-body-xs-regular text-accent-primary hover:underline"
                >
                  <span className="truncate">{t("zil_shoot.folder_open")}</span>
                  <ExternalLink className="size-3.5 shrink-0" />
                </a>
              ) : (
                <span className="px-2 text-body-xs-regular text-placeholder">
                  {shoot.shoot_date ? t("zil_shoot.folder_none") : t("zil_shoot.folder_needs_date")}
                </span>
              )}
            </SidebarPropertyListItem>
            <SidebarPropertyListItem icon={Layers} label={t("zil_shoot.pieces")}>
              <span className="px-2 text-body-xs-regular text-primary">
                {t("zil_shoot.pieces_count", { count: shoot.pieces })}
                {shoot.with_changes > 0 && (
                  <span className="ml-1 text-warning-primary">
                    · {t("zil_shoot.with_changes", { count: shoot.with_changes })}
                  </span>
                )}
              </span>
            </SidebarPropertyListItem>
            <SidebarPropertyListItem icon={Video} label={t("zil_shoot.recorded")}>
              {shoot.recorded_at ? (
                <span className="flex min-w-0 items-center gap-1 px-2 text-body-xs-regular text-primary">
                  <span className="truncate">{renderFormattedDate(shoot.recorded_at)}</span>
                  {shoot.recorded_link && (
                    <a
                      href={shoot.recorded_link}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={t("zil_shoot.open_footage")}
                      className="grid size-6 shrink-0 place-items-center rounded-sm text-tertiary hover:bg-layer-1 hover:text-primary"
                    >
                      <ExternalLink className="size-3.5" />
                    </a>
                  )}
                </span>
              ) : (
                <span className="px-2 text-body-xs-regular text-placeholder">{t("zil_shoot.not_recorded")}</span>
              )}
            </SidebarPropertyListItem>
            <p className="text-caption-md-regular text-tertiary">{t("zil_shoot.follow_hint")}</p>
            <div className="flex">
              <Button
                stretch="auto"
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={() => void run(zilService.deleteIssueShoot(workspaceSlug, projectId, issueId))}
                label={t("zil_shoot.unmake")}
              />
            </div>
          </>
        )}
      </IssueDetailSidebarGroup>
    </>
  );
}
