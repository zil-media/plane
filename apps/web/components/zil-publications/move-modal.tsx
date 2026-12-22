/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications, useZilItemsRefresh } from "@/hooks/use-zil-publications";
import type { TZilMoveResult, TZilSheet } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { errorCode, isLive, problemText, whyText } from "./helpers";
import { PostLine } from "./schedule-modal";

const zilPublicationsService = new ZilPublicationsService();

type Props = { workspaceSlug: string; projectId: string; posts: TZilSheet[]; onClose: () => void };

/** Several posts the same number of days, each at its hour; the scheduled ones move in Metricool too. */
export function MoveModal({ workspaceSlug, projectId, posts, onClose }: Props) {
  const { t } = useTranslation();
  const refreshItems = useZilItemsRefresh(workspaceSlug, projectId);
  const [chosen, setChosen] = useState<string[]>([]);
  const [days, setDays] = useState("7");
  const [moving, setMoving] = useState(false);
  // the ones that stayed where they were, and why
  const [stayed, setStayed] = useState<Record<string, TZilMoveResult>>({});
  const movable = posts.filter((post) => post.issue.date && post.state !== "published");
  const amount = Number(days);
  // the client says yes to the day too
  const approved = movable.filter(
    (post) => chosen.includes(post.issue.id) && ["approved", "outside"].includes(post.approval.status)
  ).length;
  const inMetricool = movable.filter((post) => chosen.includes(post.issue.id) && isLive(post)).length;

  const move = async () => {
    setMoving(true);
    try {
      const results = await zilPublicationsService.move(workspaceSlug, projectId, chosen, amount);
      const failed = Object.fromEntries(Object.entries(results).filter(([, result]) => result.error));
      refreshItems();
      await refreshZilPublications(projectId);
      setStayed(failed);
      setChosen(Object.keys(failed));
      if (Object.keys(failed).length === 0) {
        setToast({
          type: "success",
          title: t(inMetricool > 0 ? "zil_brand.publish.changing" : "zil_brand.publish.moved"),
        });
        onClose();
      }
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      setMoving(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="lg">
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-4 p-5 pb-4">
            <h3 className="text-16 font-medium text-primary">{t("zil_brand.publish.move")}</h3>
            <button type="button" onClick={onClose} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 pb-5">
            <label className="flex flex-col gap-1">
              <span className="text-13 text-tertiary">{t("zil_brand.publish.move_days")}</span>
              <div className="w-40">
                <InputGroup size="md">
                  <Input size="md" type="number" value={days} onChange={(event) => setDays(event.target.value)} />
                </InputGroup>
              </div>
            </label>
            {movable.length === 0 ? (
              <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">
                {t("zil_brand.board.no_posts")}
              </p>
            ) : (
              <ul className="rounded-md border border-subtle">
                {movable.map((post) => {
                  const { error, problems } = stayed[post.issue.id] ?? {};
                  return (
                    <PostLine
                      key={post.issue.id}
                      post={{ ...post, problems: [] }}
                      before={
                        <Checkbox
                          aria-label={post.issue.name}
                          checked={chosen.includes(post.issue.id)}
                          onCheckedChange={(on) =>
                            setChosen((now) =>
                              on ? [...now, post.issue.id] : now.filter((id) => id !== post.issue.id)
                            )
                          }
                        />
                      }
                    >
                      {error && (
                        <span className="max-w-60 text-12 text-danger-primary">
                          {problems?.length ? problems.map((row) => problemText(t, row)).join(" ") : whyText(t, error)}
                        </span>
                      )}
                    </PostLine>
                  );
                })}
              </ul>
            )}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-subtle p-4">
            <span className="mr-auto text-12 text-tertiary">
              {[
                approved > 0 && t("zil_brand.publish.move_approved", { count: approved }),
                inMetricool > 0 && t("zil_brand.publish.move_there", { count: inMetricool }),
              ]
                .filter(Boolean)
                .join(" ")}
            </span>
            <Button variant="secondary" size="lg" stretch="auto" label={t("cancel")} onClick={onClose} />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              disabled={
                moving || chosen.length === 0 || !Number.isInteger(amount) || amount === 0 || Math.abs(amount) > 366
              }
              label={t("zil_brand.publish.move_count", { count: chosen.length })}
              onClick={() => void move()}
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
