/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
// services
import { APIService } from "@/services/api.service";
import type { TZilBrandProject } from "@/services/zil-brand.service";

/** Where a post is on one network, worked out by the API from what Metricool last said. */
export type TZilPublicationState =
  | "scheduled"
  | "publishing"
  | "published"
  | "published_no_link"
  | "manual"
  | "late"
  | "not_published"
  | "failed"
  | "draft"
  | "unconfirmed";

export type TZilPublication = {
  id: string;
  /** in the brands' time (Argentina), offset included */
  publish_at: string;
  text: string;
  /** Metricool's type: "POST", "REEL", "STORY", "TRIAL_REEL" or "" */
  kind: string;
  files: number;
  thumbnail: string;
  networks: { network: string; state: TZilPublicationState; url: string | null; detail: string }[];
};

export type TZilPublicationAlertKind =
  | "connection"
  | "account_changed"
  | "failed"
  | "late"
  | "not_published"
  | "draft"
  | "manual"
  | "unconfirmed"
  | "service";

export type TZilPublicationAlert = {
  id: string;
  kind: TZilPublicationAlertKind;
  network: string;
  cause: "" | "connection" | "privacy" | "file" | "unknown" | "auth" | "down";
  detail: string;
  /** the scheduled posts that depend on it */
  at_risk: number;
  opened_at: string;
  taken_by: { id: string; name: string } | null;
  post: TZilPublication | null;
  /** null when it is about Metricool itself, not a brand */
  metricool_url: string | null;
  /** ready to send to the client, in their language */
  client_message: string | null;
  /** only on the board, where the alerts are of several brands */
  project_id?: string | null;
  brand_name?: string | null;
};

/** When Metricool was last read; `stale` when what is shown may be old. */
export type TZilPublicationWatch = { checked_at: string | null; stale: boolean };

export type TZilMetricoolAccount = {
  blog_id: string;
  name: string;
  handles: Record<string, string>;
  /** null until everything ahead was read for the first time */
  checked_at: string | null;
  url: string;
};

export type TZilMetricoolOption = {
  blog_id: string;
  name: string;
  picture: string;
  handles: Record<string, string>;
  /** the other brand that already has it */
  taken_by: string | null;
};

export type TZilMetricoolLink = {
  enabled: boolean;
  can_link: boolean;
  account: TZilMetricoolAccount | null;
  options?: TZilMetricoolOption[];
};

export type TZilPublications = {
  enabled: boolean;
  account: TZilMetricoolAccount | null;
  watch: TZilPublicationWatch;
  alerts: TZilPublicationAlert[];
  posts: TZilPublication[];
};

export type TZilBoardBrand = TZilBrandProject & {
  cms: string[];
  scripts: { draft: number; with_client: number; changes: number; approved: number };
  calendar: { unsent: number; waiting: number; changes: number; approved: number; missing_media: number };
  /** null without a Metricool account (or until it is read for the first time) */
  metricool: { scheduled: number; published: number; failed: number } | null;
  /** its open alerts */
  attention: number;
  /** approved posts on days when Metricool has fewer */
  unscheduled: number;
  unanswered_comments: number;
  last_client_visit_days: number | null;
};

export type TZilBoard = {
  enabled: boolean;
  watch: TZilPublicationWatch | null;
  alerts: TZilPublicationAlert[];
  brands: TZilBoardBrand[];
};

export type TZilAlertAction = "take" | "release" | "resolve";

/** What Metricool has scheduled for the brands and what needs attention, as Ops last read it. */
export class ZilPublicationsService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  /** `month`: "2026-12". */
  async getPublications(workspaceSlug: string, projectId: string, month: string): Promise<TZilPublications> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-publications/`, { params: { month } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getBoard(workspaceSlug: string, month: string): Promise<TZilBoard> {
    return this.get(`/api/workspaces/${workspaceSlug}/zil-brands/board/`, { params: { month } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async actOnAlert(workspaceSlug: string, projectId: string, alertId: string, action: TZilAlertAction): Promise<void> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-publications/alerts/${alertId}/`, {
      action,
    })
      .then(() => undefined)
      .catch((error) => {
        // it closed by itself meanwhile: reading the list again is all there is to do
        if (error?.response?.status === 404) return undefined;
        throw error?.response?.data;
      });
  }

  async getMetricool(workspaceSlug: string, projectId: string, options: boolean): Promise<TZilMetricoolLink> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-metricool/`, {
      params: options ? { options: 1 } : {},
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async linkMetricool(workspaceSlug: string, projectId: string, blogId: string): Promise<TZilMetricoolLink> {
    return this.put(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-metricool/`, { blog_id: blogId })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async unlinkMetricool(workspaceSlug: string, projectId: string): Promise<void> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-metricool/`)
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
