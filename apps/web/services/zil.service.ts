/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
// services
import { APIService } from "@/services/api.service";

export type TZilErpLink = {
  type: "Lead" | "MgmtClient" | "TimeProject";
  name: string;
  url: string;
};

export type TZilErpRefKind = "client" | "project";

/**
 * A picker row. `id` is the select value (unique per row); for clients, `erp_id` / `brand_id` are what gets
 * saved: a client has one row of its own plus one per brand.
 */
export type TZilErpOption = {
  id: string;
  name: string;
  subtitle?: string;
  erp_id?: string;
  brand_id?: string | null;
  /** Clients: the brand's logo (or the client's only brand's). */
  logo_url?: string;
};

export type TZilErpBrand = { id: string; name: string };

/** The client ref also carries the brand the work item belongs to (null = the client itself). */
export type TZilErpRef = {
  id: string;
  name: string;
  url: string;
  brand?: TZilErpBrand | null;
  /** The brand's logo, when it is one of the synced brand projects. */
  logo_url?: string;
} | null;

export type TZilIssueErpRefs = { client: TZilErpRef; project: TZilErpRef };

/** A production collaborator of the brand (portal account), who can be a tanda's filmmaker. */
export type TZilCollaborator = { id: string; email: string; name: string; kind: "filmmaker" | "editor" | "creator" };

/** A work item as a tanda: one shooting day with its pieces (its sub-items). */
export type TZilShoot = {
  id: string;
  issue_id: string;
  shoot_date: string | null;
  location: string;
  filmmaker: TZilCollaborator | null;
  recorded_at: string | null;
  recorded_link: string | null;
  /** the shoot's folder in the brand's Drive (JORNADAS/date), made by Zil Workspace */
  drive_folder_url: string | null;
  pieces: number;
  pieces_by_state: Record<string, number>;
  with_changes: number;
};

export type TZilIssueShoot = { is_brand: boolean; shoot: TZilShoot | null; collaborators: TZilCollaborator[] };

export type TZilShootChange = { shoot_date?: string | null; location?: string; filmmaker_id?: string | null };

export type TZilErpDocTarget = { type: "Lead" | "MgmtClient"; id: string; name: string };

/**
 * Zil Workspace (ERP) bridge for the web app: chips, the work item Cliente/Proyecto properties, and
 * "Guardar en Zil" on work item attachments.
 * See apps/api/plane/authentication/views/zil_sync.py (ZilErpLinksEndpoint).
 */
export class ZilService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async getErpLinks(entityType: "project" | "page", entityId: string): Promise<{ links: TZilErpLink[] }> {
    return this.get(`/api/zil/erp-links/`, {
      params: { entity_type: entityType, entity_id: entityId },
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Projects can be narrowed to the work item's Cliente (and brand). */
  async getErpOptions(
    workspaceSlug: string,
    kind: TZilErpRefKind,
    filter: { clientId?: string | null; brandId?: string | null } = {}
  ): Promise<{ options: TZilErpOption[] }> {
    return this.get(`/api/zil/erp-options/`, {
      params: {
        workspace_slug: workspaceSlug,
        kind,
        ...(filter.clientId && { client_id: filter.clientId }),
        ...(filter.brandId && { brand_id: filter.brandId }),
      },
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getIssueErpRefs(issueId: string): Promise<TZilIssueErpRefs> {
    return this.get(`/api/zil/issue-erp-refs/`, { params: { issue_id: issueId } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async setIssueErpRef(
    issueId: string,
    kind: TZilErpRefKind,
    erpId: string | null,
    brandId: string | null = null
  ): Promise<TZilIssueErpRefs> {
    return this.post(`/api/zil/issue-erp-refs/`, { issue_id: issueId, kind, erp_id: erpId, brand_id: brandId })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getIssueErpDocTargets(issueId: string): Promise<{ targets: TZilErpDocTarget[] }> {
    return this.get(`/api/zil/issue-erp-targets/`, { params: { issue_id: issueId } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async saveIssueAttachmentToZil(issueId: string, assetId: string, target: TZilErpDocTarget): Promise<void> {
    return this.post(`/api/zil/issue-erp-docs/`, {
      issue_id: issueId,
      asset_id: assetId,
      target_type: target.type,
      target_id: target.id,
    })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getIssueShoot(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilIssueShoot> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/zil-shoot/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Make the work item a tanda, or change its date, place or filmmaker. */
  async saveIssueShoot(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    change: TZilShootChange
  ): Promise<TZilIssueShoot> {
    return this.put(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/zil-shoot/`, change)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async deleteIssueShoot(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilIssueShoot> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/zil-shoot/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
