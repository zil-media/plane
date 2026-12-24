/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useEffectEvent, useId, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight, Ellipsis, MoveLeft } from "lucide-react";
import useSWR, { mutate as refresh } from "swr";
import { v4 as uuidv4 } from "uuid";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { SitesPortalService } from "@plane/services";
import type {
  TZilPortalScript,
  TZilPortalScriptComment,
  TZilPortalScriptDecision,
  TZilPortalScriptVerdict,
} from "@plane/types";
import { cn } from "@plane/utils";
// local imports
import { ReviewBanner } from "../changes";
import { PortalScriptSheet, readable } from "./script-sheet";

const portalService = new SitesPortalService();

export const scriptBatchKey = (projectId: string, batchId: string) => `PORTAL_SCRIPTS_${projectId}_${batchId}`;

const EMPTY: TZilPortalScriptVerdict = { decision: null, comments: [], answers: {}, reactions: {}, reason: "" };

const DECISION_TONE: Record<TZilPortalScriptDecision | "pending", string> = {
  approved: "bg-success-subtle text-success-primary",
  changes: "bg-warning-subtle text-warning-primary",
  discarded: "bg-layer-3 text-secondary",
  pending: "border border-subtle text-tertiary",
};

/** What the client had on a script (`mine`, with the comments still `open`) joined to what the server has for
 * its new version; null when the server has it all. */
