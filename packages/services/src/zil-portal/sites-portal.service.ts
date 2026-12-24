/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
import type {
  TZilPortalApproval,
  TZilPortalBrand,
  TZilPortalComment,
  TZilPortalDocument,
  TZilPortalDraft,
  TZilPortalFolder,
  TZilPortalInvite,
  TZilPortalPost,
  TZilPortalPostDetail,
  TZilPortalReview,
  TZilPortalScriptBatch,
  TZilPortalScriptBatchCard,
  TZilPortalScriptVerdict,
  TZilPortalShoot,
  TZilPortalShootComment,
  TZilPortalShootDetail,
} from "@plane/types";
// api service
import { APIService } from "../api.service";

/**
 * A brand's client portal (/api/public/portal/): the brands of the signed-in client, their
 * calendar, posts, comments and documents, and the invitation link.
 * @remarks Only for the sites (space) app.
 */
export class SitesPortalService extends APIService {
  constructor(BASE_URL?: string) {
    super(BASE_URL || API_BASE_URL);
  }

  private async read<T>(request: Promise<{ data: T }>): Promise<T> {
    return request
      .then((response) => response?.data)
      .catch((error) => {
        // a network failure has no response: still an error the screens can show
        throw error?.response ?? { status: 0 };
      });
  }

  /** `collaborator`: the person is also a production collaborator (their "Mis tandas"). */
  async brands(): Promise<{ brands: TZilPortalBrand[]; collaborator?: boolean }> {
    return this.read(this.get("/api/public/portal/"));
  }

  async brand(projectId: string): Promise<TZilPortalBrand> {
    return this.read(this.get(`/api/public/portal/${projectId}/`));
  }

