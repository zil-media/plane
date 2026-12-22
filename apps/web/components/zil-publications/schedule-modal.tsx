/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useEffectEvent, useState } from "react";
import { orderBy } from "lodash-es";
import { ChevronLeft, ChevronRight, CircleX } from "lucide-react";
import { useParams } from "react-router";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { CloseOutline } from "@makeplane/propel/icons";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
// hooks
import { refreshZilPublications, useZilItemsRefresh, useZilPlan } from "@/hooks/use-zil-publications";
import { useZilSheetDraft } from "@/hooks/use-zil-sheet-draft";
import type { TZilSendAnswer, TZilSheet } from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import {
  blocks,
  causeText,
  due,
  errorCode,
  isDoubtful,
  kindKey,
  networkName,
  problemText,
  sheetMoment,
  whyText,
} from "./helpers";
import { MonthSwitcher, monthParam } from "./month-switcher";
import { SheetEditor } from "./sheet-editor";
import { LookedCheck, Problems, SheetThumb, TargetIcon } from "./sheet-parts";

const zilPublicationsService = new ZilPublicationsService();

const STEPS = ["choose", "review", "confirm", "result"] as const;
type TStep = (typeof STEPS)[number];

function Steps({ step }: { step: TStep }) {
  const { t } = useTranslation();
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-12">
      {STEPS.map((key, index) => (
        <li key={key} className="flex items-center gap-2" aria-current={key === step ? "step" : undefined}>
          {index > 0 && <ChevronRight className="size-3 text-tertiary" />}
          <span className={key === step ? "font-medium text-primary" : "text-tertiary"}>
            {index + 1}. {t(`zil_brand.publish.step_${key}`)}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h4 className="text-13 font-medium text-tertiary">{title}</h4>
      <ul className="rounded-md border border-subtle">{children}</ul>
    </section>
  );
}

export function PostLine({
  post,
  before,
  children,
}: {
  post: TZilSheet;
  before?: React.ReactNode;
  children?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const { workspaceSlug, projectId } = useParams();
  const kind = post.kind && t(kindKey(post.kind));
  return (
    <li className="flex items-center gap-3 border-b border-subtle px-4 py-2.5 last:border-b-0">
      {before}
      <SheetThumb
        sheet={post}
        mediaUrl={(key) => zilPublicationsService.mediaUrl(workspaceSlug ?? "", projectId ?? "", post.issue.id, key)}
      />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate text-13 text-primary">{post.issue.name}</span>
        <span className="text-12 text-tertiary">
          {[
            sheetMoment(post.issue, post.issue.time ? "EEE d MMM, HH:mm" : "EEE d MMM"),
            kind,
            due(post).map(networkName).join(", "),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {/* "elsewhere" is the brand's: said once above the posts, not in each */}
        <Problems problems={post.problems.filter((row) => row.level !== "note" && row.code !== "elsewhere")} />
      </div>
      {children}
    </li>
  );
}

type TReviewProps = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
  position: string;
  onBack: () => void;
  onAccepted: () => void;
};

/** One post at a time: looked at, corrected if needed, and "Está bien" for exactly what is on screen. */
function ReviewStep({ workspaceSlug, projectId, issueId, position, onBack, onAccepted }: TReviewProps) {
  const { t } = useTranslation();
  const draft = useZilSheetDraft(workspaceSlug, projectId, issueId);
  const [accepting, setAccepting] = useState(false);
  const { view } = draft;
  const ready = !!view && blocks(view.problems).length === 0 && !draft.uploading && !accepting;

  const accept = async () => {
    if (!ready) return;
    setAccepting(true);
    try {
      const saved = await draft.save();
      if (blocks(saved.problems).length > 0) return;
      await zilPublicationsService.review(workspaceSlug, projectId, issueId, saved.print);
      void refreshZilPublications(projectId);
      onAccepted();
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
      await draft.reload();
    } finally {
      setAccepting(false);
    }
  };

  // wherever the focus is: after a click on "Está bien" it is no longer inside the next post
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey) || event.repeat) return;
    event.preventDefault();
    void accept();
  });
  useEffect(() => {
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 pb-5">
        {draft.failed ? (
          <p className="text-13 text-danger-primary" role="alert">
            {t("zil_brand.publications.load_error")}
          </p>
        ) : view ? (
          <>
            <h4 className="text-14 font-medium text-primary">{view.issue.name}</h4>
            <SheetEditor draft={draft} view={view} />
          </>
        ) : (
          <Loader>
            <Loader.Item height="320px" />
          </Loader>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-subtle p-4">
        <span className="mr-auto text-12 text-tertiary tabular-nums">
          {position}
          {draft.saving && ` · ${t("saving")}`}
        </span>
        <Button
          variant="secondary"
          size="lg"
          stretch="auto"
          icon={<ChevronLeft className="size-3.5" />}
          label={t("zil_brand.publish.back")}
          onClick={onBack}
        />
        <Button
          variant="primary"
          size="lg"
          stretch="auto"
          disabled={!ready}
          label={t("zil_brand.publish.accept")}
          onClick={() => void accept()}
        />
      </div>
    </div>
  );
}

type Props = {
  workspaceSlug: string;
  projectId: string;
  brandName: string;
  month: number;
  isAdmin: boolean;
  onClose: () => void;
};

/**
 * "Programar": from the month's posts to Metricool in four steps. Choose which ones, look at each,
 * confirm what goes where, and see how each one ended. What was reviewed stays reviewed, so it can be
 * closed halfway and picked up later.
 */
export function ScheduleModal({ workspaceSlug, projectId, brandName, month, isAdmin, onClose: onClosed }: Props) {
  const { t } = useTranslation();
  const refreshItems = useZilItemsRefresh(workspaceSlug, projectId);
  const onClose = () => {
    refreshItems();
    onClosed();
  };
  const [monthIndex, setMonthIndex] = useState(month);
  const [step, setStep] = useState<TStep>("choose");
  // what the person took out or put in; without a word of theirs, everything that can go is in
  const [picks, setPicks] = useState<Record<string, boolean>>({});
  const [queue, setQueue] = useState<string[]>([]);
  const [at, setAt] = useState(0);
  const [looked, setLooked] = useState<Record<string, boolean>>({});
  const [answers, setAnswers] = useState<Record<string, TZilSendAnswer>>({});
  const [sending, setSending] = useState(false);
  const [starting, setStarting] = useState(false);
  const { data, error, mutate } = useZilPlan(workspaceSlug, projectId, monthParam(monthIndex), true, step === "result");

  const posts = data?.posts ?? [];
  const of = (...groups: TZilSheet["group"][]) => posts.filter((post) => groups.includes(post.group));
  const toFix = of("fix");
  const waiting = of("client");
  const free = of("review", "ready");
  const chosen = free.filter((post) => picks[post.issue.id] ?? true);
  const unseen = chosen.filter((post) => post.group === "review");
  const going = chosen.filter((post) => post.group === "ready");
  const sends = going.reduce((sum, post) => sum + due(post).length, 0);
  const sent = posts.filter((post) => answers[post.issue.id]);
  const networks = [...new Set(going.flatMap(due))];
  const left = toFix.length + waiting.length + free.length - going.length;
  const allLooked = going.every((post) => !isDoubtful(post) || looked[post.issue.id]);

  const review = (ids: string[]) => {
    setQueue(ids);
    setAt(0);
    setStep("review");
  };
  const accepted = async () => {
    setPicks((now) => ({ ...now, [queue[at]]: true }));
    if (at < queue.length - 1) return setAt(at + 1);
    await mutate();
    // one corrected from the list goes back to it while others wait to be seen or corrected
    setStep([...toFix, ...unseen].some((post) => !queue.includes(post.issue.id)) ? "choose" : "confirm");
  };
  const schedule = async () => {
    setSending(true);
    try {
      const ids = going.map((post) => post.issue.id);
      setAnswers(
        await zilPublicationsService.schedule(
          workspaceSlug,
          projectId,
          ids,
          ids.filter((id) => looked[id])
        )
      );
      setLooked({});
      setStep("result");
      void refreshZilPublications(projectId);
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      setSending(false);
    }
  };

  // the brand goes on being scheduled in Metricool until an admin says otherwise: nothing here can go
  const elsewhere = !!data?.linked && !data.from_ops;
  const startFromOps = async () => {
    setStarting(true);
    try {
      await zilPublicationsService.saveSettings(workspaceSlug, projectId, { from_ops: true });
      await refreshZilPublications(projectId);
    } catch (failure) {
      setToast({ type: "error", title: t("toast.error"), message: whyText(t, errorCode(failure)) });
    } finally {
      setStarting(false);
    }
  };

  const fix = (post: TZilSheet) => (
    <Button
      variant="secondary"
      size="sm"
      stretch="auto"
      label={t(post.group === "client" ? "zil_brand.publish.see_it" : "zil_brand.publish.fix")}
      // the others to correct come right after, without going back to the list for each
      onClick={() => {
        const ids = toFix.map((row) => row.issue.id);
        const from = ids.indexOf(post.issue.id);
        review(step === "choose" && from >= 0 ? [...ids.slice(from), ...ids.slice(0, from)] : [post.issue.id]);
      }}
    />
  );
  const stop = !data
    ? null
    : !data.linked
      ? t("zil_brand.publications.no_account")
      : data.paused
        ? t("zil_brand.publish.problem_brand_paused")
        : !data.sending
          ? t("zil_brand.publish.why_off")
          : null;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size={step === "review" ? "xl" : "lg"}>
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-4 p-5 pb-4">
            <div className="flex flex-col gap-1">
              <h3 className="text-16 font-medium text-primary">
                {t("zil_brand.publish.schedule")} · {brandName}
              </h3>
              <Steps step={step} />
            </div>
            <button type="button" onClick={onClose} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>

          {step === "review" ? (
            <ReviewStep
              key={queue[at]}
              workspaceSlug={workspaceSlug}
              projectId={projectId}
              issueId={queue[at]}
              position={t("zil_brand.publish.position", { current: at + 1, total: queue.length })}
              onBack={() => (at === 0 ? setStep("choose") : setAt(at - 1))}
              onAccepted={() => void accepted()}
            />
          ) : (
            <>
              <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 pb-5">
                {error && !data && (
                  <p className="text-13 text-danger-primary" role="alert">
                    {t("zil_brand.publications.load_error")}
                  </p>
                )}
                {!data && !error && (
                  <Loader className="flex flex-col gap-3">
                    <Loader.Item height="56px" />
                    <Loader.Item height="56px" />
                    <Loader.Item height="56px" />
                  </Loader>
                )}
                {stop && step !== "result" && (
                  <p className="text-13 text-danger-primary" role="alert">
                    {stop}
                  </p>
                )}

                {elsewhere && step !== "result" && (
                  <div className="flex flex-col items-start gap-3 rounded-md border border-subtle p-4">
                    <div className="flex flex-col gap-1">
                      <p className="text-13 text-primary">{t("zil_brand.publish.problem_elsewhere")}</p>
                      <p className="text-13 text-tertiary">
                        {t(isAdmin ? "zil_brand.publish.from_ops_hint" : "zil_brand.publish.from_ops_ask")}
                      </p>
                    </div>
                    {isAdmin && (
                      <Button
                        variant="secondary"
                        size="md"
                        stretch="auto"
                        disabled={starting}
                        label={t("zil_brand.publish.from_ops_start")}
                        onClick={() => void startFromOps()}
                      />
                    )}
                  </div>
                )}

                {data && !elsewhere && step === "choose" && (
                  <>
                    <MonthSwitcher monthIndex={monthIndex} onChange={setMonthIndex} />
                    {toFix.length + waiting.length + free.length === 0 && (
                      <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">
                        {t("zil_brand.publish.nothing_left")}
                      </p>
                    )}
                    {toFix.length > 0 && (
                      <Group title={t("zil_brand.publish.group_fix", { count: toFix.length })}>
                        {toFix.map((post) => (
                          <PostLine key={post.issue.id} post={post}>
                            {fix(post)}
                          </PostLine>
                        ))}
                      </Group>
                    )}
                    {free.length > 0 && (
                      <Group title={t("zil_brand.publish.group_free", { count: free.length })}>
                        {free.map((post) => (
                          <PostLine
                            key={post.issue.id}
                            post={post}
                            before={
                              <Checkbox
                                aria-label={post.issue.name}
                                checked={picks[post.issue.id] ?? true}
                                onCheckedChange={(on) => setPicks((now) => ({ ...now, [post.issue.id]: on === true }))}
                              />
                            }
                          >
                            {post.group === "ready" ? (
                              <button
                                type="button"
                                className="flex-shrink-0 text-12 text-success-primary hover:underline"
                                onClick={() => review([post.issue.id])}
                              >
                                {t("zil_brand.publish.reviewed")}
                              </button>
                            ) : null}
                          </PostLine>
                        ))}
                      </Group>
                    )}
                    {waiting.length > 0 && (
                      <Group title={t("zil_brand.publish.group_client", { count: waiting.length })}>
                        {waiting.map((post) => (
                          <PostLine key={post.issue.id} post={post}>
                            {fix(post)}
                          </PostLine>
                        ))}
                      </Group>
                    )}
                  </>
                )}

                {data && !elsewhere && step === "confirm" && (
                  <>
                    <dl className="grid grid-cols-[140px_1fr] gap-y-2 rounded-md border border-subtle p-4 text-13">
                      <dt className="text-tertiary">{t("zil_brand.publish.goes_out_on")}</dt>
                      <dd className="text-primary">
                        {networks
                          .map((name) => {
                            const handle = data.handles[name];
                            const says = handle && !/^\d+$/.test(handle) && name !== "youtube";
                            return says ? `${networkName(name)} @${handle}` : networkName(name);
                          })
                          .join(" · ")}
                      </dd>
                      <dt className="text-tertiary">{t("zil_brand.publish.amount")}</dt>
                      <dd className="text-primary">
                        {t("zil_brand.publish.amount_of", { posts: going.length, sends })}
                      </dd>
                    </dl>
                    <ul className="rounded-md border border-subtle">
                      {going.map((post) => (
                        <PostLine key={post.issue.id} post={post} />
                      ))}
                    </ul>
                    {going.map((post) => (
                      <LookedCheck
                        key={post.issue.id}
                        sheet={post}
                        checked={looked[post.issue.id] ?? false}
                        onChange={(on) => setLooked((now) => ({ ...now, [post.issue.id]: on }))}
                      />
                    ))}
                    {left > 0 && (
                      <p className="text-13 text-secondary">{t("zil_brand.publish.left_out", { count: left })}</p>
                    )}
                  </>
                )}

                {step === "result" && (
                  <ul className="rounded-md border border-subtle">
                    {orderBy(
                      sent,
                      (post) =>
                        !(answers[post.issue.id].error || post.state === "failed" || post.state === "unconfirmed")
                    ).map((post) => {
                      const { error: refusal, problems } = answers[post.issue.id];
                      const wrong = refusal || post.state === "failed" || post.state === "unconfirmed";
                      return (
                        <li
                          key={post.issue.id}
                          className="flex items-center gap-3 border-b border-subtle px-4 py-2.5 last:border-b-0"
                        >
                          <div className="flex min-w-0 flex-1 flex-col gap-1">
                            <span className="truncate text-13 text-primary">
                              {post.issue.name}
                              <span className="text-tertiary"> · {sheetMoment(post.issue, "d MMM, HH:mm")}</span>
                            </span>
                            {refusal && (
                              <span className="flex items-start gap-1.5 text-12 text-danger-primary">
                                <CircleX className="size-4 flex-shrink-0" />
                                {problems?.length
                                  ? problems.map((row) => problemText(t, row)).join(" ")
                                  : whyText(t, refusal)}
                              </span>
                            )}
                            {!refusal &&
                              post.targets.map((target) => (
                                <span key={target.id} className="flex items-start gap-1.5 text-12 text-secondary">
                                  <TargetIcon state={target.state} />
                                  <span>
                                    {networkName(target.network)}: {t(`zil_brand.publish.state_${target.state}`)}
                                    {target.cause && `. ${causeText(t, target)}`}
                                  </span>
                                </span>
                              ))}
                          </div>
                          {wrong && post.state !== "unconfirmed" && fix(post)}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-subtle p-4">
                {step === "choose" && (
                  <>
                    <Button variant="secondary" size="lg" stretch="auto" label={t("cancel")} onClick={onClose} />
                    <Button
                      variant="primary"
                      size="lg"
                      stretch="auto"
                      disabled={elsewhere || chosen.length === 0}
                      label={
                        unseen.length > 0
                          ? t("zil_brand.publish.review_count", { count: unseen.length })
                          : t("zil_brand.publish.continue")
                      }
                      onClick={() =>
                        unseen.length > 0 ? review(unseen.map((post) => post.issue.id)) : setStep("confirm")
                      }
                    />
                  </>
                )}
                {step === "confirm" && (
                  <>
                    <Button
                      variant="secondary"
                      size="lg"
                      stretch="auto"
                      label={t("zil_brand.publish.back")}
                      onClick={() => setStep("choose")}
                    />
                    <Button
                      variant="primary"
                      size="lg"
                      stretch="auto"
                      disabled={sending || !!stop || elsewhere || going.length === 0 || !allLooked}
                      label={t("zil_brand.publish.schedule_count", { count: going.length })}
                      onClick={() => void schedule()}
                    />
                  </>
                )}
                {step === "result" && (
                  <>
                    <span className="mr-auto text-12 text-tertiary">
                      {sent.some((post) => post.state === "sending") && t("zil_brand.publish.can_close")}
                    </span>
                    <Button variant="primary" size="lg" stretch="auto" label={t("close")} onClick={onClose} />
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
