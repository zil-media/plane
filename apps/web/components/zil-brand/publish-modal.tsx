/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { TriangleAlert } from "lucide-react";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { CloseOutline } from "@makeplane/propel/icons";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import type { TZilPublishResult } from "@plane/types";
import { renderFormattedDate } from "@plane/utils";
// services
import { ZilBrandService } from "@/services/zil-brand.service";

const zilBrandService = new ZilBrandService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  isOpen: boolean;
  /** only the posts of this month (year * 12 + month), the one a calendar shows; all of them without it */
  month?: number;
  /** what the client gets per post, for the note under the list */
  changeRounds: number;
  changeDays: number;
  /** what changed in each post, for the page behind */
  onPublished?: (posts: TZilPublishResult["posts"]) => void;
  onClose: () => void;
};

/**
 * "Compartir con el cliente", a copy of Ops' transfer modal (cycles/transfer-issues-modal.tsx): the brand's
 * posts in the works, in any state, the team ticks which to share now. The client sees them from then on and
 * their time for changes starts. Already shared ones show since when; a post without a video or image says so.
 * With a month, the team can also notify the client: one email about that calendar, never one per post. It is
 * ticked the first time; later the team chooses, and it can go alone, with what changed since.
 */
export function ZilPublishModal(props: Props) {
  const { workspaceSlug, projectId, isOpen, month, changeRounds, changeDays, onPublished, onClose } = props;
  const { t } = useTranslation();
  const key = isOpen ? `ZIL_PUBLISH_${projectId}` : null;
  const { data, isLoading, mutate } = useSWR(key, () => zilBrandService.getPublishable(workspaceSlug, projectId));
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [publishing, setPublishing] = useState(false);
  // null: nobody touched it
  const [notifyChoice, setNotifyChoice] = useState<boolean | null>(null);
  const inMonth = (date: string | null) => {
    if (month === undefined) return true;
    const [year, monthOfYear] = (date ?? "").split("-").map(Number);
    return year * 12 + monthOfYear - 1 === month;
  };
  const posts = (data?.posts ?? []).filter((post) => inMonth(post.target_date));
  // the ones that can still go out: already published ones stay ticked and locked
  const unpublished = posts.filter((post) => !post.published_at).map((post) => post.id);
  const allChosen = unpublished.length > 0 && unpublished.every((id) => chosen.has(id));

  const monthKey =
    month === undefined ? undefined : `${Math.floor(month / 12)}-${String((month % 12) + 1).padStart(2, "0")}`;
  const monthName = month === undefined ? "" : t(`zil_brand.board.month_${month % 12}`);
  const clients = data?.clients ?? [];
  const toldAt = monthKey ? data?.told[monthKey] : undefined;
  // there is a calendar to tell them of: something of it is shared, or is about to be
  const canNotify = !!monthKey && clients.length > 0 && (chosen.size > 0 || unpublished.length < posts.length);
  const notify = canNotify && (notifyChoice ?? !toldAt);

  const close = () => {
    setChosen(new Set());
    setNotifyChoice(null);
    onClose();
  };

  const toggle = (id: string) =>
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const publish = async () => {
    setPublishing(true);
    try {
      const result = await zilBrandService.publishPosts(
        workspaceSlug,
        projectId,
        [...chosen],
        notify ? monthKey : undefined
      );
      const notified = result.notified > 0 ? t("zil_brand.notify_done") : undefined;
      setToast(
        chosen.size > 0
          ? { type: "success", title: t("zil_brand.publish_done", { count: result.published }), message: notified }
          : {
              type: "success",
              title: notified ?? t(result.unchanged ? "zil_brand.notify_unchanged" : "zil_brand.notify_nobody"),
            }
      );
      onPublished?.(result.posts);
      await mutate();
      close();
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.portal_error") });
    } finally {
      setPublishing(false);
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent size="md">
        <div className="flex flex-col gap-4 py-5">
          <div className="flex items-center justify-between px-5">
            <h4 className="text-18 font-medium text-primary">
              {t("zil_brand.publish_title")}
              {month !== undefined && ` · ${monthName} ${Math.floor(month / 12)}`}
            </h4>
            <button type="button" onClick={close} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>
          <p className="px-5 text-13 text-secondary">
            {t("zil_brand.publish_description")}
            {!monthKey && ` ${t("zil_brand.publish_no_mail")}`}
          </p>
          <div className="flex max-h-[50vh] w-full flex-col gap-1 overflow-y-auto px-5">
            {isLoading ? (
              <Loader className="space-y-2">
                <Loader.Item height="40px" />
                <Loader.Item height="40px" />
              </Loader>
            ) : posts.length === 0 ? (
              <p className="py-6 text-center text-13 text-secondary">{t("zil_brand.publish_empty")}</p>
            ) : (
              <>
                {unpublished.length > 1 && (
                  <label
                    htmlFor="publish-all"
                    className="flex w-full cursor-pointer items-center gap-3 border-b border-subtle px-3 pt-1 pb-2 text-13 text-secondary"
                  >
                    <Checkbox
                      id="publish-all"
                      checked={allChosen}
                      indeterminate={chosen.size > 0 && !allChosen}
                      onCheckedChange={() => setChosen(allChosen ? new Set() : new Set(unpublished))}
                    />
                    {t("issue.select.select_all")}
                  </label>
                )}
                {posts.map((post) => {
                  const published = !!post.published_at;
                  return (
                    <label
                      key={post.id}
                      htmlFor={`publish-${post.id}`}
                      className="flex w-full cursor-pointer items-center gap-3 rounded-sm px-3 py-2 text-13 text-secondary hover:bg-surface-2 has-[:disabled]:cursor-default has-[:disabled]:opacity-60"
                    >
                      <Checkbox
                        id={`publish-${post.id}`}
                        checked={published || chosen.has(post.id)}
                        disabled={published}
                        onCheckedChange={() => toggle(post.id)}
                      />
                      <span
                        className="size-2 flex-shrink-0 rounded-full"
                        style={{ backgroundColor: post.state_color ?? undefined }}
                      />
                      <span className="min-w-0 flex-1 truncate text-primary">{post.name}</span>
                      {!post.has_media && !published && (
                        <span className="flex flex-shrink-0 items-center gap-1 text-11 text-warning-primary">
                          <TriangleAlert className="size-3" aria-hidden="true" />
                          {t("zil_brand.publish_no_media")}
                        </span>
                      )}
                      {!post.has_copy && !published && (
                        <span className="flex flex-shrink-0 items-center gap-1 text-11 text-warning-primary">
                          <TriangleAlert className="size-3" aria-hidden="true" />
                          {t("zil_brand.publish_no_copy")}
                        </span>
                      )}
                      <span className="flex-shrink-0 text-11 text-tertiary tabular-nums">
                        {published
                          ? t("zil_brand.publish_published_on", { date: renderFormattedDate(post.published_at) ?? "" })
                          : [post.target_date ? renderFormattedDate(post.target_date) : null, post.target_time]
                              .filter(Boolean)
                              .join(" · ")}
                      </span>
                    </label>
                  );
                })}
              </>
            )}
          </div>
          {monthKey && !isLoading && posts.length > 0 && (
            <label
              htmlFor="publish-notify"
              className="flex cursor-pointer items-start gap-3 border-t border-subtle px-8 pt-4 text-13 text-secondary has-[:disabled]:cursor-default"
            >
              <Checkbox
                id="publish-notify"
                checked={notify}
                disabled={!canNotify}
                onCheckedChange={() => setNotifyChoice(!notify)}
              />
              <span className="min-w-0 flex-1">
                <span className="block text-primary">{t("zil_brand.notify_label")}</span>
                <span className="block break-words">
                  {clients.length === 0
                    ? t("zil_brand.notify_no_clients")
                    : toldAt
                      ? t("zil_brand.notify_again", { date: renderFormattedDate(toldAt) ?? "" })
                      : t("zil_brand.notify_first", { month: monthName.toLowerCase() })}
                </span>
                {clients.length > 0 && (
                  <span className="block text-11 break-words text-tertiary">{clients.join(", ")}</span>
                )}
              </span>
            </label>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-subtle px-5 pt-4">
            <span className="text-11 text-tertiary">
              {t("zil_brand.publish_terms", { rounds: changeRounds, days: changeDays })}
            </span>
            <div className="flex gap-2">
              <Button stretch="auto" variant="secondary" size="sm" onClick={close} label={t("cancel")} />
              <Button
                stretch="auto"
                variant="primary"
                size="sm"
                onClick={() => void publish()}
                disabled={(chosen.size === 0 && !notify) || publishing}
                label={
                  chosen.size === 0 && notify
                    ? t("zil_brand.notify_submit")
                    : t("zil_brand.publish_submit", { count: chosen.size })
                }
              />
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
