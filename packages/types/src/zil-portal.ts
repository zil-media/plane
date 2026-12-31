/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TStateGroups } from "./state";

/** A brand's client portal (the space app's /portal screens), as its API returns it. */

export type TZilPortalBrand = {
  id: string;
  name: string;
  logo_url: string | null;
  color: string | null;
  paused: boolean;
  /** whose look the portal wears: the business unit that works the brand */
  unit?: "zil" | "meraki";
  /** a team member looking at what the client sees */
  preview?: boolean;
};

/** The statuses the client reads instead of Ops' states (translated in the portal). */
export type TZilPortalStatus = "preparing" | "review" | "approved" | "scheduled" | "published";

export type TZilPortalMedia = {
  /** an attachment's id, or "drive:<file id>" */
  id: string;
  name: string;
  type: string;
  url: string;
  /** uploaded to Ops, a Drive file Ops streams, or a Drive file Ops can't play right now */
  kind?: "file" | "drive" | "unavailable";
};

/** The second of a post's video a comment points at. */
export type TZilPortalMoment = {
  media: string;
  at: number;
  /** 0:42 */
  label: string;
};

/** What the client can still do on a post: rounds of changes left and until when. */
export type TZilPortalReview = {
  /** null: the brand sets no limit */
  rounds: number | null;
  used: number;
  left: number | null;
  /** ISO; null: no time limit */
  deadline: string | null;
  open: boolean;
  /** why it is closed */
  reason: "not_started" | "expired" | "rounds_used" | "published" | null;
};

/** A change the client is writing, not sent to the team yet. */
export type TZilPortalDraft = {
  id: string;
  text: string;
  moment: TZilPortalMoment | null;
  created_at: string;
};

export type TZilPortalPost = {
  id: string;
  name: string;
  publish_date: string | null;
  /** the hour it goes out, "HH:MM" (Ops' due time); null when none was set */
  publish_time?: string | null;
  status: TZilPortalStatus;
  /** the phase it is in (the Ops state's name), whatever it is */
  phase: string | null;
  phase_group: TStateGroups | null;
  /** the Ops state's color: the calendar block's bar, as in Ops' calendar */
  status_color: string | null;
  network: string | null;
  labels: { name: string; color: string }[];
  thumbnail: TZilPortalMedia | null;
  /** worked out for the posts to review and the one opened (null in the calendar's list) */
  review?: TZilPortalReview | null;
};

/** The approved script shown under a post's copy: only what the client already read. */
export type TZilPortalPostScript = Pick<
  TZilPortalScript,
  "id" | "code" | "title" | "details" | "objective" | "parts" | "sections" | "version"
>;

export type TZilPortalPostDetail = TZilPortalPost & {
  description_html: string;
  /** the text exactly as it goes out, one per different text (or the approved script's copy until the team
   * prepares it, when the description is empty); null: the description */
  copy?: { networks: string[]; text: string }[] | null;
  media: TZilPortalMedia[];
  links: { title: string; url: string }[];
  /** the script the client approved for this post, as they read it (never the team's unsent edits); null when none */
  script?: TZilPortalPostScript | null;
  /** it waits for this client's OK: "Aprobar" moves it on to Programado */
  can_approve?: boolean;
  /** this client just approved it and can still take it back */
  can_undo_approval?: boolean;
};

/** What approving (or taking it back) leaves the post as. */
export type TZilPortalApproval = Pick<
  TZilPortalPostDetail,
  "status" | "phase" | "phase_group" | "status_color" | "can_approve" | "can_undo_approval"
>;

export type TZilPortalComment = {
  id: string;
  html: string;
  created_at: string;
  author: string;
  avatar_url: string | null;
  is_team: boolean;
  is_mine: boolean;
  moment?: TZilPortalMoment | null;
};

export type TZilPortalDocument = {
  id: string;
  name: string;
  updated_at: string;
  /** the sub-folder it is in; null at the top of the "Cliente" folder */
  parent_id?: string | null;
  description_html?: string;
};

export type TZilPortalFolder = {
  id: string;
  name: string;
  parent_id: string | null;
};

export type TZilPortalInvite = {
  email: string;
  brand: string;
  project_id: string;
  needs_password: boolean;
  unit?: "zil" | "meraki";
};

