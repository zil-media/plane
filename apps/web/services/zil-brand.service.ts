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
  TZilPublishable,
  TZilPublishResult,
  TZilSharePreview,
  TZilShareResult,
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

/** What a fact about the brand is about, in the order a script writer needs it. */
export const ZIL_KNOWLEDGE_TOPICS = ["limits", "voice", "content", "visual", "business", "process"] as const;
export type TZilKnowledgeTopic = (typeof ZIL_KNOWLEDGE_TOPICS)[number];

/** Who said a fact, when, and the words they used. */
type TZilKnowledgeOrigin = {
  said_by: string;
  said_on: string | null;
  /** their literal words; "" when a person wrote the fact without them */
  quote: string;
  source: "script" | "publication" | "whatsapp" | "call" | "file" | "team";
  /** where it came from, for people ("Llamada del 23/12"); "" for the team's own */
  source_label: string;
};

/** What a fact replaced: how it read, and who changed it and why. */
export type TZilKnowledgeBefore = TZilKnowledgeOrigin & {
  id: string;
  text: string;
  ended_at: string | null;
  ended_by: string | null;
  ended_reason: string;
};

/** One fact about the brand: the same for every workspace that works it. */
export type TZilKnowledge = TZilKnowledgeOrigin & {
  id: string;
  topic: TZilKnowledgeTopic;
  text: string;
  /** a fact, a legal limit, something not negotiable; false: a preference */
  fixed: boolean;
  side: "client" | "team";
  source_ref: string;
  /** where it opens in Ops, when it came from a script or a post */
  source_path: string | null;
  status: "current" | "replaced" | "retired";
  author: { id: string | null; name: string; agent: boolean };
  created_at: string;
  /** the ones it replaced, newest first */
  previous: TZilKnowledgeBefore[];
  ended_at: string | null;
  ended_by: string | null;
  ended_reason: string;
};

export type TZilKnowledgeList = {
  items: TZilKnowledge[];
  retired: TZilKnowledge[];
  /** until when what the client said was read, and by whom; null while nobody did */
  pass: { read_until: string; by: string; note: string } | null;
  can_edit: boolean;
};

/** A fact as a person writes it; `id` is theirs, so sending it twice makes only one. */
export type TZilKnowledgeInput = Pick<TZilKnowledge, "id" | "topic" | "text" | "fixed"> &
  Partial<Pick<TZilKnowledge, "side" | "said_by" | "said_on" | "quote">>;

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

  private knowledge(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-brand/knowledge`;
  }

  /** What is known of the brand: the current facts, the retired ones and when it was last reviewed. */
  async getKnowledge(workspaceSlug: string, projectId: string): Promise<TZilKnowledgeList> {
    return this.get(`${this.knowledge(workspaceSlug, projectId)}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async addKnowledge(workspaceSlug: string, projectId: string, data: TZilKnowledgeInput): Promise<TZilKnowledge> {
    return this.post(`${this.knowledge(workspaceSlug, projectId)}/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Correct how a fact is written: the client's words and where they came from never change. `was`: how what
   * changes read, so another person's correction made meanwhile isn't written over. */
  async correctKnowledge(
    workspaceSlug: string,
    projectId: string,
    knowledgeId: string,
    changes: Partial<Pick<TZilKnowledge, "topic" | "text" | "fixed">>,
    was: Partial<Pick<TZilKnowledge, "topic" | "text" | "fixed">>
  ): Promise<TZilKnowledge> {
    return this.patch(`${this.knowledge(workspaceSlug, projectId)}/${knowledgeId}/`, { ...changes, was })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The client changed their mind: the new fact, which keeps the old one in its history. */
  async replaceKnowledge(
    workspaceSlug: string,
    projectId: string,
    knowledgeId: string,
    data: TZilKnowledgeInput & { reason?: string }
  ): Promise<TZilKnowledge> {
    return this.post(`${this.knowledge(workspaceSlug, projectId)}/${knowledgeId}/replace/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async retireKnowledge(
    workspaceSlug: string,
    projectId: string,
    knowledgeId: string,
    reason: string
  ): Promise<TZilKnowledge> {
    return this.post(`${this.knowledge(workspaceSlug, projectId)}/${knowledgeId}/retire/`, { reason })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async restoreKnowledge(workspaceSlug: string, projectId: string, knowledgeId: string): Promise<TZilKnowledge> {
    return this.post(`${this.knowledge(workspaceSlug, projectId)}/${knowledgeId}/restore/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The posts the client sees and the ones in the works they don't (for "Compartir con el cliente"). */
  async getPublishable(workspaceSlug: string, projectId: string): Promise<TZilPublishable> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/publish/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Share the chosen posts with the brand's clients, and email them about the calendar of `notify` ("2027-01"). */
  async publishPosts(
    workspaceSlug: string,
    projectId: string,
    issueIds: string[],
    notify?: string
  ): Promise<TZilPublishResult> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/publish/`, {
      issue_ids: issueIds,
      notify,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Whether this post is shared, and what it lacks. */
  async getSharePreview(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilSharePreview> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/share/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data ?? error;
      });
  }

  /** Share the post with the client, in whatever state it is (they get one email). */
  async shareWithClient(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilShareResult> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/share/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data ?? error;
      });
  }

  /** The client stops seeing the post. */
  async stopSharingWithClient(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilShareResult> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-portal/posts/${issueId}/share/`)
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
    limits: Partial<Pick<TZilPortalSettings, "change_rounds" | "change_days">> & {
      script_review?: { agent?: boolean; rounds?: number; approver?: string | null };
    }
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
