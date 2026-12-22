/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
// services
import { APIService } from "@/services/api.service";
import type { TZilBrandProject } from "@/services/zil-brand.service";

export type TZilPerson = { id: string; name: string };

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
  /** what the item it was scheduled from is called; "" when there is none */
  title: string;
  /** Metricool's type: "POST", "REEL", "STORY", "TRIAL_REEL" or "" */
  kind: string;
  files: number;
  thumbnail: string;
  /** the work item it was scheduled from; null when it was loaded straight in Metricool */
  issue_id: string | null;
  paused: boolean;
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
  | "service"
  // about a post scheduled from Ops
  | "not_sent"
  | "send_unconfirmed"
  | "edited"
  | "removed"
  | "restored"
  | "different"
  | "orphan"
  | "client_changes"
  | "client_undo"
  | "reason"
  | "by_hand"
  | "collaboration"
  | "brand_stopped";

export type TZilPublicationAlert = {
  id: string;
  kind: TZilPublicationAlertKind;
  network: string;
  /** "connection", "privacy", "file" or "unknown"; for a send that didn't go, its own code */
  cause: string;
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
  /** the post scheduled from Ops it is about, and which of its networks */
  publication: { issue_id: string; title: string; target: string | null } | null;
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
  /** the brand is scheduled from Ops; otherwise, still straight in Metricool */
  from_ops: boolean;
  paused_at: string | null;
  paused_by: TZilPerson | null;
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
  /** the server's general switch for sending to Metricool */
  sending: boolean;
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
  /** nothing of the brand goes out until it is resumed */
  paused: boolean;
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

export type TZilSheetKind = "REEL" | "POST" | "CAROUSEL" | "STORY" | "";

/** What Ops did with a post on one network. */
export type TZilTargetState = "sending" | "scheduled" | "paused" | "by_hand" | "unconfirmed" | "failed" | "published";

export type TZilTarget = {
  id: string;
  network: string;
  handle: string;
  state: TZilTargetState;
  publish_at: string;
  cause: string;
  detail: string;
  url: string | null;
  /** someone deleted it in Metricool: it isn't going out */
  removed: boolean;
  /** nobody answered and Ops already looked twice: a person decides */
  undecided: boolean;
  scheduled_by: TZilPerson | null;
};

export type TZilSheetFile = {
  /** "asset:…", "drive:…" or "metricool:…" */
  key: string;
  name: string;
  type: string;
  size?: number | null;
  width?: number | null;
  height?: number | null;
  seconds?: number | null;
  /** nobody could open it */
  broken?: boolean;
};

export type TZilProblem = {
  code: string;
  /** "block" stops it; "warn" and "note" only tell */
  level: "block" | "warn" | "note";
  field: string;
  network: string;
  data: Record<string, unknown>;
};

export type TZilApproval = {
  status: "team" | "waiting" | "approved" | "changed" | "outside" | "unknown";
  by: string | null;
  at: string | null;
  changes: { field: string; network: string; before: unknown; after: unknown }[];
  outside: { who: string; when: string; reason: string } | null;
};

/** A post as it goes out, with what stops it and where it is. */
export type TZilSheet = {
  issue: {
    id: string;
    name: string;
    sequence_id: number;
    date: string | null;
    time: string | null;
    state: { name: string; color: string; group: string } | null;
  };
  kind: TZilSheetKind;
  networks: string[];
  text: string;
  /** only the networks with a text of their own */
  texts: Record<string, string>;
  files: TZilSheetFile[];
  cover: { ms: number | null; file: TZilSheetFile | null };
  /** the chosen frame, small, as a data URL */
  cover_preview: string;
  needs_cover: boolean;
  first_comment: string;
  collaborators: string[];
  video_title: string;
  by_hand: boolean;
  by_hand_note: string;
  problems: TZilProblem[];
  group: "done" | "client" | "fix" | "review" | "ready";
  /** what the person has in front: sent back so nothing changes under their feet */
  print: string;
  reviewed: { at: string; by: TZilPerson | null } | null;
  approval: TZilApproval;
  targets: TZilTarget[];
  state: TZilTargetState | null;
  /** a change on its way to Metricool */
  pending: boolean;
  item_changes: ("text" | "files" | "labels")[];
};

export type TZilPublicationEvent = {
  id: string;
  kind: string;
  network: string;
  at: string;
  /** null when it was Ops itself */
  actor: TZilPerson | null;
  data: Record<string, unknown>;
};

export type TZilDeviation = {
  target: string;
  network: string;
  kind: "edited" | "removed" | "restored" | "different" | "orphan";
  changed: string[];
  there: { text: string; date: string; files: number; thumbnail: string } | null;
  twice: boolean;
};

export type TZilActionResult = { ok?: true; error?: string; detail?: string };

export type TZilFullSheet = TZilSheet & {
  source: { from: string; before: string; own: string[]; item_text: string };
  item_files: TZilSheetFile[];
  flags: Record<string, string>;
  repeat_accepted: boolean;
  events: TZilPublicationEvent[];
  deviations: TZilDeviation[];
  note: string;
  sending: boolean;
  account: { name: string; handles: Record<string, string>; from_ops: boolean; paused: boolean } | null;
  /** what became of a change to something already scheduled */
  result: { pending: boolean; results: Record<string, TZilActionResult> } | null;
};

export type TZilSheetChange = Partial<{
  kind: TZilSheetKind;
  networks: string[];
  text: string;
  /** null gives the network back the shared text */
  texts: Record<string, string | null>;
  /** their keys, in order */
  files: string[];
  cover: { ms?: number | null; file?: string | null };
  cover_preview: string;
  first_comment: string;
  collaborators: string[];
  video_title: string;
  by_hand: boolean;
  by_hand_note: string;
  date: string | null;
  time: string | null;
}>;

export type TZilSheetSave = TZilSheetChange & {
  /** the print the change was made on */
  seen?: string;
  /** it repeats another post on purpose */
  repeat?: true;
  /** approved outside the portal, or changed since for a reason */
  outside?: { who: string; reason: string };
  /** over what someone changed in Metricool */
  over?: true;
  /** take these from the work item again */
  follow?: ("text" | "files" | "networks" | "kind")[];
};

export type TZilPlan = {
  sending: boolean;
  /** what the team keeps in mind when publishing this brand */
  note: string;
  from_ops: boolean;
  paused: boolean;
  linked: boolean;
  /** the brand's user on each network */
  handles: Record<string, string>;
  posts: TZilSheet[];
};

export type TZilSendAnswer = { networks?: string[]; error?: string; problems?: TZilProblem[] };

export type TZilPublicationAction =
  | "cancel"
  | "pause"
  | "resume"
  | "look"
  | "resend"
  | "done"
  | "bring"
  | "push"
  | "keep"
  | "unflag"
  | "ask_client";

/** What is, or was, in Metricool, by work item. */
export type TZilPublicationMarks = Record<
  string,
  {
    state: TZilTargetState | null;
    live: boolean;
    networks: string[];
    removed: string[];
    alert: { kind: TZilPublicationAlertKind; network: string } | null;
    publish_at: string;
  }
>;

export type TZilMoveResult = { ok?: true; pending?: true; error?: string; problems?: TZilProblem[] };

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

  private base(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-publications`;
  }

  /** `month`: "2026-12". */
  async getPlan(workspaceSlug: string, projectId: string, month: string): Promise<TZilPlan> {
    return this.get(`${this.base(workspaceSlug, projectId)}/plan/`, { params: { month } })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getSheet(workspaceSlug: string, projectId: string, issueId: string): Promise<TZilFullSheet> {
    return this.get(`${this.base(workspaceSlug, projectId)}/posts/${issueId}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async saveSheet(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: TZilSheetSave
  ): Promise<TZilFullSheet> {
    return this.put(`${this.base(workspaceSlug, projectId)}/posts/${issueId}/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** "Está bien", for exactly what `print` stands for. */
  async review(workspaceSlug: string, projectId: string, issueId: string, print: string): Promise<void> {
    return this.post(`${this.base(workspaceSlug, projectId)}/posts/${issueId}/review/`, { print })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** `looked`: the ones a network refused before and a person saw aren't on the account. */
  async schedule(
    workspaceSlug: string,
    projectId: string,
    issues: string[],
    looked: string[] = []
  ): Promise<Record<string, TZilSendAnswer>> {
    return this.post(`${this.base(workspaceSlug, projectId)}/send/`, { issues, looked })
      .then((response) => response?.data?.results)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** On one of the post's networks, or on all of them without `target`. */
  async act(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    action: TZilPublicationAction,
    data: { target?: string; looked?: true; url?: string; flag?: string } = {}
  ): Promise<Record<string, TZilActionResult>> {
    return this.post(`${this.base(workspaceSlug, projectId)}/posts/${issueId}/action/`, { action, ...data })
      .then((response) => response?.data?.results)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The address of one of the post's files, from Ops itself. */
  mediaUrl(workspaceSlug: string, projectId: string, issueId: string, key: string): string {
    return `${API_BASE_URL}${this.base(workspaceSlug, projectId)}/posts/${issueId}/media/?key=${encodeURIComponent(key)}`;
  }

  async createStories(
    workspaceSlug: string,
    projectId: string,
    data: { date: string; networks: string[]; stories: { name: string; time: string }[] }
  ): Promise<string[]> {
    return this.post(`${this.base(workspaceSlug, projectId)}/stories/`, data)
      .then((response) => response?.data?.issues)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async getMarks(workspaceSlug: string, projectId: string): Promise<TZilPublicationMarks> {
    return this.get(`${this.base(workspaceSlug, projectId)}/states/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async move(
    workspaceSlug: string,
    projectId: string,
    issues: string[],
    days: number
  ): Promise<Record<string, TZilMoveResult>> {
    return this.post(`${this.base(workspaceSlug, projectId)}/move/`, { issues, days })
      .then((response) => response?.data?.results)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** A post loaded straight in Metricool is this work item. */
  async linkPost(workspaceSlug: string, projectId: string, post: string, issue: string): Promise<void> {
    return this.post(`${this.base(workspaceSlug, projectId)}/link/`, { post, issue })
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async saveSettings(
    workspaceSlug: string,
    projectId: string,
    data: { note?: string; paused?: boolean; from_ops?: boolean }
  ): Promise<void> {
    return this.put(`${this.base(workspaceSlug, projectId)}/settings/`, data)
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Stops, or restarts, every brand of the workspace. */
  async pauseAll(workspaceSlug: string, paused: boolean): Promise<void> {
    return this.post(`/api/workspaces/${workspaceSlug}/zil-publications/pause/`, { paused })
      .then(() => undefined)
      .catch((error) => {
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
