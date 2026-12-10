/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Fragment, useEffect, useRef, useState } from "react";
import { Dialog, Menu, Transition } from "@headlessui/react";
import { Check, ChevronLeft, ChevronRight, Ellipsis, MoveRight } from "lucide-react";
import useSWR, { mutate as refresh } from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@plane/propel/button";
import { TOAST_TYPE, setToast } from "@plane/propel/toast";
import { SitesPortalService } from "@plane/services";
import type { TZilPortalScript, TZilPortalScriptDecision, TZilPortalScriptVerdict } from "@plane/types";
import { AlertModalCore, Loader } from "@plane/ui";
import { cn } from "@plane/utils";
// local imports
import { ReviewBanner } from "../changes";
import { PortalScriptSheet } from "./script-sheet";

const portalService = new SitesPortalService();

export const scriptBatchKey = (projectId: string, batchId: string) => `PORTAL_SCRIPTS_${projectId}_${batchId}`;

const EMPTY: TZilPortalScriptVerdict = { decision: null, comments: [], answers: {}, reason: "" };

const DECISION_TONE: Record<TZilPortalScriptDecision | "pending", string> = {
  approved: "bg-success-subtle text-success-primary",
  changes: "bg-warning-subtle text-warning-primary",
  discarded: "bg-layer-3 text-secondary",
  pending: "border border-subtle text-tertiary",
};

/** The decision of a script, as a small tag. */
function DecisionTag({ decision }: { decision: TZilPortalScriptDecision | null }) {
  const { t } = useTranslation();
  const key = decision ?? "pending";
  return (
    <span className={cn("inline-flex items-center rounded-sm px-1.5 py-0.5 text-11 font-medium", DECISION_TONE[key])}>
      {t(`zil_portal.scripts.decision.${key}`)}
    </span>
  );
}

const hasFeedback = (verdict: TZilPortalScriptVerdict) =>
  verdict.comments.length > 0 || Object.values(verdict.answers).some((answer) => answer.trim());

type Props = {
  projectId: string;
  batchId: string | null;
  /** a team member previewing: reads the batch, decides nothing */
  preview: boolean;
  onClose: () => void;
};

/**
 * A batch of scripts reviewed one at a time: the script fills the screen (the post detail's modal
 * size on a computer, the whole screen on a phone), "3 de 24" and its bar on top, and the decisions
 * always at hand at the bottom. Approving moves on by itself. Nothing reaches the team until the
 * summary's "Enviar revisión".
 */
