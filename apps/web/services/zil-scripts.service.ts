/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { v4 as uuidv4 } from "uuid";
// plane imports
import { API_BASE_URL } from "@plane/constants";
import type { TZilVideoReaction } from "@plane/types";
// services
import { APIService } from "@/services/api.service";
import type { TZilKnowledge } from "@/services/zil-brand.service";

/** One timed part of a script: what is said, what reads on screen, what is shown. */
export type TZilScriptPart = {
  id: string;
  label: string;
  time: string;
  voice: string;
  screen: string;
  visual: string;
};

export type TZilScriptBox = "copy" | "references" | "production";

/** The details box: what the client reads as chips, plus the post's publish date. */
export type TZilScriptDetails = {
  format: string;
  network: string;
  duration: string;
  kind: "paid" | "organic" | "";
  speaker: string;
};

export type TZilScriptReviewStatus = "draft" | "review" | "approved" | "changes" | "discarded";

/** A fact about the brand as a comment shows it: in the words of who said it. */
export type TZilCommentKnowledge = Pick<
  TZilKnowledge,
  "id" | "text" | "quote" | "said_by" | "said_on" | "source_label" | "status"
>;

/** A comment on a passage of the script: the client's (what they asked for) or the team's (internal). */
export type TZilScriptComment = {
  id: string;
  from: "client" | "team";
  author: string;
  created_at: string;
  text: string;
  /** the passage as it read when it was commented */
  quote: string;
  /** the part it was made on (the client's) */
  part_id?: string;
  /** the block of the text it starts in and which of the times it reads there (the team's) */
  block?: string;
  nth?: number;
  /** the copy the client was reading */
  version?: number | null;
  /** what is known of the brand that backs it (the agent's) */
  knowledge?: TZilCommentKnowledge[];
  agent?: boolean;
  /** what would read in place of the passage, ready to be accepted */
  suggestion?: string | null;
  /** the team's notes under it: the client never sees them */
  replies: { id: string; author: string; created_at: string; text: string; agent?: boolean }[];
  /** who took care of it, when, and how the passage reads since */
  resolved: { by: string; at: string; quote: string | null } | null;
};

/** Where the script is in the review inside the team, before the client gets it: with the agent, returned to
 * who writes it, waiting for the person who approves, approved by them, or read by the agent of a brand where
 * nobody approves. */
export type TZilScriptCheck = {
  state: "agent" | "returned" | "approver" | "approved" | "read";
  /** who has it or, once it is returned, approved or read, who did it */
  by: string;
  /** the agent that already read it */
  read_by: string | null;
  /** the comments it was returned for, or that the agent leaves open to who approves */
  marks: string[];
  at: string;
};

/** A script as the team writes it: the post it lives on and its boxes. */
export type TZilScript = {
  id: string;
  /** the post (work item) the script is the first stage of */
  issue_id: string;
  code: string;
  title: string;
  /** the title Claude suggests while `title` is empty (read-only: the server keeps it) */
  auto_title?: string;
  /** what the client thought of each reference video on the last copy they reviewed */
  reference_reactions?: Record<string, "fire" | "like" | "doubt" | "dislike">;
  details: TZilScriptDetails;
  publish_date: string | null;
  objective: string;
  /** the script as a document, as the team writes it; `parts`, `questions` and `boxes` are read from it */
  body_html: string;
  comments: TZilScriptComment[];
  parts: TZilScriptPart[];
  questions: { id: string; text: string }[];
  boxes: Record<TZilScriptBox, { text: string; client_visible: boolean }>;
  status: TZilScriptReviewStatus;
  /** how its post ended: it went out, or it is from a past month with no record of it; null while on its way */
  outcome: "published" | "unpublished" | null;
  /** the copy the client has: 1, then +1 each time the team sends it again */
  version: number;
  /** edited since the client's copy: "Enviar" sends it as the next version */
  unsent_changes: boolean;
  /** null until someone asks for its review */
  check?: TZilScriptCheck | null;
  /** who would get it if its review were asked for now: null, nobody (the agent has no rounds left) */
  next_reader?: "agent" | "approver" | null;
  /** client comments not answered yet */
  open_comments: number;
  /** the post in Ops ("/slug/browse/ATE-12/"), where the client's comments are */
  issue_path: string;
  /** what the client asked for on the copy they reviewed, while the script has changes to make */
  client_feedback: {
    version: number | null;
    comments: { part_id: string; quote: string; text: string }[];
    answers: { question: string; answer: string }[];
  } | null;
  /** when the panel got this text: a save over another person's newer edit is refused (409) */
  loaded_at: string;
};