  async posts(
    projectId: string,
    range: { start: string; end: string }
  ): Promise<{ posts: TZilPortalPost[]; to_review: TZilPortalPost[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/posts/`, { params: range }));
  }

  async retrievePost(projectId: string, postId: string): Promise<TZilPortalPostDetail> {
    return this.read(this.get(`/api/public/portal/${projectId}/posts/${postId}/`));
  }

  async comments(projectId: string, postId: string): Promise<{ comments: TZilPortalComment[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/posts/${postId}/comments/`));
  }

  /** The changes the client is writing on a post (theirs only, not sent yet). */
  async drafts(projectId: string, postId: string): Promise<{ drafts: TZilPortalDraft[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/posts/${postId}/drafts/`));
  }

  async addDraft(
    projectId: string,
    postId: string,
    text: string,
    moment?: { media: string; at: number }
  ): Promise<TZilPortalDraft> {
    return this.read(this.post(`/api/public/portal/${projectId}/posts/${postId}/drafts/`, { text, ...moment }));
  }

  async updateDraft(projectId: string, postId: string, draftId: string, text: string): Promise<TZilPortalDraft> {
    return this.read(this.patch(`/api/public/portal/${projectId}/posts/${postId}/drafts/${draftId}/`, { text }));
  }

  async approvePost(projectId: string, postId: string): Promise<TZilPortalApproval> {
    return this.read(this.post(`/api/public/portal/${projectId}/posts/${postId}/approve/`));
  }

  async undoApprovePost(projectId: string, postId: string): Promise<TZilPortalApproval> {
    return this.read(this.delete(`/api/public/portal/${projectId}/posts/${postId}/approve/`));
  }

  /** The client is in the portal (the API ignores the team previewing it). */
  async recordVisit(projectId: string): Promise<void> {
    return this.read(this.post(`/api/public/portal/${projectId}/visit/`));
  }

  /** The client opened a post. */
  async recordPostView(projectId: string, postId: string): Promise<void> {
    return this.read(this.post(`/api/public/portal/${projectId}/posts/${postId}/view/`));
  }

  /** Seconds of one of the post's videos the client just played, as [[start, end]]. */
  async recordVideoWatch(
    projectId: string,
    postId: string,
    data: { media: string; name: string; duration: number; ranges: [number, number][] }
  ): Promise<void> {
    return this.read(this.post(`/api/public/portal/${projectId}/posts/${postId}/watch/`, data));
  }

  async deleteDraft(projectId: string, postId: string, draftId: string): Promise<void> {
    return this.read(this.delete(`/api/public/portal/${projectId}/posts/${postId}/drafts/${draftId}/`));
  }

  /** Send the client's drafts to the team as one round of changes (after they confirmed). */
  async sendChanges(
    projectId: string,
    postId: string
  ): Promise<{ comments: TZilPortalComment[]; review: TZilPortalReview }> {
    return this.read(this.post(`/api/public/portal/${projectId}/posts/${postId}/send-changes/`, { confirm: true }));
  }

  /** The batches of scripts waiting for the client's review. */
  async scriptBatches(projectId: string): Promise<{ batches: TZilPortalScriptBatchCard[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/scripts/`));
  }

  /** A batch of scripts and the client's decisions not sent yet. */
  async scriptBatch(
    projectId: string,
    batchId: string
  ): Promise<{ batch: TZilPortalScriptBatch; verdicts: Record<string, TZilPortalScriptVerdict> }> {
    return this.read(this.get(`/api/public/portal/${projectId}/scripts/${batchId}/`));
  }

  /** Keep the client's decision on one script (only they see it until they send the review). */
  async saveScriptVerdict(
    projectId: string,
    batchId: string,
    scriptId: string,
    verdict: TZilPortalScriptVerdict,
    /** the copy the client had in front: refused when the team sent a newer one */
    version?: number
  ): Promise<TZilPortalScriptVerdict> {
    return this.read(
      this.put(`/api/public/portal/${projectId}/scripts/${batchId}/${scriptId}/verdict/`, { ...verdict, version })
    );
  }

  /** Send the whole review of a batch to the team (after the client confirmed). */
  async sendScriptReview(projectId: string, batchId: string): Promise<{ review: TZilPortalReview | null }> {
    return this.read(this.post(`/api/public/portal/${projectId}/scripts/${batchId}/send/`, { confirm: true }));
  }

  async documents(projectId: string): Promise<{ folders: TZilPortalFolder[]; documents: TZilPortalDocument[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/documents/`));
  }

  async document(projectId: string, documentId: string): Promise<TZilPortalDocument> {
    return this.read(this.get(`/api/public/portal/${projectId}/documents/${documentId}/`));
  }

  async documentComments(projectId: string, documentId: string): Promise<{ comments: TZilPortalComment[] }> {
    return this.read(this.get(`/api/public/portal/${projectId}/documents/${documentId}/comments/`));
  }

  async addDocumentComment(projectId: string, documentId: string, text: string): Promise<TZilPortalComment> {
    return this.read(this.post(`/api/public/portal/${projectId}/documents/${documentId}/comments/`, { text }));
  }

  async invite(token: string): Promise<TZilPortalInvite> {
    return this.read(this.get(`/api/public/portal/invite/${token}/`));
  }

  /** `sign_in`: the account already has its own password, so it signs in with it (no session made here). */
  async acceptInvite(token: string, password: string): Promise<{ project_id: string; sign_in?: boolean }> {
    return this.read(this.post(`/api/public/portal/invite/${token}/`, { password }));
  }

  /** The production portal: the tandas the signed-in collaborator is the filmmaker of. */
  async shoots(): Promise<{ shoots: TZilPortalShoot[] }> {
    return this.read(this.get("/api/public/portal/shoots/"));
  }

  async shoot(shootId: string): Promise<TZilPortalShootDetail> {
    return this.read(this.get(`/api/public/portal/shoots/${shootId}/`));
  }

  /** "Grabado": the link to the raw footage; the tanda moves to editing. */
  async recordShoot(shootId: string, link: string): Promise<TZilPortalShootDetail> {
    return this.read(this.post(`/api/public/portal/shoots/${shootId}/recorded/`, { link }));
  }

  async addShootComment(shootId: string, text: string): Promise<TZilPortalShootComment> {
    return this.read(this.post(`/api/public/portal/shoots/${shootId}/comments/`, { text }));
  }

  /** A piece that wasn't shot leaves the tanda. */
  async dropShootPiece(shootId: string, pieceId: string): Promise<TZilPortalShootDetail> {
    return this.read(this.delete(`/api/public/portal/shoots/${shootId}/pieces/${pieceId}/`));
  }
}