export function PortalScriptReview({ projectId, batchId, preview, onClose }: Props) {
  const { t } = useTranslation();
  const { data, error, mutate } = useSWR(batchId ? scriptBatchKey(projectId, batchId) : null, () =>
    portalService.scriptBatch(projectId, batchId as string)
  );
  const scripts = data?.batch.scripts ?? [];
  const [verdicts, setVerdicts] = useState<Record<string, TZilPortalScriptVerdict>>({});
  // the script on screen; scripts.length is the summary
  const [index, setIndex] = useState(0);
  const [needFeedback, setNeedFeedback] = useState(false);
  const [noMoreChanges, setNoMoreChanges] = useState(false);
  const [undo, setUndo] = useState<{
    code: string;
    scriptId: string;
    previous: TZilPortalScriptVerdict;
    at: number;
  } | null>(null);
  const undoTimer = useRef<number | undefined>(undefined);
  const [discarding, setDiscarding] = useState(false);
  const [reason, setReason] = useState("");
  const [needReason, setNeedReason] = useState(false);
  const [confirmingSend, setConfirmingSend] = useState(false);
  const [sending, setSending] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  // the batch the screen was set up for: a refetch (focus, after sending) never moves the client
  const loadedFor = useRef<string | null>(null);
  const timers = useRef<Record<string, number>>({});
  // saves waiting for the typing to pause, and saves on their way: all done before "Enviar revisión"
  const waiting = useRef<Record<string, () => Promise<void>>>({});
  const inFlight = useRef<Set<Promise<void>>>(new Set());

  // where the client left off: the first script without a decision, once per batch
  useEffect(() => {
    if (!data || !batchId) return;
    if (loadedFor.current === batchId) return;
    loadedFor.current = batchId;
    setVerdicts(data.verdicts);
    const first = data.batch.scripts.findIndex((script) => !data.verdicts[script.id]?.decision);
    setIndex(first < 0 ? data.batch.scripts.length : first);
  }, [data, batchId]);
  useEffect(() => {
    if (!batchId) loadedFor.current = null;
  }, [batchId]);
  useEffect(() => {
    setNeedFeedback(false);
    setNoMoreChanges(false);
    scroller.current?.scrollTo({ top: 0 });
  }, [index]);

  const review = data?.batch.review ?? null;
  const script: TZilPortalScript | undefined = scripts[index];
  // each script has its own rounds and time; once they're over, it can still be approved or discarded
  const scriptReview = script?.review ?? review;
  const changesAllowed = scriptReview ? scriptReview.open : true;
  // a script the client already sent a decision on is read-only
  const editable = !preview && script?.waiting !== false;
  const verdict = (script && verdicts[script.id]) || EMPTY;
  const reviewed = scripts.filter((item) => verdicts[item.id]?.decision).length;

  // a decision is kept right away; typing (comments, answers) once it pauses
  const save = (scriptId: string, next: TZilPortalScriptVerdict, now = true) => {
    setVerdicts((current) => ({ ...current, [scriptId]: next }));
    if (preview || !batchId) return;
    window.clearTimeout(timers.current[scriptId]);
    const send = () => {
      delete waiting.current[scriptId];
      const request: Promise<void> = portalService
        .saveScriptVerdict(projectId, batchId, scriptId, next)
        .then(() => undefined)
        .catch(() => {
          setToast({ type: TOAST_TYPE.ERROR, title: t("zil_portal.send_error") });
        });
      inFlight.current.add(request);
      void request.finally(() => inFlight.current.delete(request));
      return request;
    };
    if (now) void send();
    else {
      waiting.current[scriptId] = send;
      timers.current[scriptId] = window.setTimeout(() => void send(), 600);
    }
  };
  /** Every pending save, now (typing that hasn't paused yet included). */
  const saveAll = async () => {
    for (const [scriptId, send] of Object.entries(waiting.current)) {
      window.clearTimeout(timers.current[scriptId]);
      void send();
    }
    await Promise.all(inFlight.current);
  };
  // after a decision: the next script still to decide, or the summary
  const advance = (from: number, decided: Record<string, TZilPortalScriptVerdict>) => {
    const ahead = scripts.findIndex((item, at) => at > from && !decided[item.id]?.decision);
    const behind = scripts.findIndex((item) => !decided[item.id]?.decision);
    setIndex(ahead >= 0 ? ahead : behind >= 0 && behind !== from ? behind : scripts.length);
  };
  const decide = (decision: TZilPortalScriptDecision, extra: Partial<TZilPortalScriptVerdict> = {}) => {
    if (!script) return;
    const next = { ...verdict, ...extra, decision };
    save(script.id, next);
    advance(index, { ...verdicts, [script.id]: next });
    return next;
  };

  const approve = () => {
    if (!script) return;
    const at = index;
    const previous = verdict;
    decide("approved");
    // "Deshacer" sits in the screen, under the bar (a floating notice would cover the buttons on a phone)
    window.clearTimeout(undoTimer.current);
    setUndo({ code: script.code, scriptId: script.id, previous, at });
    undoTimer.current = window.setTimeout(() => setUndo(null), 6000);
  };
  const requestChanges = () => {
    if (!changesAllowed) {
      setNoMoreChanges(true);
      return;
    }
    if (!hasFeedback(verdict)) {
      setNeedFeedback(true);
      return;
    }
    decide("changes");
  };
  const discard = () => {
    if (!reason.trim()) {
      setNeedReason(true);
      return;
    }
    decide("discarded", { reason: reason.trim() });
    setDiscarding(false);
    setReason("");
  };
  const send = async () => {
    if (!batchId) return;
    setSending(true);
    try {
      await saveAll();
      await portalService.sendScriptReview(projectId, batchId);
      setConfirmingSend(false);
      setToast({ type: TOAST_TYPE.SUCCESS, title: t("zil_portal.scripts.sent") });
      await mutate();
      // the batch's card above the calendar shows what is left (or goes away)
      await refresh(`PORTAL_SCRIPT_BATCHES_${projectId}`);
      onClose();
    } catch (sendError) {
      // the server says which rule stopped it (changes closed, nothing said, no reason)
      const code = (sendError as { data?: { code?: string } } | undefined)?.data?.code;
      const known = ["changes_closed", "changes_empty", "reason_missing"];
      setConfirmingSend(false);
      setToast({
        type: TOAST_TYPE.ERROR,
        title: code && known.includes(code) ? t(`zil_portal.scripts.errors.${code}`) : t("zil_portal.send_error"),
      });
    } finally {
      setSending(false);
    }
  };

  const counts = { approved: 0, changes: 0, discarded: 0 };
  for (const item of scripts) {
    const decision = verdicts[item.id]?.decision;
    if (decision) counts[decision] += 1;
  }
  const pending = scripts.length - reviewed;
  // what "Enviar revisión" sends: decisions on scripts still waiting (not the ones sent before)
  const toSend = scripts.filter((item) => item.waiting !== false && verdicts[item.id]?.decision).length;
  const onSummary = scripts.length > 0 && index >= scripts.length;

  return (
    <Transition.Root appear show={!!batchId} as={Fragment}>
      <Dialog as="div" onClose={onClose}>
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-300"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-200"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <div className="fixed inset-0 z-[28] bg-backdrop transition-opacity" />
        </Transition.Child>
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-300"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-200"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <Dialog.Panel>
            {/* the post detail's modal size on a computer; the whole screen on a phone */}
            <div className="fixed inset-0 z-[28] bg-surface-1 transition-all duration-300 md:inset-auto md:top-1/2 md:left-1/2 md:h-[80%] md:w-3/5 md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-lg">
              <div className="flex size-full flex-col overflow-hidden">
                {/* header: close, batch, position and its bar */}
                <div className="w-full flex-shrink-0 space-y-3 border-b border-subtle px-5 pt-5 pb-3">
                  <div className="flex items-center justify-between gap-3">
                    <button
                      type="button"
                      onClick={onClose}
                      aria-label={t("zil_portal.close")}
                      className="text-tertiary hover:text-secondary"
                    >
                      <MoveRight className="size-4" />
                    </button>
                    <Dialog.Title as="p" className="min-w-0 flex-1 truncate text-center text-13 text-secondary">
                      {data?.batch.title}
                    </Dialog.Title>
                    {scripts.length > 0 && (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => setIndex((at) => Math.max(0, at - 1))}
                          disabled={index === 0}
                          aria-label={t("zil_portal.scripts.previous_script")}
                          className="rounded-sm p-0.5 text-tertiary hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
                        >
                          <ChevronLeft className="size-4" />
                        </button>
                        <span className="text-13 font-medium text-primary tabular-nums">
                          {onSummary
                            ? t("zil_portal.scripts.position", { current: scripts.length, total: scripts.length })
                            : t("zil_portal.scripts.position", { current: index + 1, total: scripts.length })}
                        </span>
                        <button
                          type="button"
                          onClick={() => setIndex((at) => Math.min(scripts.length, at + 1))}
                          disabled={onSummary}
                          aria-label={t("zil_portal.scripts.next_script")}
                          className="rounded-sm p-0.5 text-tertiary hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
                        >
                          <ChevronRight className="size-4" />
                        </button>
                      </div>
                    )}
                  </div>
                  {scripts.length > 0 && (
                    <div className="h-1 w-full overflow-hidden rounded-full bg-layer-3">
                      <div
                        className="h-full rounded-full bg-accent-primary transition-all duration-300"
                        style={{ width: `${(reviewed / scripts.length) * 100}%` }}
                      />
                    </div>
                  )}
                  {undo && (
                    <div className="flex items-center justify-between gap-3 rounded-md bg-success-subtle px-3 py-1.5 text-13 text-success-primary">
                      <span className="flex items-center gap-1.5">
                        <Check className="size-3.5" aria-hidden="true" />
                        {t("zil_portal.scripts.approved_toast", { code: undo.code })}
                      </span>
                      <button
                        type="button"
                        className="font-medium hover:underline"
                        onClick={() => {
                          save(undo.scriptId, undo.previous);
                          setIndex(undo.at);
                          setUndo(null);
                        }}
                      >
                        {t("zil_portal.scripts.undo")}
                      </button>
                    </div>
                  )}
                </div>

                {error ? (
                  <p className="p-6 text-13 text-tertiary">{t("zil_portal.scripts.load_error")}</p>
                ) : !data ? (
                  <Loader className="p-6">
                    <Loader.Item height="30px" />
                    <div className="mt-3 space-y-2">
                      <Loader.Item height="20px" width="70%" />
                      <Loader.Item height="20px" width="60%" />
                    </div>
                  </Loader>
                ) : onSummary ? (
                  /* the summary: what was decided, and "Enviar revisión" */
                  <div ref={scroller} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-6">
                    <div className="space-y-1">
                      <h4 className="text-20 font-medium text-primary">{t("zil_portal.scripts.summary_title")}</h4>
                      <p className="text-13 text-secondary">{t("zil_portal.scripts.summary_text")}</p>
                    </div>
                    <p className="text-14 font-medium text-primary">{t("zil_portal.scripts.summary_counts", counts)}</p>
                    {pending > 0 && (
                      <p className="rounded-md bg-layer-1 px-3 py-2 text-13 text-secondary">
                        {t("zil_portal.scripts.summary_pending", { count: pending })}
                      </p>
                    )}
                    <ul className="divide-y divide-subtle rounded-md border border-subtle">
                      {scripts.map((item, at) => (
                        <li key={item.id}>
                          <button
                            type="button"
                            onClick={() => setIndex(at)}
                            className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-layer-1"
                          >
                            <span className="w-12 flex-shrink-0 text-12 text-tertiary">{item.code}</span>
                            <span className="min-w-0 flex-1 truncate text-13 text-primary">{item.title}</span>
                            <DecisionTag decision={verdicts[item.id]?.decision ?? null} />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : script ? (
                  <div ref={scroller} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-6">
                    {scriptReview && script.waiting !== false && <ReviewBanner review={scriptReview} />}
                    {verdict.decision && (
                      <p className="flex items-center gap-2 text-13 text-secondary">
                        <DecisionTag decision={verdict.decision} />
                        {verdict.decision === "discarded" && verdict.reason && `“${verdict.reason}”`}
                      </p>
                    )}
                    <PortalScriptSheet
                      key={script.id}
                      script={script}
                      verdict={verdict}
                      editable={editable}
                      commentable={changesAllowed}
                      onChange={(next) => {
                        setNeedFeedback(false);
                        save(script.id, next, false);
                      }}
                    />
                  </div>
                ) : null}

                {/* the decisions, always at hand */}
                {data && editable && (
                  <div className="flex-shrink-0 space-y-2 border-t border-subtle px-5 py-3">
                    {noMoreChanges && (
                      <p className="text-13 text-danger-primary">{t("zil_portal.scripts.no_more_changes")}</p>
                    )}
                    {needFeedback && (
                      <p className="text-13 text-danger-primary">{t("zil_portal.scripts.changes_need_comment")}</p>
                    )}
                    {onSummary ? (
                      <div className="flex flex-wrap justify-end gap-2">
                        {pending > 0 && (
                          <Button
                            variant="secondary"
                            size="xl"
                            onClick={() => setIndex(scripts.findIndex((item) => !verdicts[item.id]?.decision))}
                          >
                            {t("zil_portal.scripts.review_pending")}
                          </Button>
                        )}
                        <Button
                          variant="primary"
                          size="xl"
                          disabled={toSend === 0}
                          onClick={() => setConfirmingSend(true)}
                        >
                          {t("zil_portal.scripts.send_review")}
                        </Button>
                      </div>
                    ) : (
                      script && (
                        <div className="flex items-center gap-2">
                          <Menu as="div" className="relative">
                            <Menu.Button
                              aria-label={t("zil_portal.scripts.more")}
                              className="grid size-8 place-items-center rounded-md border border-strong text-secondary hover:bg-layer-1"
                            >
                              <Ellipsis className="size-4" />
                            </Menu.Button>
                            <Menu.Items className="absolute bottom-10 left-0 z-30 w-44 rounded-md border border-subtle bg-surface-1 p-1 shadow-raised-200 focus:outline-none">
                              <Menu.Item>
                                {({ active }) => (
                                  <button
                                    type="button"
                                    onClick={() => setIndex((at) => Math.min(scripts.length, at + 1))}
                                    className={cn(
                                      "w-full rounded-sm px-2 py-1.5 text-left text-13 text-secondary",
                                      active && "bg-layer-1"
                                    )}
                                  >
                                    {t("zil_portal.scripts.later")}
                                  </button>
                                )}
                              </Menu.Item>
                              <Menu.Item>
                                {({ active }) => (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setReason(verdict.reason);
                                      setDiscarding(true);
                                    }}
                                    className={cn(
                                      "w-full rounded-sm px-2 py-1.5 text-left text-13 text-danger-primary",
                                      active && "bg-layer-1"
                                    )}
                                  >
                                    {t("zil_portal.scripts.discard")}
                                  </button>
                                )}
                              </Menu.Item>
                            </Menu.Items>
                          </Menu>
                          <Button variant="secondary" size="xl" className="flex-1" onClick={requestChanges}>
                            {hasFeedback(verdict)
                              ? t("zil_portal.scripts.request_changes_count", {
                                  count:
                                    verdict.comments.length +
                                    Object.values(verdict.answers).filter((answer) => answer.trim()).length,
                                })
                              : t("zil_portal.scripts.request_changes")}
                          </Button>
                          <Button
                            variant="primary"
                            size="xl"
                            className="flex-1"
                            prependIcon={<Check className="size-4" />}
                            onClick={approve}
                          >
                            {t("zil_portal.scripts.approve")}
                          </Button>
                        </div>
                      )
                    )}
                  </div>
                )}
              </div>
            </div>
          </Dialog.Panel>
        </Transition.Child>

        <AlertModalCore
          isOpen={discarding}
          variant="danger"
          title={t("zil_portal.scripts.discard_title")}
          content={
            <span className="mt-2 block space-y-2">
              <span className="block">{t("zil_portal.scripts.discard_text")}</span>
              <textarea
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value);
                  setNeedReason(false);
                }}
                placeholder={t("zil_portal.scripts.discard_placeholder")}
                rows={3}
                maxLength={2000}
                className="block w-full resize-none rounded-md border border-subtle bg-surface-1 p-3 text-13 text-primary placeholder:text-placeholder focus:border-accent-strong focus:outline-none"
              />
              {needReason && (
                <span className="block text-13 text-danger-primary">{t("zil_portal.scripts.discard_need_reason")}</span>
              )}
            </span>
          }
          primaryButtonText={{
            default: t("zil_portal.scripts.discard_confirm"),
            loading: t("zil_portal.scripts.discard_confirm"),
          }}
          secondaryButtonText={t("cancel")}
          isSubmitting={false}
          handleClose={() => {
            setDiscarding(false);
            setNeedReason(false);
          }}
          handleSubmit={discard}
        />
        <AlertModalCore
          isOpen={confirmingSend}
          variant="primary"
          title={t("zil_portal.scripts.send_confirm_title")}
          content={t("zil_portal.scripts.send_confirm_text")}
          primaryButtonText={{ default: t("zil_portal.scripts.send_review"), loading: t("zil_portal.sending") }}
          secondaryButtonText={t("cancel")}
          isSubmitting={sending}
          handleClose={() => !sending && setConfirmingSend(false)}
          handleSubmit={() => void send()}
        />
      </Dialog>
    </Transition.Root>
  );
}
