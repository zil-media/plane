/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
// services
import type { TZilClientAssetInput, TZilPortalSettings } from "@plane/types";
import type {
  TZilBrandAsset,
  TZilBrandOps,
  TZilBrandOpsChanges,
  TZilKnowledge,
  TZilKnowledgeInput,
  TZilKnowledgeList,
} from "@/services/zil-brand.service";
import { ZilBrandService } from "@/services/zil-brand.service";
// hooks
import { useProject } from "@/hooks/store/use-project";
import { useProjectView } from "@/hooks/store/use-project-view";

const zilBrandService = new ZilBrandService();

// plane.utils.zil_client_portal.CALENDAR_VIEW
const CONTENT_CALENDAR_VIEW = "Calendario de contenidos";

/** The Zil projects (brands and "Migración") of the workspace the person is a member of. */
export function useZilMyBrands(workspaceSlug: string | undefined) {
  const { data, isLoading, error, mutate } = useSWR(
    workspaceSlug ? `ZIL_MY_BRANDS_${workspaceSlug}` : null,
    workspaceSlug ? () => zilBrandService.listMyBrands(workspaceSlug) : null,
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  return { brands: data ?? [], isLoading, error, mutate };
}

/** The brand of a project, when it is a brand's (undefined otherwise or while loading). */
export function useZilProjectBrandProject(workspaceSlug: string | undefined, projectId: string | undefined) {
  const { brands } = useZilMyBrands(workspaceSlug);
  return brands.find((brand) => brand.project_id === projectId && brand.kind === "brand");
}

/** A brand project's content calendar, the saved view the client portal seeds for it: whether the project
 * can have one, and its id once the project's views are loaded (asking for them is up to the caller).
 * `showsViews` is for the menu's Views: a brand has it when someone saved a view besides its calendar,
 * which has an entry of its own. */
export function useZilContentCalendar(workspaceSlug: string | undefined, projectId: string) {
  const isBrandProject = !!useZilProjectBrandProject(workspaceSlug, projectId);
  const { getPartialProjectById } = useProject();
  const { getProjectViews } = useProjectView();
  const hasViews = !!getPartialProjectById(projectId)?.issue_views_view;
  const canHaveOne = isBrandProject && hasViews;
  const views = canHaveOne ? getProjectViews(projectId) : undefined;
  const viewId = views?.find((view) => view.name === CONTENT_CALENDAR_VIEW)?.id;
  const showsViews = isBrandProject ? !!views?.some((view) => view.id !== viewId) : hasViews;
  return { canHaveOne, viewId, showsViews };
}

export function useZilProjectBrand(workspaceSlug: string | undefined, projectId: string | undefined) {
  const { data, isLoading, error, mutate } = useSWR(
    workspaceSlug && projectId ? `ZIL_PROJECT_BRAND_${projectId}` : null,
    workspaceSlug && projectId ? () => zilBrandService.getProjectBrand(workspaceSlug, projectId) : null,
    // the brand's sub-pages share it: going from one to another doesn't ask Zil again
    { revalidateOnFocus: false, shouldRetryOnError: false, dedupingInterval: 60_000 }
  );
  /** Saves what Ops keeps on the brand, shown at once and without asking Zil again; undone if it fails. */
  const updateOps = async (changes: TZilBrandOpsChanges) => {
    if (!workspaceSlug || !projectId || !data) return;
    const previous = data.ops;
    // a change to some units' Responsable leaves the other units as they are
    const merge = (ops: TZilBrandOps): TZilBrandOps => {
      const { responsibles, ...rest } = changes;
      if (!responsibles) return { ...ops, ...rest };
      const changed = new Map(responsibles.map((unit) => [unit.workspace_id, unit]));
      return {
        ...ops,
        ...rest,
        responsibles: ops.responsibles.map((unit) => changed.get(unit.workspace_id) ?? unit),
      };
    };
    await mutate((current) => (current ? { ...current, ops: merge(current.ops) } : current), {
      revalidate: false,
    });
    try {
      const { ops } = await zilBrandService.updateProjectBrandOps(workspaceSlug, projectId, changes);
      await mutate((current) => (current ? { ...current, ops } : current), { revalidate: false });
    } catch (failure) {
      await mutate((current) => (current ? { ...current, ops: previous } : current), { revalidate: false });
      throw failure;
    }
  };
  const setAssets = (update: (assets: TZilBrandAsset[]) => TZilBrandAsset[]) =>
    mutate(
      (current) =>
        current?.sheet
          ? { ...current, sheet: { ...current.sheet, assets: update(current.sheet.assets ?? []) } }
          : current,
      { revalidate: false }
    );
  const createAsset = async (input: TZilClientAssetInput) => {
    if (!workspaceSlug || !projectId) return;
    const saved = await zilBrandService.createBrandAsset(workspaceSlug, projectId, input);
    await setAssets((assets) => [...assets, saved]);
  };
  const updateAsset = async (assetId: string, changes: TZilClientAssetInput) => {
    if (!workspaceSlug || !projectId) return;
    const saved = await zilBrandService.updateBrandAsset(workspaceSlug, projectId, assetId, changes);
    await setAssets((assets) => assets.map((asset) => (asset.id === assetId ? saved : asset)));
  };
  const deleteAsset = async (assetId: string) => {
    if (!workspaceSlug || !projectId) return;
    await zilBrandService.deleteBrandAsset(workspaceSlug, projectId, assetId);
    await setAssets((assets) => assets.filter((asset) => asset.id !== assetId));
  };
  return { data, isLoading, error, updateOps, createAsset, updateAsset, deleteAsset };
}

/** What is known of a brand, and the ways a person changes it: each shows at once what the server answered. */
export function useZilKnowledge(workspaceSlug: string, projectId: string) {
  const { data, error, mutate } = useSWR(
    `ZIL_BRAND_KNOWLEDGE_${projectId}`,
    () => zilBrandService.getKnowledge(workspaceSlug, projectId),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  /** Puts the saved fact where it goes now, in place of `replacedId` when it took over from another. */
  const save = async (request: Promise<TZilKnowledge>, replacedId?: string) => {
    let saved: TZilKnowledge;
    try {
      saved = await request;
    } catch (failure) {
      // someone else may have changed it first: show what there is now
      void mutate();
      throw failure;
    }
    const place = (facts: TZilKnowledge[], belongs: boolean) => {
      const at = facts.findIndex((fact) => fact.id === saved.id || fact.id === replacedId);
      // the last retired goes first, like the server answers them
      if (at < 0) return !belongs ? facts : saved.status === "retired" ? [saved, ...facts] : [...facts, saved];
      return facts.flatMap((fact, index) => (index !== at ? [fact] : belongs ? [saved] : []));
    };
    await mutate(
      (now): TZilKnowledgeList | undefined =>
        now && {
          ...now,
          items: place(now.items, saved.status === "current"),
          retired: place(now.retired, saved.status === "retired"),
        },
      { revalidate: false }
    );
  };
  return {
    data,
    error,
    add: (input: TZilKnowledgeInput) => save(zilBrandService.addKnowledge(workspaceSlug, projectId, input)),
    correct: (
      id: string,
      changes: Partial<Pick<TZilKnowledge, "topic" | "text" | "fixed">>,
      was: Partial<Pick<TZilKnowledge, "topic" | "text" | "fixed">>
    ) => save(zilBrandService.correctKnowledge(workspaceSlug, projectId, id, changes, was)),
    replace: (id: string, input: TZilKnowledgeInput & { reason?: string }) =>
      save(zilBrandService.replaceKnowledge(workspaceSlug, projectId, id, input), id),
    retire: (id: string, reason: string) => save(zilBrandService.retireKnowledge(workspaceSlug, projectId, id, reason)),
    restore: (id: string) => save(zilBrandService.restoreKnowledge(workspaceSlug, projectId, id)),
  };
}

/** The work items whose Drive video the brand's clients can't open; nothing for other projects. */
export function useZilVideoAlerts(workspaceSlug: string | undefined, projectId: string | undefined) {
  const brand = useZilProjectBrandProject(workspaceSlug, projectId);
  const { data } = useSWR(
    workspaceSlug && projectId && brand ? `ZIL_VIDEO_ALERTS_${projectId}` : null,
    workspaceSlug && projectId ? () => zilBrandService.getVideoAlerts(workspaceSlug, projectId) : null,
    { revalidateOnFocus: true, shouldRetryOnError: false }
  );
  return data?.issues ?? {};
}

/** The brand's client portal, from the Marca tab: turning it on invites the clients; resend one's link. */
export function useZilProjectPortal(workspaceSlug: string | undefined, projectId: string | undefined) {
  const { data, isLoading, mutate } = useSWR(
    workspaceSlug && projectId ? `ZIL_PROJECT_PORTAL_${projectId}` : null,
    workspaceSlug && projectId ? () => zilBrandService.getProjectPortal(workspaceSlug, projectId) : null,
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  const save = async (request: Promise<TZilPortalSettings>) => {
    const portal = await request;
    await mutate(portal, { revalidate: false });
    return portal;
  };
  const setEnabled = (enabled: boolean) =>
    workspaceSlug && projectId ? save(zilBrandService.setProjectPortal(workspaceSlug, projectId, enabled)) : undefined;
  const resendInvite = (clientId: string) =>
    workspaceSlug && projectId
      ? save(zilBrandService.resendPortalInvite(workspaceSlug, projectId, clientId))
      : undefined;
  const setLimits = (limits: Parameters<typeof zilBrandService.setPortalLimits>[2]) =>
    workspaceSlug && projectId ? save(zilBrandService.setPortalLimits(workspaceSlug, projectId, limits)) : undefined;
  const refresh = () => mutate();
  return { portal: data, isLoading, setEnabled, resendInvite, setLimits, refresh };
}

/** Who can be invited to the brand's portal (from Zil Workspace); `can_manage` false hides the controls. */
export function useZilClientAccess(workspaceSlug: string | undefined, projectId: string | undefined, enabled: boolean) {
  const { data, mutate } = useSWR(
    enabled && workspaceSlug && projectId ? `ZIL_CLIENT_ACCESS_${projectId}` : null,
    workspaceSlug && projectId ? () => zilBrandService.getClientAccess(workspaceSlug, projectId) : null,
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  return { access: data, refreshAccess: () => mutate() };
}
