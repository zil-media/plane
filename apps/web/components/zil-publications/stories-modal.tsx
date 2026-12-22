/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import { Plus, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications, useZilItemsRefresh } from "@/hooks/use-zil-publications";
// services
import { IssueAttachmentService } from "@/services/issue/issue_attachment.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { errorCode, networkName, whyText } from "./helpers";

const zilPublicationsService = new ZilPublicationsService();
const attachmentService = new IssueAttachmentService();

const NETWORKS = ["instagram", "facebook"];
// what the API makes at once
const MOST = 20;

type TRow = { key: string; name: string; time: string; file: File | null };
const row = (file: File | null = null, time = "10:00"): TRow => ({
  key: crypto.randomUUID(),
  name: file ? file.name.replace(/\.[^.]+$/, "") : "",
  time,
  file,
});

/** An hour after the previous one, without going into the next day. */
const after = (time: string) => {
  const [hour, minutes] = time.split(":");
  return `${String(Math.min(Number(hour) + 1, 23)).padStart(2, "0")}:${minutes}`;
};

type Props = { workspaceSlug: string; projectId: string; handles: Record<string, string>; onClose: () => void };

/** A day's stories at once: their files are dropped in, each gets its hour, and each becomes an item. */
export function StoriesModal({ workspaceSlug, projectId, handles, onClose }: Props) {
  const { t } = useTranslation();
  const refreshItems = useZilItemsRefresh(workspaceSlug, projectId);
  const input = useRef<HTMLInputElement>(null);
  const [date, setDate] = useState("");
  const [networks, setNetworks] = useState(["instagram"]);
  const [rows, setRows] = useState<TRow[]>([row()]);
  const [creating, setCreating] = useState(false);

  const set = (key: string, patch: Partial<TRow>) =>
    setRows((now) => now.map((one) => (one.key === key ? { ...one, ...patch } : one)));
  const addFiles = (files: File[]) =>
    setRows((now) => {
      const next = now.filter((one) => one.name || one.file);
      for (const file of files) next.push(row(file, next.length ? after(next[next.length - 1].time) : undefined));
      return next.slice(0, MOST);
    });

  const create = async () => {
    setCreating(true);
    try {
      const issues = await zilPublicationsService.createStories(workspaceSlug, projectId, {
        date,
        networks,
        stories: rows.map(({ name, time }) => ({ name: name.trim(), time })),
      });
      const missing: string[] = [];
      for (const [index, issueId] of issues.entries()) {
        const { file, name } = rows[index];
        if (!file) continue;
        try {
          // one at a time: they are videos, and the connection is one
          // oxlint-disable-next-line no-await-in-loop
          await attachmentService.uploadIssueAttachment(workspaceSlug, projectId, issueId, file);
        } catch {
          missing.push(name);
        }
      }
      if (missing.length > 0)
        setToast({
          type: "error",
          title: t("zil_brand.publish.stories_missing"),
          message: missing.join(", "),
        });
      else setToast({ type: "success", title: t("zil_brand.publish.stories_done", { count: issues.length }) });
      refreshItems();
      await refreshZilPublications(projectId);
      onClose();
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
      setCreating(false);
    }
  };

  const complete = date && networks.length > 0 && rows.length > 0 && rows.every((one) => one.name.trim() && one.time);
  return (
    <Dialog open onOpenChange={(open) => !open && !creating && onClose()}>
      <DialogContent size="lg">
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-4 p-5 pb-4">
            <h3 className="text-16 font-medium text-primary">{t("zil_brand.publish.stories")}</h3>
            <button type="button" onClick={onClose} disabled={creating} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 pb-5">
            <div className="flex flex-wrap items-end gap-4">
              <label className="flex flex-col gap-1">
                <span className="text-13 text-tertiary">{t("zil_brand.publish.field_date")}</span>
                <InputGroup size="md">
                  <Input size="md" type="date" value={date} onChange={(event) => setDate(event.target.value)} />
                </InputGroup>
              </label>
              <div className="flex h-8 items-center gap-4">
                {NETWORKS.filter((name) => handles[name]).map((name) => (
                  <label
                    key={name}
                    htmlFor={`stories-${name}`}
                    className="flex cursor-pointer items-center gap-2 text-13 text-primary"
                  >
                    <Checkbox
                      id={`stories-${name}`}
                      checked={networks.includes(name)}
                      onCheckedChange={(on) =>
                        setNetworks((now) => (on ? [...now, name] : now.filter((other) => other !== name)))
                      }
                    />
                    {networkName(name)}
                  </label>
                ))}
              </div>
            </div>
            <ul className="flex flex-col gap-2">
              {rows.map((one) => (
                <li key={one.key} className="flex flex-wrap items-center gap-2">
                  <div className="w-32">
                    <InputGroup size="md">
                      <Input
                        size="md"
                        type="time"
                        value={one.time}
                        aria-label={t("zil_brand.publish.field_time")}
                        onChange={(event) => set(one.key, { time: event.target.value })}
                      />
                    </InputGroup>
                  </div>
                  <div className="min-w-0 flex-1">
                    <InputGroup size="md">
                      <Input
                        size="md"
                        value={one.name}
                        maxLength={255}
                        placeholder={t("zil_brand.publish.story_name")}
                        aria-label={t("zil_brand.publish.story_name")}
                        onChange={(event) => set(one.key, { name: event.target.value })}
                      />
                    </InputGroup>
                  </div>
                  <span className="w-32 truncate text-12 text-tertiary" title={one.file?.name}>
                    {one.file?.name ?? t("zil_brand.publish.no_file")}
                  </span>
                  <IconButton
                    variant="ghost"
                    size="xs"
                    disabled={rows.length === 1}
                    icon={<X className="size-3.5" />}
                    aria-label={t("zil_brand.publish.file_out", { name: one.name })}
                    onClick={() => setRows((now) => now.filter((other) => other.key !== one.key))}
                  />
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                disabled={rows.length >= MOST}
                label={t("zil_brand.publish.stories_files")}
                onClick={() => input.current?.click()}
              />
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                icon={<Plus className="size-3.5" />}
                disabled={rows.length >= MOST}
                label={t("zil_brand.publish.story_add")}
                onClick={() => setRows((now) => [...now, row(null, after(now[now.length - 1].time))])}
              />
              <input
                ref={input}
                type="file"
                multiple
                accept="image/jpeg,image/png,image/webp,video/mp4,video/quicktime"
                className="hidden"
                onChange={(event) => {
                  addFiles([...(event.target.files ?? [])]);
                  event.target.value = "";
                }}
              />
            </div>
          </div>
          <div className="flex items-center justify-end gap-2 border-t border-subtle p-4">
            <Button
              variant="secondary"
              size="lg"
              stretch="auto"
              disabled={creating}
              label={t("cancel")}
              onClick={onClose}
            />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              disabled={!complete || creating}
              label={t(creating ? "zil_brand.publish.uploading" : "zil_brand.publish.stories_create", {
                count: rows.length,
              })}
              onClick={() => void create()}
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