function rejoin(
  before: TZilPortalScript,
  item: TZilPortalScript,
  kept: TZilPortalScriptVerdict,
  mine: TZilPortalScriptVerdict,
  open: TZilPortalScriptComment[]
): TZilPortalScriptVerdict | null {
  const was = new Map(readable(before).map((part) => [part.id, part.text]));
  const now = new Map(readable(item).map((part) => [part.id, part.text]));
  const [first] = now.keys();
  const had = new Set(kept.comments.map((comment) => comment.id));
  const late = [...mine.comments, ...open]
    .filter((comment) => first !== undefined && !had.has(comment.id))
    .map((comment) => {
      const text = now.get(comment.part_id);
      if (text !== undefined && (text === was.get(comment.part_id) || text.includes(comment.quote))) return comment;
      return { ...comment, part_id: text === undefined ? (first ?? "") : comment.part_id, quote: "", nth: 0 };
    });
  // an answer goes on only with the same question
  const asked = new Map(before.questions.map((question) => [question.id, question.text]));
  const answers = { ...kept.answers };
  for (const { id, text } of item.questions)
    if (asked.get(id) === text && mine.answers[id] !== undefined) answers[id] = mine.answers[id];
  const listed = new Set(item.sections.flatMap((section) => section.lines ?? []));
  const reactions = {
    ...kept.reactions,
    ...Object.fromEntries(Object.entries(mine.reactions).filter(([line]) => listed.has(line))),
  };
  const changed =
    item.questions.some(({ id }) => (answers[id] ?? "") !== (kept.answers[id] ?? "")) ||
    Object.entries(reactions).some(([line, reaction]) => kept.reactions[line] !== reaction);
  if (late.length === 0 && !changed) return null;
  return { ...kept, comments: [...kept.comments, ...late], answers, reactions };
}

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
  // the same, for what runs between a key and the next render
  const latest = useRef<Record<string, TZilPortalScriptVerdict>>({});
  const show = (next: Record<string, TZilPortalScriptVerdict>) => {
    latest.current = next;
    setVerdicts(next);
  };
  // the script on screen, by its id: others can come in before it, or go; scripts.length is the summary
  const [place, setPlace] = useState<{ at: number; id?: string; summary?: boolean }>({ at: 0 });
  const found = place.id ? scripts.findIndex((item) => item.id === place.id) : -1;
  const index = place.summary ? scripts.length : found >= 0 ? found : Math.min(place.at, scripts.length);
  const goTo = (at: number, list = scripts) => setPlace({ at, id: list[at]?.id, summary: at >= list.length });
  // a new version of a script came in: said on the page, a floating notice would cover the buttons on a phone
  const [notice, setNotice] = useState<string | null>(null);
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
  const newest = useRef<Record<string, () => Promise<void>>>({});
  // one save at a time per script: two at once could land out of order, an older one over the last
  const lines = useRef<Record<string, Promise<void>>>({});

  // the scripts the client touched since opening the batch: their verdict on screen is the newest
  const edited = useRef<Set<string>>(new Set());
  // each script as it was on screen: on a newer version they decide again
  const seen = useRef<Map<string, TZilPortalScript>>(new Map());
  // the script on screen (none: the summary)
  const shown = useRef<{ id?: string }>({});
  const onRenewed = useEffectEvent((renewed: TZilPortalScript[]) => {
    // nothing about to be confirmed counts for a text they haven't read
    setUndo(null);
    setConfirmingSend(false);
    if (renewed.some((item) => item.id === shown.current.id)) setDiscarding(false);
    setNotice(t("zil_portal.scripts.new_version", { title: renewed.map((item) => `«${item.title}»`).join(", ") }));
  });
  const onLoaded = useEffectEvent(goTo);
  const onRejoined = useEffectEvent((id: string, joined: TZilPortalScriptVerdict) => {
    // over the one that was waiting with the version from before
    delete waiting.current[id];
    save(id, joined, false);
  });
  // comments being written on the script on screen, not added yet
  const unadded = useRef<Map<string, Omit<TZilPortalScriptComment, "id">>>(new Map());
  const [sheet, setSheet] = useState(0);
  /** The ones on parts that aren't in the new version: there is nowhere to go on writing them. */
  const takeOrphans = (item: TZilPortalScript) => {
    const parts = new Set(readable(item).map((part) => part.id));
    const orphans = Array.from(unadded.current.values()).filter((comment) => !parts.has(comment.part_id));
    for (const { part_id } of orphans) unadded.current.delete(part_id);
    return orphans.map((comment) => ({ ...comment, id: uuidv4() }));
  };
  // what the server keeps, each time it answers (a reopened batch first shows the copy cached from
  // before, then the fresh one), and where the client left off: the first script without a decision,
  // once per batch
  useEffect(() => {
    if (!data || !batchId) return;
    const renewed = data.batch.scripts.filter((item) => {
      const before = seen.current.get(item.id);
      return before && before.version !== item.version;
    });
    const next = { ...data.verdicts };
    const unsaved: string[] = [];
    for (const item of renewed) {
      const before = seen.current.get(item.id);
      const mine = edited.current.has(item.id) ? latest.current[item.id] : undefined;
      const open = item.id === shown.current.id ? takeOrphans(item) : [];
      edited.current.delete(item.id);
      if (!before || (!mine && open.length === 0)) continue;
      const joined = rejoin(before, item, next[item.id] ?? EMPTY, mine ?? EMPTY, open);
      if (!joined) continue;
      next[item.id] = joined;
      unsaved.push(item.id);
    }
    seen.current = new Map(data.batch.scripts.map((item) => [item.id, item]));
    for (const id of edited.current) if (latest.current[id]) next[id] = latest.current[id];
    show(next);
    for (const id of unsaved) onRejoined(id, next[id]);
    if (renewed.length > 0) onRenewed(renewed);
    if (loadedFor.current === batchId) return;
    loadedFor.current = batchId;
    const first = data.batch.scripts.findIndex((script) => !data.verdicts[script.id]?.decision);
    onLoaded(first < 0 ? data.batch.scripts.length : first, data.batch.scripts);
  }, [data, batchId]);
  useEffect(() => {
    if (!batchId) {
      setNotice(null);
      loadedFor.current = null;
      seen.current = new Map();
      // what was waiting for the typing to pause goes now; what fails after closing is not sent later by
      // surprise: reopening shows what the server has
      newest.current = {};
      const pending = Object.entries(waiting.current);
      waiting.current = {};
      for (const [scriptId, send] of pending) {
        window.clearTimeout(timers.current[scriptId]);
        void send();
      }
      // the ones on their way are still the newest if they come back before they land
      edited.current = new Set(Object.keys(lines.current));
    }
  }, [batchId]);
  useEffect(() => {
    setNeedFeedback(false);
    setNoMoreChanges(false);
    scroller.current?.scrollTo({ top: 0 });
  }, [index]);

  const review = data?.batch.review ?? null;
  const script: TZilPortalScript | undefined = scripts[index];
  useEffect(() => {
    shown.current = { id: script?.id };
    // the ones of the script before went with it
    return () => {
      unadded.current.clear();
      setReason("");
    };
  }, [script?.id]);
  // each script has its own rounds and time; once they're over, it can still be approved or discarded
  const scriptReview = script?.review ?? review;
  const changesAllowed = scriptReview ? scriptReview.open : true;
  // a script the client already sent a decision on is read-only
  const editable = !preview && script?.waiting !== false;
  const verdict = (script && verdicts[script.id]) || EMPTY;
  const reviewed = scripts.filter((item) => verdicts[item.id]?.decision).length;

  // a decision is kept right away; typing (comments, answers) once it pauses
  const save = (scriptId: string, next: TZilPortalScriptVerdict, now = true) => {
    edited.current.add(scriptId);
    show({ ...latest.current, [scriptId]: next });
    if (preview || !batchId) return;
    window.clearTimeout(timers.current[scriptId]);
    const version = scripts.find((item) => item.id === scriptId)?.version;
    const send = () => {
      delete waiting.current[scriptId];
      const request: Promise<void> = (lines.current[scriptId] ?? Promise.resolve())
        .then(() => portalService.saveScriptVerdict(projectId, batchId, scriptId, next, version))
        .then(() => undefined)
        .catch(async (saveError: { status?: number; data?: { code?: string } } | undefined) => {
          // the team sent another version meanwhile: it comes in, and says so
          if (saveError?.data?.code === "new_version") {
            await mutate();
            // what they had just decided was the last one: back to it, there is something to read
            setPlace((now) => (now.summary ? { at: 0, id: scriptId } : now));
            return;
          }
          setToast({ type: "error", title: t("zil_portal.scripts.save_error") });
          const status = saveError?.status ?? 0;
          if (status >= 400 && status < 500) {
            // the server won't take it (another person already decided on it, it is gone): what it has stands
            edited.current.delete(scriptId);
            await mutate();
          } else if (newest.current[scriptId] === send) {
            // it goes again with the next one, or before sending the review
            waiting.current[scriptId] = send;
          } else if (!newest.current[scriptId]) {
            // the review was closed meanwhile: what the server has stands
            edited.current.delete(scriptId);
            await mutate();
          }
        });
      lines.current[scriptId] = request;
      inFlight.current.add(request);
      void request.finally(() => {
        inFlight.current.delete(request);
        if (lines.current[scriptId] === request) delete lines.current[scriptId];
      });
      return request;
    };
    newest.current[scriptId] = send;
    if (now) void send();
    else {
      waiting.current[scriptId] = send;
      timers.current[scriptId] = window.setTimeout(() => void send(), 600);
    }
  };
  // leaving the page doesn't wait for the typing to pause
  const onLeave = useEffectEvent(() => {
    if (document.visibilityState !== "hidden") return;
    for (const [scriptId, send] of Object.entries(waiting.current)) {
      window.clearTimeout(timers.current[scriptId]);
      void send();
    }
  });
  useEffect(() => {
    document.addEventListener("visibilitychange", onLeave);
    return () => document.removeEventListener("visibilitychange", onLeave);
  }, []);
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
    goTo(ahead >= 0 ? ahead : behind >= 0 && behind !== from ? behind : scripts.length);
  };
  /** The verdict with the comments they were still writing: deciding adds them. */
  const complete = (): TZilPortalScriptVerdict => ({
    ...verdict,
    comments: [
      ...verdict.comments,
      ...Array.from(unadded.current.values(), (comment) => ({ ...comment, id: uuidv4() })),
    ],
  });
  const decide = (decision: TZilPortalScriptDecision, extra: Partial<TZilPortalScriptVerdict> = {}) => {
    if (!script) return;
    const next = { ...complete(), ...extra, decision };
    setNotice(null);
    if (unadded.current.size > 0) {
      unadded.current.clear();
      setSheet((at) => at + 1);
    }
    save(script.id, next);
    advance(index, { ...verdicts, [script.id]: next });
    return next;
  };

  const approve = () => {
    if (!script) return;
    const at = index;
    const decided = decide("approved");
    if (!decided) return;
    // undoing brings back the comment they were writing too
    const previous = { ...decided, decision: verdict.decision };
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
    if (!hasFeedback(complete())) {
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
      // one that couldn't be saved would be left out without them knowing (the notice is already up)
      if (Object.keys(waiting.current).length > 0) {
        setConfirmingSend(false);
        return;
      }
      // a decision on a version that isn't the last any more doesn't count: they read the new one first
      const now = await mutate();
      if (
        scripts.some(
          (item) =>
            verdicts[item.id]?.decision &&
            now?.batch.scripts.some((other) => other.id === item.id && other.version !== item.version)
        )
      ) {
        setConfirmingSend(false);
        return;
      }
      await portalService.sendScriptReview(projectId, batchId);
      setConfirmingSend(false);
      setToast({ type: "success", title: t("zil_portal.scripts.sent") });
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
        type: "error",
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

  // hand-rolled like the post's view (post-detail.tsx): Escape closes it (not while a confirmation
  // is open over it), focus moves in on open and back on close
  const isOpen = !!batchId;
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const onDismiss = useEffectEvent(() => {
    if (!discarding && !confirmingSend) onClose();
  });
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      const target = event.target;
      if (target instanceof Element && target.closest('[role="menu"], [role="alertdialog"]')) return;
      onDismiss();
    };
    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panelRef.current?.focus();
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      previouslyFocused?.focus();
    };
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <>
      <div aria-hidden="true" className="fixed inset-0 z-[28] animate-fade-in bg-backdrop motion-reduce:animate-none" />
      {/* the post detail's modal size on a computer; the whole screen on a phone */}
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="fixed inset-0 z-[28] animate-fade-in bg-surface-1 transition-all duration-300 outline-none motion-reduce:animate-none md:inset-auto md:top-1/2 md:left-1/2 md:h-[80%] md:w-3/5 md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-lg"
      >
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
                <MoveLeft className="size-4" />
              </button>
              <p id={titleId} className="min-w-0 flex-1 truncate text-center text-13 text-secondary">
                {data?.batch.title}
              </p>
              {scripts.length > 0 && (
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => goTo(Math.max(0, index - 1))}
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
                    onClick={() => goTo(Math.min(scripts.length, index + 1))}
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
            {notice && (
              <p role="status" className="rounded-md bg-accent-subtle px-3 py-1.5 text-13 text-accent-primary">
                {notice}
              </p>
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
                    goTo(undo.at);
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
                      onClick={() => goTo(at)}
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
                key={`${script.id}-${sheet}`}
                script={script}
                unadded={unadded}
                verdict={verdict}
                editable={editable}
                commentable={changesAllowed}
                onChange={(next, now = false) => {
                  setNeedFeedback(false);
                  save(script.id, next, now);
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
                      size="lg"
                      stretch="auto"
                      label={t("zil_portal.scripts.review_pending")}
                      onClick={() => goTo(scripts.findIndex((item) => !verdicts[item.id]?.decision))}
                    />
                  )}
                  <Button
                    variant="primary"
                    size="lg"
                    stretch="auto"
                    label={t("zil_portal.scripts.send_review")}
                    disabled={toSend === 0}
                    onClick={() => setConfirmingSend(true)}
                  />
                </div>
              ) : (
                script && (
                  <div className="flex items-center gap-2">
                    <Menu>
                      <MenuTrigger
                        render={
                          <button
                            type="button"
                            aria-label={t("zil_portal.scripts.more")}
                            className="grid size-8 flex-shrink-0 place-items-center rounded-md border border-strong text-secondary hover:bg-layer-1"
                          >
                            <Ellipsis className="size-4" />
                          </button>
                        }
                      />
                      <MenuContent side="top" align="start" sizing="auto">
                        <MenuItem
                          label={t("zil_portal.scripts.later")}
                          onClick={() => goTo(Math.min(scripts.length, index + 1))}
                        />
                        <MenuItem
                          variant="danger"
                          label={t("zil_portal.scripts.discard")}
                          onClick={() => {
                            setReason((written) => verdict.reason || written);
                            setDiscarding(true);
                          }}
                        />
                      </MenuContent>
                    </Menu>
                    <div className="min-w-0 flex-1">
                      <Button
                        variant="secondary"
                        size="lg"
                        stretch="full"
                        label={
                          hasFeedback(verdict)
                            ? t("zil_portal.scripts.request_changes_count", {
                                count:
                                  verdict.comments.length +
                                  Object.values(verdict.answers).filter((answer) => answer.trim()).length,
                              })
                            : t("zil_portal.scripts.request_changes")
                        }
                        onClick={requestChanges}
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <Button
                        variant="primary"
                        size="lg"
                        stretch="full"
                        icon={<Check className="size-4" />}
                        label={t("zil_portal.scripts.approve")}
                        onClick={approve}
                      />
                    </div>
                  </div>
                )
              )}
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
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
      <ConfirmDialog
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
    </>
  );
}
