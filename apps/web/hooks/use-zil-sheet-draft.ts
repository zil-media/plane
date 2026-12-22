/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { isEqual, omitBy } from "lodash-es";
// plane imports
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
// components
import { errorCode, failuresText, isLive, problemText, whyText } from "@/components/zil-publications/helpers";
// hooks
import { refreshZilPublications, useZilSheet } from "@/hooks/use-zil-publications";
// services
import { IssueAttachmentService } from "@/services/issue/issue_attachment.service";
import type {
  TZilFullSheet,
  TZilProblem,
  TZilPublicationAction,
  TZilSheetChange,
  TZilSheetFile,
  TZilSheetSave,
} from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";

const zilPublicationsService = new ZilPublicationsService();
const attachmentService = new IssueAttachmentService();

// typing waits for a pause; a click is saved at once
const TYPING_MS = 800;

/**
 * One post being prepared. What isn't scheduled yet saves by itself, so it can be left halfway and the
 * checks on screen are always of what is saved. What is already scheduled changes in Metricool, so it
 * only saves when the person says so (`live`).
 */
export function useZilSheetDraft(workspaceSlug: string, projectId: string, issueId: string) {
  const { t } = useTranslation();
  const { data, error, mutate } = useZilSheet(workspaceSlug, projectId, issueId);
  const [changes, setChanges] = useState<TZilSheetChange>({});
  // what the API said no to, while the change is still on screen
  const [refused, setRefused] = useState<TZilProblem[]>([]);
  const [editedThere, setEditedThere] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState<TZilSheetFile[]>([]);
  // what the next save starts from, without waiting for a render
  const latest = useRef<{ sheet?: TZilFullSheet; changes: TZilSheetChange }>({ changes: {} });
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const timer = useRef<number | undefined>(undefined);
  latest.current.sheet = data;
  const live = !!data && isLive(data);

  const keep = (next: TZilSheetChange) => {
    latest.current.changes = next;
    setChanges(next);
  };

  const send = async (extra: TZilSheetSave): Promise<TZilFullSheet> => {
    const { sheet, changes: sent } = latest.current;
    if (!sheet) throw new Error("not loaded");
    // taking something from the item again goes alone: the API reads nothing else with it
    const body = extra.follow ? extra : { ...sent, ...extra };
    if (Object.keys(body).length === 0) return sheet;
    setSaving(true);
    try {
      const next = await zilPublicationsService.saveSheet(workspaceSlug, projectId, issueId, {
        seen: sheet.print,
        ...body,
      });
      latest.current.sheet = next;
      await mutate(next, { revalidate: false });
      const results = next.result?.results ?? {};
      const failed = failuresText(t, results);
      setEditedThere(Object.values(results).some((result) => result.error === "edited_there"));
      if (failed) {
        // Ops stays as it was, and so does what the person wrote
        setToast({ type: "error", title: t("toast.error"), message: failed });
      } else {
        // what was typed while it was saving is still to be saved
        keep(omitBy(latest.current.changes, (value, key) => isEqual(value, sent[key as keyof TZilSheetChange])));
        setRefused([]);
        if (next.result)
          setToast({
            type: "success",
            title: t(next.result.pending ? "zil_brand.publish.changing" : "zil_brand.publish.changed"),
          });
      }
      void refreshZilPublications(projectId);
      return next;
    } catch (failure) {
      const code = errorCode(failure);
      const problems = (failure as { problems?: TZilProblem[] } | undefined)?.problems;
      if (code === "blocked" && problems) setRefused(problems);
      // next to what it is about it may be out of sight
      const message = problems?.length ? problems.map((row) => problemText(t, row)).join(" ") : whyText(t, code);
      setToast({ type: "error", title: t("toast.error"), message });
      if (code === "changed_meanwhile") latest.current.sheet = await mutate();
      throw failure;
    } finally {
      setSaving(false);
    }
  };

  /** Saves what changed, plus `extra`, after whatever is being saved. Fails if it couldn't be saved. */
  const save = (extra: TZilSheetSave = {}): Promise<TZilFullSheet> => {
    window.clearTimeout(timer.current);
    const next = queue.current.then(() => send(extra));
    queue.current = next.catch(() => undefined);
    return next;
  };

  const change = (patch: TZilSheetChange, typing = false) => {
    keep({ ...latest.current.changes, ...patch });
    window.clearTimeout(timer.current);
    // the failure is already on screen
    if (!live) timer.current = window.setTimeout(() => save().catch(() => undefined), typing ? TYPING_MS : 0);
  };

  const leave = useEffectEvent(() => {
    window.clearTimeout(timer.current);
    if (!live && Object.keys(latest.current.changes).length > 0) save().catch(() => undefined);
  });
  useEffect(() => () => leave(), []);

  /** Uploads to the work item, and gives back the file as the post knows it. */
  const upload = async (file: File): Promise<TZilSheetFile | null> => {
    setUploading(true);
    try {
      const attachment = await attachmentService.uploadIssueAttachment(workspaceSlug, projectId, issueId, file);
      const added = { key: `asset:${attachment.id}`, name: file.name, type: file.type, size: file.size };
      setUploaded((now) => [...now, added]);
      return added;
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("attachment.error") });
      return null;
    } finally {
      setUploading(false);
    }
  };

  /** Does something to what is, or was, in Metricool. True when it went well everywhere. */
  const act = async (
    action: TZilPublicationAction,
    more?: { target?: string; looked?: true; url?: string; flag?: string }
  ) => {
    setSaving(true);
    let failed = "";
    try {
      failed = failuresText(t, await zilPublicationsService.act(workspaceSlug, projectId, issueId, action, more));
    } catch (failure) {
      failed = whyText(t, errorCode(failure));
    }
    if (failed) setToast({ type: "error", title: t("toast.error"), message: failed });
    await mutate();
    void refreshZilPublications(projectId);
    setSaving(false);
    return !failed;
  };

  const known = [
    ...(data?.files ?? []),
    ...(data?.item_files ?? []),
    ...(data?.cover.file ? [data.cover.file] : []),
    ...uploaded,
  ];
  const find = (key: string | null | undefined) => known.find((file) => file.key === key);
  // the cover was of another video: the API drops it too when it saves
  const otherVideo = !!changes.files && !!data?.files.length && changes.files[0] !== data.files[0].key;
  const cover = otherVideo ? { ms: null, file: null } : data?.cover;

  return {
    issueId,
    sheet: data,
    failed: !!error && !data,
    live,
    dirty: Object.keys(changes).length > 0,
    saving,
    uploading,
    refused,
    editedThere,
    change,
    save,
    upload,
    act,
    discard: () => {
      keep({});
      setRefused([]);
      setEditedThere(false);
    },
    reload: mutate,
    mediaUrl: (key: string) => zilPublicationsService.mediaUrl(workspaceSlug, projectId, issueId, key),
    /** the post with what is on screen and not saved yet */
    view: data && {
      ...data,
      ...(otherVideo && { cover_preview: "" }),
      ...omitBy(changes, (_, key) => key === "files" || key === "cover" || key === "texts"),
      date: changes.date === undefined ? data.issue.date : changes.date,
      time: changes.time === undefined ? data.issue.time : changes.time,
      texts: (changes.texts ?? data.texts) as Record<string, string>,
      files: changes.files ? changes.files.map(find).filter((file) => file !== undefined) : data.files,
      cover: changes.cover
        ? { ms: changes.cover.ms ?? null, file: find(changes.cover.file) ?? null }
        : (cover ?? data.cover),
    },
  };
}

export type TZilSheetDraft = ReturnType<typeof useZilSheetDraft>;
export type TZilSheetView = NonNullable<TZilSheetDraft["view"]>;