/** What the client said on a copy they were sent. */
export type TZilScriptFeedback = {
  decision?: "approved" | "changes" | "discarded";
  comments?: { part_id: string; quote: string; text: string }[];
  answers?: { question: string; answer: string }[];
  /** what they thought of each reference video, in the team's order */
  reactions?: { link: string; reaction: TZilVideoReaction }[];
  reason?: string;
};

/** A copy in the script's history: sent to the client (v1, v2…), a stretch of the team's work, or what
 * someone was writing when a teammate's save got in first ("aside": it never was the script's text). */
export type TZilScriptVersion = {
  id: string;
  kind: "sent" | "edit" | "aside";
  number: number | null;
  author: string | null;
  created_at: string;
  updated_at: string;
  content: Pick<TZilScript, "title" | "auto_title" | "details" | "objective" | "parts" | "questions" | "boxes">;
  feedback: TZilScriptFeedback;
};

export type TZilScriptBatch = {
  id: string;
  title: string;
  created_at: string;
  scripts: TZilScript[];
  /** its tanda ("Armar tanda"): the shooting day of its approved scripts */
  shoot?: { issue_id: string; path: string; pieces: number } | null;
  /** approved scripts of the batch in no tanda yet: what "Armar tanda" takes */
  approved_pending?: number;
  /** after sending: how many went, and how many of the chosen stayed: with something the client asked for
   * still to fix, changed after this panel loaded them, incomplete, or already sent like that */
  sent?: number;
  to_fix?: number;
  changed?: number;
  missing?: number;
  already?: number;
  unapproved?: number;
};

/** A new batch; `already_saved` when it's the one an import had been saved as before. */
export type TZilImportedBatch = TZilScriptBatch & { already_saved?: boolean };

/** A script read from an imported document, before it is created (what the preview shows). */
export type TZilScriptDraft = Pick<
  TZilScript,
  "title" | "details" | "publish_date" | "objective" | "parts" | "questions" | "boxes"
>;

/** An import: the template reads at once; any other document is sorted by Claude in the background. */
export type TZilScriptImport = {
  id: string;
  status: "working" | "done" | "failed";
  /** the tab name the document suggests ("Enero"), or "" */
  batch_title: string;
  scripts: TZilScriptDraft[];
  /** why it failed, for the person ("too_long", "no_scripts", "slow", "claude") */
  error: string;
  /** read without Claude: each script with its text as it came */
  plain: boolean;
};

/** This window: the same person can have a script open in two, and one doesn't write over the other. */
const WINDOW = uuidv4();

/**
 * The scripts of a brand (the "Guiones" tab): batches written directly in Ops, one post per script.
 */
