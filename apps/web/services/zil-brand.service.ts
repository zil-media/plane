/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import type {
  TIssueComment,
  TZilClientAccess,
  TZilClientAccessInvite,
  TZilClientAssetInput,
  TZilClientAssetKind,
  TZilPortalSettings,
  TZilPostClientActivity,
  TZilPublishablePost,
  TZilSendPreview,
  TZilSendResult,
  TZilVideoAlerts,
} from "@plane/types";
// services
import { APIService } from "@/services/api.service";

/** A project Zil manages: a brand's (Marca) or the workspace's "Migración" one. */
export type TZilBrandProject = {
  project_id: string;
  identifier: string;
  name: string;
  brand_id: string;
  logo_url: string;
  color: string;
  status: "active" | "archived";
  archived: boolean;
  kind: "brand" | "migration";
};

export type TZilBrandSpecItem = { key: string; label: string; value: string; hint?: string | null };

/** An asset of the brand, owned by Zil. `kind` is missing while Zil runs a version that can't edit it from here. */
export type TZilBrandAsset = {
  id: string;
  type: string;
  kind?: TZilClientAssetKind | null;
  name: string;
  url: string | null;
  externalId?: string | null;
  notes?: string | null;
};

export type TZilBrandSheet = {
  brand: { id: string; name: string; logoUrl: string | null; color: string | null; status: string };
  specs: { strip: TZilBrandSpecItem[]; items: TZilBrandSpecItem[] } | null;
  assets: TZilBrandAsset[] | null;
  /** brand identity files (logo, manual), each with a short-lived signed link */
  files: { id: string; name: string; type: string; url: string | null }[] | null;
  team: { name: string; email: string; role: string | null }[] | null;
  calls:
    | {
        id: string;
        title: string;
        date: string;
        purpose: string | null;
        summary: string | null;
        url: string | null;
      }[]
    | null;
  projects: { workspaceSlug: string; businessUnit: string }[] | null;
};

/** A Drive link of a brand; `name` may be empty. */
export type TZilBrandLink = { name: string; url: string };

/** Someone on the brand's team, in any of the workspaces (Business Units) that work it. */
export type TZilBrandPerson = {
  id: string;
  display_name: string;
  first_name: string;
  last_name: string;
  email: string;
  avatar_url: string;
  /** the workspaces where they work the brand, by name */
  business_units: string[];
  /** the same workspaces, by id */
  business_unit_ids: string[];
};

/** The Responsable of one Business Unit (workspace) that works the brand; null while nobody is. */
export type TZilBrandResponsible = { workspace_id: string; business_unit: string; member_id: string | null };

/** Who gets a brand's notices instead of someone who is away; both days ("2026-12-24") included. */
export type TZilBrandCover = { member_id: string; cover_id: string; starts_on: string; ends_on: string };

/**
 * What Ops itself keeps on a brand, loaded from the "Marca" tab and shared by every workspace that
 * works it. Each field is saved whole; `team` is read-only (who Zil put on the brand).
 */
export type TZilBrandOps = {
  community_manager_ids: string[];
  /** one per unit that works the brand; a change sends the units it changes */
  responsibles: TZilBrandResponsible[];
  materials_links: TZilBrandLink[];
  finals_links: TZilBrandLink[];
  covers: TZilBrandCover[];
  team: TZilBrandPerson[];
};

export type TZilBrandOpsChanges = Partial<Omit<TZilBrandOps, "team">>;

export type TZilProjectBrand = {
  brand: TZilBrandProject;
  ops: TZilBrandOps;
  /** null when Zil said no (or the brand has no sheet), and when Zil could not be reached */
  sheet: TZilBrandSheet | null;
  unavailable: boolean;
};