/** The "Portal del cliente" section of the Marca tab. */
export type TZilPortalClientAccess = {
  id: string;
  email: string;
  status: "active" | "invited" | "expired" | "never";
  has_account: boolean;
  /** they got an invitation in the last day that still works */
  just_invited: boolean;
  invited_at: string | null;
  last_login: string | null;
  /** the last time they were in the portal (a session lasts weeks, so not their last login) */
  last_visit: string | null;
};

/** Who reads a brand's scripts before the client does: the agent leaves suggestions, reads each one `rounds`
 * times at most and holds nothing back; without the approval of the person, a script isn't sent. */
export type TZilScriptReviewers = {
  agent: { name: string; on: boolean } | null;
  rounds: number;
  approver: { id: string; name: string } | null;
  /** who can be chosen to approve */
  people: { id: string; display_name: string; avatar_url: string }[];
};

export type TZilPortalSettings = {
  enabled: boolean;
  paused: boolean;
  url: string;
  folder_id: string | null;
  /** rounds of changes per post and business days to ask for them from its first review (0: no limit) */
  change_rounds: number;
  change_days: number;
  script_review: TZilScriptReviewers;
  clients: TZilPortalClientAccess[];
};

/** A client invited to a brand's portal in Zil Workspace (the source of truth), as Ops relays it. */
export type TZilClientAccessInvite = {
  id: string;
  email: string;
  name: string | null;
  invitedAt: string | null;
  opsStatus: string | null;
  opsInvitedAt: string | null;
  opsLastLogin: string | null;
};

/** A contact of the brand's client in Zil Workspace, who can be invited to the portal. */
export type TZilClientAccessContact = {
  email: string;
  name: string | null;
  roles: ("primary" | "operational" | "billing")[];
};

/** `can_manage` is false when Zil says this person can't manage the brand's client access. */
export type TZilClientAccess = {
  can_manage: boolean;
  invites: TZilClientAccessInvite[];
  contacts: TZilClientAccessContact[];
};

/** The work items of a brand whose Drive video its clients can't open (Ops' calendar marks them). */
export type TZilVideoAlerts = {
  issues: Record<string, { link_id: string; title: string; url: string }[]>;
};

/** What the brand's clients did on a post published to them, for its work item in Ops. */
export type TZilPostClientActivity = {
  published_at: string;
  clients: {
    email: string;
    name: string;
    first_seen_at: string | null;
    last_seen_at: string | null;
    /** times they opened it (openings a few minutes apart count once) */
    views: number;
    /** seconds of each video they played, each second once, out of its length */
    videos: { media: string; name: string; watched: number; duration: number; last_watched_at: string }[];
  }[];
  approved_at: string | null;
  approved_by: string | null;
};

/** A post the team can publish to the brand's clients (Ops' "Publicar al cliente"). */
export type TZilPublishablePost = {
  id: string;
  name: string;
  sequence_id: number;
  target_date: string | null;
  target_time: string | null;
  state: string | null;
  state_color: string | null;
  /** has a video or an image (uploaded or a Drive link) */
  has_media: boolean;
  /** the description (the copy the client reads) says something */
  has_copy: boolean;
  /** since when the client sees it; null: they don't */
  published_at: string | null;
};

export type TZilPublishable = {
  posts: TZilPublishablePost[];
  /** emails that hear of a month's calendar */
  clients: string[];
  /** when they last were told of each month: {"2027-01": date} */
  told: Record<string, string>;
};

/** What sharing several posts did: how many were new, how each of those is now, and how many clients got
 * the email about the month's calendar. */
export type TZilPublishResult = {
  published: number;
  notified: number;
  /** nobody was emailed because the month is as they were last told */
  unchanged: boolean;
  posts: Record<string, Pick<TZilShareResult, "label_ids" | "assignee_ids">>;
};

/** What sharing a post with the client would do, for its dialog. */
export type TZilSharePreview = {
  shared: boolean;
  portal_enabled: boolean;
  /** what the post lacks (warnings, they never block) */
  gaps: ("media" | "copy" | "time")[];
  change_rounds: number;
  change_days: number;
};

/** The post after sharing it with the client, or after stopping. */
export type TZilShareResult = { shared: boolean; label_ids: string[]; assignee_ids: string[] };

/** One timed part of a script (Gancho, Desarrollo, Cierre…, named as the team wrote it): what is
 * said, what reads on screen and what is shown. Any of the three can be missing. */