export class ZilScriptsService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  private base(workspaceSlug: string, projectId: string) {
    return `/api/workspaces/${workspaceSlug}/projects/${projectId}/zil-scripts`;
  }

  async batches(workspaceSlug: string, projectId: string): Promise<{ batches: TZilScriptBatch[] }> {
    return this.get(`${this.base(workspaceSlug, projectId)}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The script of a post (work item), as the team has it; null when the post has none. */
  async byIssue(workspaceSlug: string, projectId: string, issueId: string): Promise<{ script: TZilScript | null }> {
    return this.get(`${this.base(workspaceSlug, projectId)}/by-issue/${issueId}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async createBatch(
    workspaceSlug: string,
    projectId: string,
    data: { title: string; count: number } | { title: string; scripts: TZilScriptDraft[]; import_id: string }
  ): Promise<TZilImportedBatch> {
    return this.post(`${this.base(workspaceSlug, projectId)}/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async renameBatch(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    title: string
  ): Promise<TZilScriptBatch> {
    return this.patch(`${this.base(workspaceSlug, projectId)}/${batchId}/`, { title })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async addScript(workspaceSlug: string, projectId: string, batchId: string): Promise<TZilScript> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async updateScript(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    script: TZilScript,
    /** nothing was written, only commented: a newer text leaves nothing of this one to keep */
    onlyMarks = false
  ): Promise<TZilScript> {
    return this.put(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${script.id}/`, {
      ...script,
      window: WINDOW,
      only_marks: onlyMarks,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async deleteScript(workspaceSlug: string, projectId: string, batchId: string, scriptId: string): Promise<void> {
    return this.delete(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${scriptId}/`)
      .then(() => undefined)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Comment a passage (`quote`) or reply to a comment (`parent`). Answers every comment of the script. */
  async addComment(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scriptId: string,
    comment: { id: string; text: string; quote?: string; block?: string; nth?: number; parent?: string }
  ): Promise<{ comments: TZilScriptComment[] }> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${scriptId}/comments/`, comment)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Resolve a comment, with how its passage reads now (null: taken out), or open it again. */
  async settleComment(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scriptId: string,
    commentId: string,
    change: { resolved: true; quote: string | null } | { resolved: false }
  ): Promise<{ comments: TZilScriptComment[] }> {
    return this.patch(
      `${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${scriptId}/comments/${commentId}/`,
      change
    )
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async versions(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scriptId: string
  ): Promise<{ versions: TZilScriptVersion[] }> {
    return this.get(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${scriptId}/versions/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Put an earlier copy back as the text being edited (the current one stays in the history). */
  async restoreVersion(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scriptId: string,
    versionId: string
  ): Promise<TZilScript> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${scriptId}/versions/`, {
      version: versionId,
      window: WINDOW,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Asks for the review inside the team of some scripts; `straight`: from who approves, without the agent. */
  async askReview(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scripts: string[],
    straight = false
  ): Promise<TZilScriptBatch> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/review/`, { scripts, straight })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The person who approves says yes, or gives it back to who writes it. */
  async answerReview(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    script: TZilScript,
    answer: "approved" | "returned"
  ): Promise<TZilScriptBatch> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/scripts/${script.id}/review/`, {
      answer,
      // they answer about the text they read
      loaded_at: script.loaded_at,
      window: WINDOW,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** "Armar tanda": the batch's tanda takes the posts of its approved scripts (made the first time). */
  async shootBatch(workspaceSlug: string, projectId: string, batchId: string): Promise<TZilScriptBatch> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/shoot/`, {})
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Send the ready scripts of a batch to the brand's clients (one email). */
  async sendBatch(
    workspaceSlug: string,
    projectId: string,
    batchId: string,
    scripts: TZilScript[]
  ): Promise<TZilScriptBatch> {
    return this.post(`${this.base(workspaceSlug, projectId)}/${batchId}/send/`, {
      scripts: scripts.map((script) => script.id),
      // a text that changed since is not sent without being seen
      seen: Object.fromEntries(scripts.map((script) => [script.id, script.loaded_at])),
      window: WINDOW,
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** The instructions to give Claude: the template it fills, with this brand's options. */
  async importTemplate(workspaceSlug: string, projectId: string): Promise<{ text: string; filename: string }> {
    return this.get(`${this.base(workspaceSlug, projectId)}/import/template/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Read a pasted document or an uploaded file (.docx, .pdf, .txt, .md) into scripts; `plain` leaves
   * Claude out. A file with text answers it as `text`. Fails with the response (none: no connection). */
  async startImport(
    workspaceSlug: string,
    projectId: string,
    input: { text: string; plain?: boolean } | { file: File }
  ) {
    let body: FormData | { text: string; plain?: boolean };
    if ("file" in input) {
      body = new FormData();
      body.append("file", input.file);
    } else body = input;
    return this.post(`${this.base(workspaceSlug, projectId)}/import/`, body)
      .then((response) => response?.data as TZilScriptImport & { text?: string })
      .catch((error) => {
        throw error?.response;
      });
  }

  /** Where an import stands. Fails with the response, so an import that's gone (404) isn't taken for a
   * connection that dropped. */
  async importStatus(workspaceSlug: string, projectId: string, importId: string): Promise<TZilScriptImport> {
    return this.get(`${this.base(workspaceSlug, projectId)}/import/${importId}/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response;
      });
  }
}