/** The brands (Marcas) a person works on and a brand's live sheet, read from Zil Workspace. */
export class ZilBrandService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async listMyBrands(workspaceSlug: string): Promise<TZilBrandProject[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/zil-brands/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getProjectBrand(workspaceSlug: string, projectId: string): Promise<TZilProjectBrand> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The posts marked "Visible al cliente", published or not (for "Publicar al cliente"). */
  async getPublishable(workspaceSlug: string, projectId: string): Promise<{ posts: TZilPublishablePost[] }> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/publish/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Publish the chosen posts to the brand's clients (they get one email). */
  async publishPosts(workspaceSlug: string, projectId: string, issueIds: string[]): Promise<{ published: number }> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/publish/`, {
      issue_ids: issueIds,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Whether moving this post into "Aprobación cliente" needs confirming; null when it isn't a brand's post. */
  async getSendPreview(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilSendPreview | null> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/send/`)
      .then((response) => response?.data)
      .catch((error) => {
        if (error?.response?.status === 404) return null;
        throw error?.response?.data ?? error;
      });
  }

  /** Move the post into "Aprobación cliente" and publish it to the client, in one call. */
  async sendToClient(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilSendResult> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/send/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data ?? error;
      });
  }

  /** What the brand's clients did on a post published to them (null when it wasn't). */
  async getPostClientActivity(
    workspaceSlug: string,
    projectId: string,
    issueId: string
  ): Promise<{ activity: TZilPostClientActivity | null }> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/activity/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The work items whose Drive video the brand's clients can't open. */
  async getVideoAlerts(workspaceSlug: string, projectId: string): Promise<TZilVideoAlerts> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/video-alerts/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Who can be invited to the brand's portal and who already was (relayed from Zil Workspace). */
  async getClientAccess(workspaceSlug: string, projectId: string): Promise<TZilClientAccess> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/client-access/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Invite a client to the brand's portal; Zil re-pushes the roster and Ops sends the invitation. */
  async inviteClient(
    workspaceSlug: string,
    projectId: string,
    data: { email: string; name?: string }
  ): Promise<{ invite: TZilClientAccessInvite }> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/client-access/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Remove a client's access to the brand's portal (their Zil invite id). */
  async revokeClientAccess(workspaceSlug: string, projectId: string, inviteId: string): Promise<{ success: true }> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/client-access/${inviteId}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The brand's client portal: on/off, its link and the client accounts (from Zil Workspace). */
  async getProjectPortal(workspaceSlug: string, projectId: string): Promise<TZilPortalSettings> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The rounds of changes per post and the business days to ask for them (0: no limit). */
  async setPortalLimits(
    workspaceSlug: string,
    projectId: string,
    limits: Partial<Pick<TZilPortalSettings, "change_rounds" | "change_days">>
  ): Promise<TZilPortalSettings> {
    return this.patch(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/`, limits)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async setProjectPortal(workspaceSlug: string, projectId: string, enabled: boolean): Promise<TZilPortalSettings> {
    return this.patch(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/`, { enabled })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async resendPortalInvite(workspaceSlug: string, projectId: string, clientId: string): Promise<TZilPortalSettings> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/clients/${clientId}/invite/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The conversation with the brand's clients on a page of the "Cliente" folder. */
  async listPageClientComments(workspaceSlug: string, projectId: string, pageId: string): Promise<TIssueComment[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/pages/${pageId}/zil-client-comments/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async createPageClientComment(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    data: Partial<TIssueComment>
  ): Promise<TIssueComment> {
    return this.post(
      `/api/workspaces/${workspaceSlug}/projects/${projectId}/pages/${pageId}/zil-client-comments/`,
      data
    )
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async updatePageClientComment(
    workspaceSlug: string,
    projectId: string,
    pageId: string,
    commentId: string,
    data: Partial<TIssueComment>
  ): Promise<TIssueComment> {
    return this.patch(
      `/api/workspaces/${workspaceSlug}/projects/${projectId}/pages/${pageId}/zil-client-comments/${commentId}/`,
      data
    )
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async deletePageClientComment(workspaceSlug: string, projectId: string, pageId: string, commentId: string) {
    return this.delete(
      `/api/workspaces/${workspaceSlug}/projects/${projectId}/pages/${pageId}/zil-client-comments/${commentId}/`
    ).catch((error) => {
      throw error?.response?.data;
    });
  }

  async updateProjectBrandOps(
    workspaceSlug: string,
    projectId: string,
    data: TZilBrandOpsChanges
  ): Promise<{ ops: TZilBrandOps }> {
    return this.patch(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async createBrandAsset(
    workspaceSlug: string,
    projectId: string,
    data: TZilClientAssetInput
  ): Promise<TZilBrandAsset> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/assets/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async updateBrandAsset(
    workspaceSlug: string,
    projectId: string,
    assetId: string,
    data: TZilClientAssetInput
  ): Promise<TZilBrandAsset> {
    return this.patch(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/assets/${assetId}/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async deleteBrandAsset(workspaceSlug: string, projectId: string, assetId: string): Promise<void> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/assets/${assetId}/`)
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