export type TZilPortalScriptPart = {
  id: string;
  label: string;
  /** "0–3 s"; null when the script has no times */
  time: string | null;
  voice: string | null;
  screen: string | null;
  visual: string | null;
};

/** A box of a script the client reads with it, in this order: copy, references, production. */
export type TZilPortalScriptSection = {
  id: string;
  kind: "copy" | "references" | "production";
  html: string;
  /** copy only: the text as it is written, which the client comments on as part "copy" */
  text?: string;
  /** references only: one entry per line (video links are played in place) */
  lines?: string[];
};

/** A script as the client reviews it. */
export type TZilPortalScript = {
  id: string;
  /** the number the team gave it: "P1", "Reel 03" */
  code: string;
  title: string;
  /** the details box, as chips: format, network, length, who speaks */
  details: string[];
  objective: string | null;
  parts: TZilPortalScriptPart[];
  /** a script written as running text, with no parts */
  body_html: string | null;
  /** what the team needs the client to confirm ("[VALIDAR]") */
  questions: { id: string; text: string }[];
  sections: TZilPortalScriptSection[];
  /** false once decided and sent: the client reads it, nothing else */
  waiting?: boolean;
  /** 1, then +1 each time the team sends it again after changes */
  version?: number;
  /** this script's own rounds of changes left and until when */
  review?: TZilPortalReview | null;
  /** on v2 and later: per part, "new" or each field's text before */
  changes?: Record<string, { new?: boolean; voice?: string; screen?: string; visual?: string }>;
  /** on v2 and later: what the client asked for on the copy before */
  previous_feedback?: {
    version: number;
    decision?: TZilPortalScriptDecision;
    comments?: { part_id: string; quote: string; text: string }[];
    answers?: { question: string; answer: string }[];
    reason?: string;
  } | null;
};

export type TZilPortalScriptDecision = "approved" | "changes" | "discarded";

/** A comment of the client on a passage of a script, not sent yet. */
export type TZilPortalScriptComment = {
  id: string;
  part_id: string;
  quote: string;
  /** which of the times those words read in the part */
  nth?: number;
  text: string;
};

/** What the client decided on a script, not sent yet. */
/** What the client thinks of a reference video. */
export type TZilVideoReaction = "fire" | "like" | "laugh" | "wow" | "doubt" | "dislike";

export type TZilPortalScriptVerdict = {
  decision: TZilPortalScriptDecision | null;
  comments: TZilPortalScriptComment[];
  answers: Record<string, string>;
  /** {reference link: reaction}, on the references of the copy they were sent */
  reactions: Record<string, TZilVideoReaction>;
  reason: string;
};

/** A batch of scripts the team sent ("Guiones de diciembre"), reviewed one at a time. */
export type TZilPortalScriptBatch = {
  id: string;
  title: string;
  scripts: TZilPortalScript[];
  /** rounds of changes left and until when (the brand's rules) */
  review: TZilPortalReview | null;
};

/** A batch in the portal's "to review" strip. */
export type TZilPortalScriptBatchCard = {
  id: string;
  title: string;
  count: number;
  reviewed: number;
};

/** A brand in the production portal ("Mis tandas"). */
export type TZilPortalShootBrand = {
  id: string;
  name: string;
  logo_url: string | null;
  color: string | null;
  unit?: "zil" | "meraki";
};

/** A tanda (a shooting day with its pieces) the signed-in collaborator is the filmmaker of. */
export type TZilPortalShoot = {
  id: string;
  name: string;
  shoot_date: string | null;
  location: string;
  recorded_at: string | null;
  pieces: number;
  brand: TZilPortalShootBrand;
};

export type TZilPortalShootLink = { title: string; url: string };

export type TZilPortalShootPiece = {
  id: string;
  name: string;
  description_html: string;
  links: TZilPortalShootLink[];
};

export type TZilPortalShootComment = {
  id: string;
  html: string;
  created_at: string;
  author: string;
  avatar_url: string | null;
  is_mine: boolean;
};

export type TZilPortalShootDetail = Omit<TZilPortalShoot, "pieces"> & {
  description_html: string;
  recorded_link: string | null;
  /** the shoot's folder in the brand's Drive (JORNADAS/date): where the raw footage goes */
  drive_folder_url: string | null;
  links: TZilPortalShootLink[];
  pieces: TZilPortalShootPiece[];
  comments: TZilPortalShootComment[];
};
