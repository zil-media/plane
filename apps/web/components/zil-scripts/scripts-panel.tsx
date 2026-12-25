/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  FileUp,
  History,
  MessageSquare,
  Pencil,
  Plus,
  Send,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import { orderBy } from "lodash-es";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { cn } from "@plane/utils";
// hooks
import { useAppRouter } from "@/hooks/use-app-router";
import { useUser } from "@/hooks/store/user";
import { useZilProjectPortal } from "@/hooks/use-zil-brands";
// services
import { ZilScriptsService } from "@/services/zil-scripts.service";
import type {
  TZilScript,
  TZilScriptBatch,
  TZilScriptComment,
  TZilScriptReviewStatus,
} from "@/services/zil-scripts.service";
// local imports
import { readImportDraft } from "./import-draft";
import { ZilImportScriptsModal } from "./import-modal";
import { ZilNewBatchModal } from "./new-batch-modal";
import { ZilRenameBatchModal } from "./rename-batch-modal";
import { commentsOf, missingOf, onlyComments, openClientComments, openMarks, textKey } from "./script-document";
import { ZilScriptEditor } from "./script-editor";
import type { TCommentChange, TCommentDraft, TPlace } from "./script-editor";
import { ZilScriptHistory } from "./script-history";

const service = new ZilScriptsService();

const MONTHS = [
  "Enero",
  "Febrero",
  "Marzo",
  "Abril",
  "Mayo",
  "Junio",
  "Julio",
  "Agosto",
  "Septiembre",
  "Octubre",
  "Noviembre",
  "Diciembre",
];

/** The name a new tab suggests: the month after the last tab's (if it names one), else next month. */
function nextMonthTitle(last: string | undefined) {
  const named = MONTHS.findIndex((month) => (last ?? "").toLowerCase().includes(month.toLowerCase()));
  const from = named >= 0 ? named : new Date().getMonth();
  return MONTHS[(from + 1) % 12];
}

const STATUS_TONE: Record<TZilScriptReviewStatus, string> = {
  draft: "text-tertiary",
  review: "bg-accent-subtle text-accent-primary",
  approved: "bg-success-subtle text-success-primary",
  changes: "bg-warning-subtle text-warning-primary",
  discarded: "bg-layer-3 text-secondary",
};

/** `before`: the script as it was when this unsaved stretch started. */
type TDraft = { batchId: string; script: TZilScript; before: TZilScript };
/** How a save ended: kept, given up for another person's text, or not kept (try again or change something). */
type TSaveResult = "saved" | "replaced" | "failed" | "refused";
type TSaveState = "saved" | "saving" | "failed";

const RETRY_AFTER = 5000;
/** While the agent reads, what it finds comes in on its own. */
const AGENT_READING = 4000;

/** Not with the client as it reads now: what the review inside the team is about. */
const isOurs = (script: TZilScript) => script.status === "draft" || script.unsent_changes;
/** Written, and nobody has it: its review can be asked for (again, once what was marked is taken care of), while
 * there is someone left to read it. */
const isAskable = (script: TZilScript) =>
  isOurs(script) &&
  script.next_reader !== null &&
  openClientComments(script).length === 0 &&
  missingOf(script).every((item) => item === "publish_date") &&
  (!script.check || (script.check.state === "returned" && openMarks(script).length === 0));

/** All the client asked for on this version is done: the bar over the sheet offers the next one. */
const isRoundDone = (script: TZilScript) =>
  script.status === "changes" &&
  script.unsent_changes &&
  openClientComments(script).length === 0 &&
  commentsOf(script).some((comment) => comment.from === "client");

/** Complete, and with what the client asked for taken care of. */
const isReady = (script: TZilScript) => missingOf(script).length === 0 && openClientComments(script).length === 0;

/**
 * Waits for typing to stop before saving (and saves right away when leaving the script). One save at a
 * time: a save can take a second or two (Claude names the script and fills its sheet), and two at once
 * could land out of order, an older text over a newer one. What was written stays here, script by script,
 * until the server has it: a failed save is tried again, nothing read back covers it, and leaving
 * "Guiones" doesn't drop it.
 */
class Autosaver {
  readonly drafts = new Map<string, TDraft>();
  /** comments being written, and notes under a comment (by comment), of each script: not sent yet */
  readonly comments = new Map<string, TCommentDraft>();
  private readonly notes = new Map<string, Map<string, string>>();
  /** what the server won't take as it is: it waits for the next change instead of trying again */
  private readonly refused = new Set<string>();
  private readonly results = new Map<string, TSaveResult>();
  private timer: number | null = null;
  private chain: Promise<void> = Promise.resolve();
  save: (draft: TDraft) => Promise<TSaveResult> = () => Promise.resolve("failed");
  onState: (state: TSaveState) => void = () => {};

  constructor() {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") void this.flush();
    });
    // the browser asks before closing on something that isn't saved yet
    window.addEventListener("beforeunload", (event) => {
      const halfWritten = [
        ...Array.from(this.comments.values(), ({ text }) => text),
        ...Array.from(this.notes.values()).flatMap((notes) => Array.from(notes.values())),
      ];
      if (this.drafts.size === 0 && !halfWritten.some((text) => text.trim())) return;
      void this.flush();
      event.preventDefault();
    });
  }

  get state(): TSaveState {
    return this.refused.size > 0 ? "failed" : this.drafts.size > 0 ? "saving" : "saved";
  }

  queue(batchId: string, script: TZilScript, before: TZilScript) {
    this.drafts.set(script.id, { batchId, script, before: this.drafts.get(script.id)?.before ?? before });
    this.refused.delete(script.id);
    this.onState("saving");
    this.later(800);
  }

  notesOf(id: string) {
    const notes = this.notes.get(id) ?? new Map<string, string>();
    this.notes.set(id, notes);
    return notes;
  }

  /** The script is no more, nor what was being said about it. */
  drop(id: string) {
    this.comments.delete(id);
    this.notes.delete(id);
    this.forget(id);
  }

  forget(id: string) {
    this.drafts.delete(id);
    this.refused.delete(id);
    this.onState(this.state);
  }

  flush(): Promise<void> {
    if (this.timer) window.clearTimeout(this.timer);
    this.timer = null;
    const run = () => this.run();
    this.chain = this.chain.then(run, run);
    return this.chain;
  }

  /** Saves now what is written of this script; whether the server kept it (another person's text may have come in). */
  async keep(id: string): Promise<boolean> {
    if (!this.drafts.has(id)) return true;
    this.results.delete(id);
    await this.flush();
    return this.results.get(id) === "saved";
  }

  private later(wait: number) {
    if (this.timer) window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => void this.flush(), wait);
  }

  private async run() {
    let failed = false;
    for (const id of Array.from(this.drafts.keys())) {
      const draft = this.drafts.get(id);
      if (!draft || this.refused.has(id)) continue;
      this.onState("saving");
      // one after another, on purpose
      // oxlint-disable-next-line no-await-in-loop
      const result = await this.save(draft);
      this.results.set(id, result);
      const changed = this.drafts.get(id) !== draft;
      if (result === "failed") failed = true;
      else if (result === "refused") {
        if (!changed) this.refused.add(id);
      } else if (result === "replaced" || !changed) this.drafts.delete(id);
      else {
        // typed while it was being saved: a stretch that starts from what was just saved
        const now = this.drafts.get(id);
        if (now) this.drafts.set(id, { ...now, before: draft.script });
      }
    }
    if (failed) this.later(RETRY_AFTER);
    this.onState(failed ? "failed" : this.state);
  }
}

/** One per brand, for as long as the page is open. */
const autosavers = new Map<string, Autosaver>();
const autosaverOf = (projectId: string) => {
  const saver = autosavers.get(projectId) ?? new Autosaver();
  autosavers.set(projectId, saver);
  return saver;
};

function useAutosave(projectId: string, save: (draft: TDraft) => Promise<TSaveResult>) {
  const [saver] = useState(() => autosaverOf(projectId));
  const [state, setState] = useState<TSaveState>(saver.state);
  useEffect(() => {
    // it stays on after leaving: what is left to save is saved with it
    saver.save = save;
  }, [saver, save]);
  useEffect(() => {
    saver.onState = setState;
    if (saver.drafts.size > 0) void saver.flush();
    return () => {
      saver.onState = () => {};
      void saver.flush();
    };
  }, [saver]);
  return { state, saver };
}

/** What a person writes of a script; the rest is worked out by the server. */
const WRITTEN = [
  "code",
  "title",
  "details",
  "publish_date",
  "objective",
  "body_html",
  "parts",
  "questions",
  "boxes",
] as const;
const written = (script: TZilScript) =>
  Object.fromEntries(WRITTEN.map((field) => [field, script[field]])) as Pick<TZilScript, (typeof WRITTEN)[number]>;

/** `mine` with its empty fields taken from `theirs` (what the server filled); typed text always wins. */
function fillEmpty(mine: TZilScript["details"], theirs: TZilScript["details"]): TZilScript["details"] {
  const out = { ...mine };
  for (const key of Object.keys(theirs) as (keyof TZilScript["details"])[]) {
    if (!out[key] && theirs[key]) out[key] = theirs[key] as never;
  }
  return out;
}

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/**
 * The "Guiones" tab of a brand: its batches on the left, the script being written in the middle,
 * and on top how many are ready, "Ver como el cliente" and "Enviar al cliente". Every script is a
 * post of the calendar; the client reviews them one at a time in the portal.
 */
export function ZilScriptsPanel({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const key = `ZIL_SCRIPTS_${projectId}`;
  // what the server sends goes in under what is being written here (see `adopt` below)
  const adoptBatch = useRef((item: TZilScriptBatch) => item);
  const { data, error, mutate } = useSWR(
    key,
    async () => {
      const answer = await service.batches(workspaceSlug, projectId);
      return { batches: answer.batches.map((item) => adoptBatch.current(item)) };
    },
    {
      refreshInterval: (now) =>
        now?.batches.some((item) => item.scripts.some((s) => s.check?.state === "agent")) ? AGENT_READING : 0,
    }
  );
  const { portal } = useZilProjectPortal(workspaceSlug, projectId);
  const reviewers = portal?.script_review;
  const agent = reviewers?.agent?.on ? reviewers.agent : null;
  const approver = reviewers?.approver;
  // the script being written lives in the URL (?script=): reloading, going back or coming from a
  // notification lands on it
  const router = useAppRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const scriptId = searchParams.get("script");
  const [batchId, setBatchId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  // an import left open by a reload or an expired session opens where it was
  const { data: user } = useUser();
  const [importing, setImporting] = useState(() => readImportDraft(user?.id, projectId).open);
  const [renaming, setRenaming] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmingSend, setConfirmingSend] = useState(false);
  const [sending, setSending] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // several scripts picked in the list, to send or delete together
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const lastPicked = useRef<string | null>(null);
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);
  const [sendIds, setSendIds] = useState<string[] | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const batches = data?.batches ?? [];
  const batch: TZilScriptBatch | undefined =
    batches.find((item) => item.scripts.some((s) => s.id === scriptId)) ??
    batches.find((item) => item.id === batchId) ??
    batches[0];
  const scripts = batch?.scripts ?? [];
  const index = Math.max(
    0,
    scripts.findIndex((item) => item.id === scriptId)
  );
  const script: TZilScript | undefined = scripts[index];
  // what "Enviar" sends: complete scripts not sent yet, and those the team fixed after the client's changes
  // complete and, where someone approves, approved
  const approves = !!approver && approver.id === user?.id;
  const isCleared = (item: TZilScript) =>
    isReady(item) && (!approver || !isOurs(item) || item.check?.state === "approved");
  const ready = scripts.filter((item) => isOurs(item) && isCleared(item));
  const askable = agent || approver ? scripts.filter(isAskable) : [];
  // the open script has its own next step in the bar over its sheet: that is the main action then
  const barLeads =
    !!script &&
    isOurs(script) &&
    ((approves && script.check?.state === "approver") ||
      (!!script.check && isAskable(script)) ||
      (isRoundDone(script) && (isCleared(script) || isAskable(script))));
  const withAgent = scripts.filter((item) => item.check?.state === "agent").length;
  const readyTotal = scripts.filter(isCleared).length;
  const picked = scripts.filter((item) => selected.has(item.id));
  const pickedReady = ready.filter((item) => selected.has(item.id));
  // a new tab starts with nothing picked
  useEffect(() => {
    setSelected(new Set());
    lastPicked.current = null;
  }, [batch?.id]);
  // Esc lets go of the picked scripts
  useEffect(() => {
    if (selected.size === 0) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelected(new Set());
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected.size]);
  const togglePicked = (id: string, range: boolean) => {
    // read before the update: the updater runs after lastPicked moves on to this one
    const from = lastPicked.current ? scripts.findIndex((item) => item.id === lastPicked.current) : -1;
    const to = scripts.findIndex((item) => item.id === id);
    setSelected((now) => {
      const next = new Set(now);
      // shift-click: everything between the last one picked and this one, like it
      if (range && from >= 0 && to >= 0) {
        const on = !now.has(id);
        for (const item of scripts.slice(Math.min(from, to), Math.max(from, to) + 1)) {
          if (on) next.add(item.id);
          else next.delete(item.id);
        }
      } else if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    lastPicked.current = id;
  };

  const setScriptId = useCallback(
    (id: string | null) => {
      router.replace(id ? `${pathname}?script=${id}` : pathname);
    },
    [router, pathname]
  );
  const patch = useCallback(
    (id: string, change: (script: TZilScript) => TZilScript) =>
      mutate(
        (now) =>
          now && {
            batches: now.batches.map((item) =>
              item.scripts.some((s) => s.id === id)
                ? { ...item, scripts: item.scripts.map((s) => (s.id === id ? change(s) : s)) }
                : item
            ),
          },
        { revalidate: false }
      ),
    [mutate]
  );
  // The text of each script as the server kept this panel's last save: read back, it is still what is open
  // here. Any other is another person's, and the document opens again with it (`opened` goes up).
  const ownSaves = useRef(new Map<string, string>());
  const takeOwnSave = useCallback((id: string) => {
    const own = ownSaves.current.get(id);
    ownSaves.current.delete(id);
    return own;
  }, []);
  const [opened, setOpened] = useState<Record<string, number>>({});
  const places = useRef(new Map<string, TPlace>());
  const takePlace = useCallback((id: string) => {
    const place = places.current.get(id);
    places.current.delete(id);
    return place;
  }, []);
  const told = useRef(new Set<string>());
  const saver = autosaverOf(projectId);
  const { state: saveState } = useAutosave(
    projectId,
    useCallback(
      async ({ batchId: home, script: next, before }: TDraft): Promise<TSaveResult> => {
        try {
          const saved = await service.updateScript(workspaceSlug, projectId, home, next, onlyComments(before, next));
          ownSaves.current.set(saved.id, textKey(saved));
          told.current.delete(saved.id);
          // what the server works out (sent or not, status, version) follows; the text stays as typed
          let moved = false;
          await patch(saved.id, (s) => {
            // its review went on while this was being written: it comes in with its comments, not without them
            moved = !!saved.check && saved.check.at !== s.check?.at;
            return {
              ...s,
              // as the server wrote it, unless more was typed meanwhile
              body_html: saver.drafts.get(saved.id)?.script === next ? saved.body_html : s.body_html,
              status: saved.status,
              version: saved.version,
              unsent_changes: saved.unsent_changes,
              open_comments: saved.open_comments,
              // an approval is of a text: writing on it can undo it
              check: moved ? s.check : saved.check,
              next_reader: saved.next_reader,
              loaded_at: saved.loaded_at,
              auto_title: saved.auto_title,
              // the "Ficha" fields Claude filled once the script was written (only the empty ones)
              details: fillEmpty(s.details, saved.details),
              objective: s.objective || saved.objective,
            };
          });
          if (moved) void mutate();
          return "saved";
        } catch (saveError) {
          const body = saveError as { code?: string; error?: string; script?: TZilScript } | undefined;
          if (body?.code === "conflict" && body.script) {
            // someone else changed it meanwhile: their text comes in, nothing is overwritten. The server
            // keeps this one in the history, and what was typed since has to get there too
            const theirs = body.script;
            let sent = next;
            for (let last = saver.drafts.get(next.id)?.script; last && last !== sent; ) {
              sent = last;
              if (onlyComments(before, last)) break;
              // oxlint-disable-next-line no-await-in-loop
              await service
                .updateScript(workspaceSlug, projectId, home, { ...last, loaded_at: next.loaded_at })
                .catch(() => undefined);
              last = saver.drafts.get(next.id)?.script;
            }
            saver.forget(theirs.id);
            await patch(theirs.id, () => theirs);
            // who only commented lost nothing: the comment goes on beside the text that came in
            if (!onlyComments(before, sent)) setToast({ type: "warning", title: t("zil_scripts.conflict") });
            return "replaced";
          }
          if (body?.error === "Script not found") {
            // a teammate deleted it
            saver.drop(next.id);
            void mutate();
            setToast({ type: "warning", title: t("zil_scripts.deleted_meanwhile") });
            return "replaced";
          }
          const why = {
            publication_scheduled: "zil_brand.publish.script_held",
            too_long: "zil_scripts.too_long",
            too_many: "zil_scripts.too_many",
          }[body?.code ?? ""];
          if (why) {
            setToast({ type: "error", title: t(why) });
            return "refused";
          }
          // once: it goes on trying, and the label says so meanwhile
          if (!told.current.has(next.id)) setToast({ type: "error", title: t("zil_scripts.save_error") });
          told.current.add(next.id);
          return "failed";
        }
      },
      [workspaceSlug, projectId, t, mutate, patch, saver]
    )
  );
  adoptBatch.current = (item) => ({
    ...item,
    scripts: item.scripts.map((theirs) => {
      const mine = saver.drafts.get(theirs.id)?.script;
      // not saved yet: it stays on screen, and its save finds out whether someone else got there first
      return mine ? { ...theirs, ...written(mine), loaded_at: mine.loaded_at } : theirs;
    }),
  });
  const setBatch = (next: TZilScriptBatch) => {
    const adopted = adoptBatch.current(next);
    return mutate(
      (now) => {
        // a save that ended while this answer was on its way is newer than what it brings
        const here = new Map(now?.batches.flatMap((item) => item.scripts).map((item) => [item.id, item]));
        const scriptsNow = adopted.scripts.map((theirs) => {
          const mine = here.get(theirs.id);
          return mine && Date.parse(mine.loaded_at) > Date.parse(theirs.loaded_at)
            ? { ...theirs, ...written(mine), loaded_at: mine.loaded_at }
            : theirs;
        });
        return (
          now && {
            batches: now.batches.map((item) => (item.id === adopted.id ? { ...adopted, scripts: scriptsNow } : item)),
          }
        );
      },
      { revalidate: false }
    );
  };
  // the comment being written on each script
  const [commentDrafts, setCommentDrafts] = useState<Record<string, TCommentDraft | null>>(() =>
    Object.fromEntries(saver.comments)
  );

  // the comments go on their own, one change after another: each answer brings them all
  const commentChain = useRef<Promise<unknown>>(Promise.resolve());
  const commentTurns = useRef<Record<string, number>>({});
  const changeComments = (
    { id }: TZilScript,
    change: TCommentChange,
    now?: (comments: TZilScriptComment[]) => TZilScriptComment[]
  ): Promise<boolean> => {
    if (!batch) return Promise.resolve(false);
    const show = (next: (comments: TZilScriptComment[]) => TZilScriptComment[]) =>
      patch(id, (item) => ({ ...item, comments: next(commentsOf(item)) }));
    const turn = (commentTurns.current[id] ?? 0) + 1;
    commentTurns.current[id] = turn;
    if (now) void show(now);
    const run = async () => {
      try {
        const { comments } =
          "add" in change
            ? await service.addComment(workspaceSlug, projectId, batch.id, id, change.add)
            : await service.settleComment(workspaceSlug, projectId, batch.id, id, change.settle, change.to);
        // one made meanwhile is already on screen: its own answer brings it too
        if (commentTurns.current[id] === turn) await show(() => comments);
        return true;
      } catch (commentError) {
        const long = (commentError as { code?: string } | undefined)?.code === "comment_too_long";
        setToast({
          type: "error",
          title: t(long ? "zil_scripts.comments.too_long" : "zil_scripts.comments.save_error"),
        });
        // back to what the server has
        void mutate();
        return false;
      }
    };
    const result = commentChain.current.then(run);
    commentChain.current = result;
    return result;
  };

  const goTo = (at: number) => {
    void saver.flush();
    const next = scripts[Math.min(Math.max(at, 0), scripts.length - 1)];
    if (next) setScriptId(next.id);
    scroller.current?.scrollTo({ top: 0 });
  };
  // ⌘ / Ctrl + Enter: the next script
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        goTo(index + 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // a slow save must not turn repeat clicks into repeat scripts
  const [adding, setAdding] = useState(false);
  const addScript = async () => {
    if (!batch || adding) return;
    setAdding(true);
    let added: TZilScript;
    try {
      added = await service.addScript(workspaceSlug, projectId, batch.id);
    } catch {
      setToast({ type: "error", title: t("zil_scripts.add_error") });
      return;
    } finally {
      setAdding(false);
    }
    await mutate(
      (now) =>
        now && {
          batches: now.batches.map((item) =>
            item.id === batch.id ? { ...item, scripts: [...item.scripts, added] } : item
          ),
        },
      { revalidate: false }
    );
    setScriptId(added.id);
  };
  const [asking, setAsking] = useState(false);
  const askReview = async (ids: string[], straight = false) => {
    if (!batch) return;
    setAsking(true);
    try {
      await saver.flush();
      await setBatch(await service.askReview(workspaceSlug, projectId, batch.id, ids, straight));
    } catch {
      setToast({ type: "error", title: t("zil_scripts.check.ask_error") });
    } finally {
      setAsking(false);
    }
  };
  const answerReview = async (answered: TZilScript, answer: "approved" | "returned") => {
    if (!batch) return;
    // what they were writing beside it is why it goes back: it goes with it
    const writing = saver.comments.get(answered.id);
    if (answer === "returned" && writing?.text.trim()) {
      if (!(await changeComments(answered, { add: writing }))) return;
      saver.comments.delete(answered.id);
      setCommentDrafts((now) => ({ ...now, [answered.id]: null }));
    }
    try {
      await saver.flush();
      await setBatch(await service.answerReview(workspaceSlug, projectId, batch.id, answered, answer));
    } catch (answerError) {
      const code = (answerError as { code?: string } | undefined)?.code;
      setToast({
        type: "error",
        title: t(
          code === "say_why"
            ? "zil_scripts.check.say_why"
            : code === "conflict"
              ? "zil_scripts.check.changed"
              : "zil_scripts.check.answer_error"
        ),
      });
      void mutate();
    }
  };
  const [shooting, setShooting] = useState(false);
  // "Armar tanda": the approved scripts' posts become the pieces of the batch's tanda
  const buildShoot = async () => {
    if (!batch) return;
    setShooting(true);
    try {
      await saver.flush();
      const next = await service.shootBatch(workspaceSlug, projectId, batch.id);
      await setBatch(next);
      setToast({ type: "success", title: t("zil_scripts.shoot_built", { count: next.shoot?.pieces ?? 0 }) });
    } catch {
      setToast({ type: "error", title: t("zil_scripts.shoot_error") });
    } finally {
      setShooting(false);
    }
  };
  const removeScript = async () => {
    if (!batch || !script) return;
    setDeleting(true);
    try {
      await saver.flush();
      await service.deleteScript(workspaceSlug, projectId, batch.id, script.id);
      saver.drop(script.id);
      const rest = scripts.filter((item) => item.id !== script.id);
      await mutate(
        (now) =>
          now && {
            batches: now.batches.map((item) => (item.id === batch.id ? { ...item, scripts: rest } : item)),
          },
        { revalidate: false }
      );
      // the one that took its place (or the one before, at the end)
      setBatchId(batch.id);
      setScriptId(rest[Math.min(index, rest.length - 1)]?.id ?? null);
      setSelected((now) => new Set(Array.from(now).filter((id) => id !== script.id)));
      setConfirmingDelete(false);
      setToast({ type: "success", title: t("zil_scripts.deleted") });
    } catch (deleteError) {
      const held = (deleteError as { code?: string } | undefined)?.code === "publication_scheduled";
      setConfirmingDelete(false);
      setToast({ type: "error", title: t(held ? "zil_brand.publish.script_held" : "zil_scripts.delete_error") });
    } finally {
      setDeleting(false);
    }
  };
  // deletes the picked scripts: those the client already saw stay, and the toast says so
  const removePicked = async () => {
    if (!batch) return;
    setDeleting(true);
    await saver.flush();
    // those the client already saw are refused and stay
    const results = await Promise.allSettled(
      picked.map((item) => service.deleteScript(workspaceSlug, projectId, batch.id, item.id))
    );
    const gone = picked.filter((_, at) => results[at].status === "fulfilled").map((item) => item.id);
    gone.forEach((id) => saver.drop(id));
    const rest = scripts.filter((item) => !gone.includes(item.id));
    await mutate(
      (now) =>
        now && {
          batches: now.batches.map((item) => (item.id === batch.id ? { ...item, scripts: rest } : item)),
        },
      { revalidate: false }
    );
    if (script && gone.includes(script.id)) setScriptId(rest[Math.min(index, rest.length - 1)]?.id ?? null);
    setSelected(new Set(picked.filter((item) => !gone.includes(item.id)).map((item) => item.id)));
    setConfirmingBulkDelete(false);
    setDeleting(false);
    const kept = picked.length - gone.length;
    setToast(
      kept === 0
        ? { type: "success", title: t("zil_scripts.selection.deleted", { count: gone.length }) }
        : { type: "warning", title: t("zil_scripts.selection.deleted_some", { count: gone.length, kept }) }
    );
  };
  const send = async () => {
    if (!batch) return;
    setSending(true);
    try {
      await saver.flush();
      const ids = sendIds ?? ready.map((item) => item.id);
      if (ids.some((id) => saver.drafts.has(id))) {
        // the client would get the text from before
        setConfirmingSend(false);
        setToast({ type: "error", title: t("zil_scripts.save_error") });
        return;
      }
      const answer = await service.sendBatch(
        workspaceSlug,
        projectId,
        batch.id,
        scripts.filter((item) => ids.includes(item.id))
      );
      await setBatch(answer);
      setConfirmingSend(false);
      setSendIds(null);
      setSelected(new Set());
      // why each of those that stayed did
      const stayed = (["changed", "to_fix", "missing", "already", "unapproved"] as const)
        .filter((reason) => (answer[reason] ?? 0) > 0)
        .map((reason) => t(`zil_scripts.stayed.${reason}`, { count: answer[reason] }));
      setToast(
        stayed.length > 0
          ? {
              type: "warning",
              title: t("zil_scripts.sent_count", { count: answer.sent ?? 0 }),
              message: stayed.join(" "),
            }
          : { type: "success", title: t("zil_scripts.sent") }
      );
    } catch (sendError) {
      const code = (sendError as { code?: string } | undefined)?.code;
      setConfirmingSend(false);
      setSendIds(null);
      setToast({
        type: "error",
        title: t(
          code === "portal_off"
            ? "zil_scripts.portal_off"
            : code === "comments_open"
              ? "zil_scripts.comments.come_first"
              : "zil_scripts.load_error"
        ),
      });
      // they asked for changes after this panel loaded: bring them in
      if (code === "comments_open") void mutate();
    } finally {
      setSending(false);
    }
  };

  // the portal answers "not found" while it is off, so there is nothing to preview until it is on
  const previewUrl = useMemo(() => {
    if (!portal?.enabled || !portal.url || !batch) return null;
    const url = new URL(portal.url);
    url.searchParams.set("scripts", batch.id);
    return url.toString();
  }, [portal?.enabled, portal?.url, batch]);

  const newBatch = (
    <ZilNewBatchModal
      suggestedTitle={nextMonthTitle(batches[0]?.title)}
      isOpen={creating}
      onClose={() => setCreating(false)}
      onCreate={async (input) => {
        const created = await service.createBatch(workspaceSlug, projectId, input);
        await mutate((now) => ({ batches: [created, ...(now?.batches ?? [])] }), { revalidate: false });
        setBatchId(created.id);
        setScriptId(created.scripts[0]?.id ?? null);
      }}
    />
  );
  const importModal = (
    <ZilImportScriptsModal
      workspaceSlug={workspaceSlug}
      projectId={projectId}
      userId={user?.id}
      suggestedTitle={nextMonthTitle(batches[0]?.title)}
      isOpen={importing}
      onClose={() => setImporting(false)}
      onCreate={(input) => service.createBatch(workspaceSlug, projectId, input)}
      onCreated={async (created) => {
        await mutate(
          (now) => ({ batches: [created, ...(now?.batches ?? []).filter((item) => item.id !== created.id)] }),
          { revalidate: false }
        );
        setBatchId(created.id);
        setScriptId(created.scripts[0]?.id ?? null);
        // a save that seemed to fail had got in: they land on that tab, not on a second one
        if (created.already_saved) setToast({ type: "info", title: t("zil_scripts.import.already_saved") });
      }}
    />
  );

  // a refresh that fails (it runs each time the tab gets the focus) keeps what's on screen
  if (error && !data) return <p className="p-6 text-13 text-tertiary">{t("zil_scripts.load_error")}</p>;
  if (!data)
    return (
      <Loader className="space-y-3 p-6">
        <Loader.Item height="40px" />
        <Loader.Item height="200px" />
      </Loader>
    );

  if (!batch)
    return (
      <div className="grid h-full place-items-center p-6">
        <div className="flex max-w-md flex-col items-center gap-3 text-center">
          <FileText className="size-8 text-tertiary" aria-hidden="true" />
          <h2 className="text-18 font-medium text-primary">{t("zil_scripts.empty_title")}</h2>
          <p className="text-13 text-secondary">{t("zil_scripts.empty_text")}</p>
          <div className="flex flex-wrap justify-center gap-2">
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              icon={<Plus className="size-3.5" />}
              label={t("zil_scripts.new_batch")}
              onClick={() => setCreating(true)}
            />
            <Button
              variant="secondary"
              size="lg"
              stretch="auto"
              icon={<FileUp className="size-3.5" />}
              label={t("zil_scripts.import.open")}
              onClick={() => setImporting(true)}
            />
          </div>
        </div>
        {newBatch}
        {importModal}
      </div>
    );

  const pick = (id: string) => {
    void saver.flush();
    const next = batches.find((item) => item.id === id);
    setBatchId(id);
    setScriptId(next?.scripts[0]?.id ?? null);
  };
  return (
    <div className="flex h-full w-full flex-col overflow-hidden">
      {/* one tab per batch, oldest first, like the months of a doc's tabs */}
      <nav className="flex flex-shrink-0 items-end gap-1 overflow-x-auto border-b border-subtle px-4 pt-2">
        {orderBy(batches, (item) => item.created_at).map((item) => {
          const done = item.scripts.filter(isCleared).length;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => pick(item.id)}
              className={cn(
                "-mb-px flex items-center gap-2 border-b-2 px-3 py-2 text-14 whitespace-nowrap",
                item.id === batch.id
                  ? "border-accent-strong font-medium text-primary"
                  : "border-transparent text-secondary hover:text-primary"
              )}
            >
              {item.title}
              <span className="font-normal text-11 text-tertiary">
                {done}/{item.scripts.length}
              </span>
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setCreating(true)}
          aria-label={t("zil_scripts.new_batch")}
          className="mb-1 flex items-center gap-1 rounded-sm px-2 py-1 text-13 whitespace-nowrap text-secondary hover:bg-layer-1"
        >
          <Plus className="size-3.5" />
          {t("zil_scripts.new_batch")}
        </button>
        <button
          type="button"
          onClick={() => setImporting(true)}
          className="mb-1 flex items-center gap-1 rounded-sm px-2 py-1 text-13 whitespace-nowrap text-secondary hover:bg-layer-1"
        >
          <FileUp className="size-3.5" />
          {t("zil_scripts.import.open")}
        </button>
      </nav>
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* the tab's scripts */}
        <aside className="flex w-56 flex-shrink-0 flex-col border-r border-subtle xl:w-72">
          <div className="flex-1 overflow-y-auto py-2">
            {scripts.map((item, at) => {
              const isPicked = selected.has(item.id);
              const toFix = openClientComments(item).length;
              const check = isOurs(item) ? item.check : null;
              const returned = check?.state === "returned" ? openMarks(item).length : 0;
              return (
                <div
                  key={item.id}
                  className={cn(
                    "group/row flex w-full items-center",
                    item.id === script?.id ? "bg-layer-1" : isPicked ? "bg-accent-subtle" : "hover:bg-layer-1"
                  )}
                >
                  {/* the number; on hover, or while picking, the box to pick it */}
                  <label className="flex w-12 flex-shrink-0 cursor-pointer items-center self-stretch pl-4">
                    <input
                      type="checkbox"
                      checked={isPicked}
                      onChange={() => {}}
                      onClick={(event) => togglePicked(item.id, event.shiftKey)}
                      aria-label={t("zil_scripts.selection.pick", { code: item.code })}
                      className={cn(
                        "accent-(--color-accent-primary)",
                        selected.size > 0 ? "block" : "hidden group-hover/row:block"
                      )}
                    />
                    <span
                      className={cn("text-11 text-tertiary", selected.size > 0 ? "hidden" : "group-hover/row:hidden")}
                    >
                      {item.code}
                    </span>
                  </label>
                  <button
                    type="button"
                    onClick={() => goTo(at)}
                    className="flex min-w-0 flex-1 items-center gap-2 py-1.5 pr-4 text-left"
                  >
                    {item.version > 1 && (
                      <span className="flex-shrink-0 rounded-sm border border-subtle px-1 text-10 text-tertiary">
                        {t("zil_scripts.version_short", { version: item.version })}
                      </span>
                    )}
                    <span
                      className={cn(
                        "min-w-0 flex-1 truncate text-13",
                        item.title ? "text-primary" : "text-placeholder"
                      )}
                    >
                      {item.title || item.auto_title || t("zil_scripts.untitled")}
                    </span>
                    {toFix > 0 ? (
                      <span
                        title={t("zil_scripts.comments.to_fix", { count: toFix })}
                        className="flex items-center gap-1 rounded-sm bg-warning-subtle px-1.5 py-0.5 text-11 font-medium text-warning-primary"
                      >
                        <MessageSquare className="size-3" aria-hidden="true" />
                        {toFix}
                      </span>
                    ) : returned > 0 ? (
                      <span
                        title={t("zil_scripts.check.returned", { name: item.check?.by ?? "", count: returned })}
                        className="flex items-center gap-1 rounded-sm bg-warning-subtle px-1.5 py-0.5 text-11 font-medium whitespace-nowrap text-warning-primary"
                      >
                        {t("zil_scripts.check.state.returned")}
                        <span className="font-normal">{returned}</span>
                      </span>
                    ) : check?.state === "agent" || check?.state === "approver" ? (
                      <span
                        className={cn(
                          "rounded-sm px-1 py-0.5 text-10 font-medium whitespace-nowrap",
                          check.state === "approver"
                            ? "bg-accent-subtle text-accent-primary"
                            : "animate-pulse bg-layer-1 text-secondary"
                        )}
                      >
                        {t(`zil_scripts.check.state.${check.state === "approver" ? "approver" : "agent"}`, {
                          name: check.by,
                        })}
                      </span>
                    ) : item.unsent_changes && item.status !== "draft" ? (
                      <span className="rounded-sm bg-accent-subtle px-1 py-0.5 text-10 font-medium text-accent-primary">
                        {t("zil_scripts.unsent")}
                      </span>
                    ) : item.outcome ? (
                      <span
                        className={cn(
                          "rounded-sm px-1 py-0.5 text-10 font-medium",
                          STATUS_TONE[item.outcome === "published" ? "approved" : "discarded"]
                        )}
                      >
                        {t(`zil_scripts.status.${item.outcome}`)}
                      </span>
                    ) : item.status !== "draft" ? (
                      <span className={cn("rounded-sm px-1 py-0.5 text-10 font-medium", STATUS_TONE[item.status])}>
                        {t(`zil_scripts.status.${item.status}`)}
                      </span>
                    ) : isReady(item) ? (
                      <Check
                        className={cn(
                          "size-3.5 flex-shrink-0",
                          isCleared(item) ? "text-success-primary" : "text-placeholder"
                        )}
                        aria-label={t(isCleared(item) ? "zil_scripts.ready" : "zil_scripts.check.not_asked")}
                      />
                    ) : (
                      <span className="size-1.5 flex-shrink-0 rounded-full bg-layer-3" aria-hidden="true" />
                    )}
                  </button>
                </div>
              );
            })}
            <button
              type="button"
              onClick={() => void addScript()}
              disabled={adding}
              className="mt-1 flex w-full items-center gap-1 px-4 py-1.5 text-13 text-secondary hover:bg-layer-1 disabled:opacity-40"
            >
              <Plus className="size-3.5" />
              {t("zil_scripts.add_script")}
            </button>
          </div>
          {/* what to do with the picked scripts, under the list so it doesn't move */}
          {selected.size > 0 && (
            <div className="flex flex-shrink-0 items-center gap-1 border-t border-subtle px-2 py-1.5">
              <button
                type="button"
                onClick={() => setSelected(new Set())}
                aria-label={t("zil_scripts.selection.clear")}
                className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary"
              >
                <X className="size-3.5" />
              </button>
              <span className="min-w-0 flex-1 truncate text-12 text-secondary">
                {t("zil_scripts.selection.count", { count: selected.size })}
              </span>
              <button
                type="button"
                onClick={() =>
                  setSelected(selected.size === scripts.length ? new Set() : new Set(scripts.map((item) => item.id)))
                }
                className="rounded-sm px-1.5 py-1 text-12 text-secondary hover:bg-layer-1"
              >
                {selected.size === scripts.length ? t("zil_scripts.selection.none") : t("zil_scripts.selection.all")}
              </button>
              <button
                type="button"
                onClick={() => {
                  setSendIds(pickedReady.map((item) => item.id));
                  setConfirmingSend(true);
                }}
                disabled={pickedReady.length === 0}
                title={pickedReady.length === 0 ? t("zil_scripts.selection.none_ready") : undefined}
                aria-label={t("zil_scripts.selection.send", { count: pickedReady.length })}
                className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
              >
                <Send className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setConfirmingBulkDelete(true)}
                aria-label={t("zil_scripts.selection.delete", { count: selected.size })}
                className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          )}
        </aside>

        {/* the batch on top, the script below */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex flex-shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-subtle px-6 py-3">
            <div className="min-w-44 flex-1">
              <div className="flex items-center gap-1">
                <p className="truncate text-14 font-medium text-primary">{batch.title}</p>
                <button
                  type="button"
                  onClick={() => setRenaming(true)}
                  aria-label={t("zil_scripts.rename_batch")}
                  title={t("zil_scripts.rename_batch")}
                  className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
                >
                  <Pencil className="size-3" />
                </button>
              </div>
              <div className="mt-1 flex items-center gap-2">
                <div className="h-1 w-40 overflow-hidden rounded-full bg-layer-3">
                  <div
                    className="h-full rounded-full bg-success-primary transition-all"
                    style={{ width: `${scripts.length ? (readyTotal / scripts.length) * 100 : 0}%` }}
                  />
                </div>
                <span className="text-12 whitespace-nowrap text-tertiary">
                  {withAgent > 0 && agent
                    ? t("zil_scripts.check.agent_progress", { name: agent.name, count: withAgent })
                    : t("zil_scripts.ready_count", { ready: readyTotal, total: scripts.length })}
                </span>
              </div>
            </div>
            <span className={cn("text-12", saveState === "failed" ? "text-danger-primary" : "text-placeholder")}>
              {t(
                saveState === "failed"
                  ? "zil_scripts.not_saved"
                  : saveState === "saving"
                    ? "zil_scripts.saving"
                    : "zil_scripts.saved"
              )}
            </span>
            {batch.shoot && (
              <Link href={batch.shoot.path} className="text-13 whitespace-nowrap text-secondary hover:text-primary">
                {t("zil_scripts.shoot_open", { count: batch.shoot.pieces })}
              </Link>
            )}
            {(batch.approved_pending ?? 0) > 0 && (
              <Button
                variant="secondary"
                size="lg"
                stretch="auto"
                label={
                  batch.shoot
                    ? t("zil_scripts.shoot_add", { count: batch.approved_pending ?? 0 })
                    : t("zil_scripts.shoot_build", { count: batch.approved_pending ?? 0 })
                }
                disabled={shooting}
                onClick={() => void buildShoot()}
              />
            )}
            {script && script.status === "draft" && (
              <button
                type="button"
                onClick={() => setConfirmingDelete(true)}
                className="flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-13 text-secondary hover:text-danger-primary"
              >
                <Trash2 className="size-3.5" />
                {t("zil_scripts.delete_script")}
              </button>
            )}
            {script && (
              <button
                type="button"
                // with the last words in it
                onClick={() => void saver.flush().then(() => setHistoryOpen((open) => !open))}
                className={cn(
                  "flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-13 hover:text-primary",
                  historyOpen ? "bg-layer-1 text-primary" : "text-secondary"
                )}
              >
                <History className="size-3.5" />
                {t("zil_scripts.history.open")}
              </button>
            )}
            {previewUrl && (
              <a
                href={previewUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 text-13 text-secondary hover:text-primary"
              >
                <ExternalLink className="size-3.5" />
                {t("zil_scripts.client_preview")}
              </a>
            )}
            <div className="ml-auto flex items-center gap-2">
              {askable.length > 0 && (
                <Button
                  // one main action at a time: what can already go to the client comes first
                  variant={barLeads || (approver && ready.length > 0) ? "secondary" : "primary"}
                  size="lg"
                  stretch="auto"
                  icon={<UserCheck className="size-3.5" />}
                  label={t("zil_scripts.check.ask", { count: askable.length })}
                  disabled={asking}
                  onClick={() => void askReview(askable.map((item) => item.id))}
                />
              )}
              {(ready.length > 0 || askable.length === 0) && (
                <Button
                  variant={barLeads || (!approver && askable.length > 0) ? "secondary" : "primary"}
                  size="lg"
                  stretch="auto"
                  icon={<Send className="size-3.5" />}
                  label={
                    ready.length > 0 ? t("zil_scripts.send_count", { count: ready.length }) : t("zil_scripts.send")
                  }
                  disabled={ready.length === 0}
                  onClick={() => {
                    setSendIds(null);
                    setConfirmingSend(true);
                  }}
                />
              )}
            </div>
          </div>

          {script && historyOpen && batch && (
            <ZilScriptHistory
              workspaceSlug={workspaceSlug}
              projectId={projectId}
              batchId={batch.id}
              script={script}
              onClose={() => setHistoryOpen(false)}
              onBeforeRestore={async () => {
                // what is on screen has to be in the history first: it is what restoring promises
                await saver.flush();
                return !saver.drafts.has(script.id);
              }}
              onRestored={(restored) => {
                saver.forget(restored.id);
                void patch(restored.id, () => restored);
              }}
            />
          )}
          {script && !historyOpen && (
            <>
              <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
                <ZilScriptEditor
                  // another person's text opens the document again with it
                  key={`${script.id}-${opened[script.id] ?? 0}`}
                  workspaceSlug={workspaceSlug}
                  projectId={projectId}
                  script={script}
                  takeOwnSave={takeOwnSave}
                  onStale={(id, place) => {
                    if (place) places.current.set(id, place);
                    setOpened((now) => ({ ...now, [id]: (now[id] ?? 0) + 1 }));
                  }}
                  takePlace={takePlace}
                  draft={commentDrafts[script.id] ?? null}
                  onDraft={(draft) => {
                    if (draft) saver.comments.set(script.id, draft);
                    else saver.comments.delete(script.id);
                    setCommentDrafts((now) => ({ ...now, [script.id]: draft }));
                  }}
                  notes={saver.notesOf(script.id)}
                  onComments={(change, now) => changeComments(script, change, now)}
                  onSend={() => {
                    setSendIds([script.id]);
                    setConfirmingSend(true);
                  }}
                  onKeep={() => saver.keep(script.id)}
                  toReview={isReady(script) && !isCleared(script)}
                  askable={(!!agent || !!approver) && isAskable(script)}
                  approves={approves}
                  approver={approver?.name}
                  onAsk={(straight) => void askReview([script.id], straight)}
                  onAnswer={(answer) => void answerReview(script, answer)}
                  onChange={(next) => {
                    void patch(next.id, (now) => ({ ...now, ...written(next) }));
                    saver.queue(batch.id, next, script);
                  }}
                />
              </div>
              <div className="flex flex-shrink-0 items-center justify-between border-t border-subtle px-6 py-2.5">
                <Button
                  variant="ghost"
                  size="lg"
                  stretch="auto"
                  icon={<ChevronLeft className="size-3.5" />}
                  label={t("zil_scripts.previous_script")}
                  disabled={index === 0}
                  onClick={() => goTo(index - 1)}
                />
                <span className="text-12 text-placeholder">{t("zil_scripts.shortcut_next")}</span>
                <Button
                  variant="secondary"
                  size="lg"
                  stretch="auto"
                  icon={<ChevronRight className="size-3.5" />}
                  iconPosition="end"
                  label={t("zil_scripts.next_script")}
                  disabled={index >= scripts.length - 1}
                  onClick={() => goTo(index + 1)}
                />
              </div>
            </>
          )}
        </div>
      </div>

      {newBatch}
      {importModal}
      <ZilRenameBatchModal
        isOpen={renaming}
        onClose={() => setRenaming(false)}
        title={batch.title}
        onRename={async (title) => {
          // what's being typed is saved first; only the name changes here (the server's copy of the
          // scripts would put back an older text on screen)
          await saver.flush();
          const renamed = await service.renameBatch(workspaceSlug, projectId, batch.id, title);
          await mutate(
            (now) =>
              now && {
                batches: now.batches.map((item) => (item.id === renamed.id ? { ...item, title: renamed.title } : item)),
              },
            { revalidate: false }
          );
          setToast({ type: "success", title: t("zil_scripts.renamed") });
        }}
      />
      <ConfirmDialog
        isOpen={confirmingDelete}
        title={t("zil_scripts.delete_script_title")}
        content={t("zil_scripts.delete_script_text")}
        primaryButtonText={{ default: t("zil_scripts.delete_script"), loading: t("deleting") }}
        secondaryButtonText={t("cancel")}
        isSubmitting={deleting}
        handleClose={() => !deleting && setConfirmingDelete(false)}
        handleSubmit={() => void removeScript()}
      />
      <ConfirmDialog
        isOpen={confirmingBulkDelete}
        title={t("zil_scripts.selection.delete_title", { count: picked.length })}
        content={t("zil_scripts.selection.delete_text")}
        primaryButtonText={{
          default: t("zil_scripts.selection.delete", { count: picked.length }),
          loading: t("deleting"),
        }}
        secondaryButtonText={t("cancel")}
        isSubmitting={deleting}
        handleClose={() => !deleting && setConfirmingBulkDelete(false)}
        handleSubmit={() => void removePicked()}
      />
      <ConfirmDialog
        isOpen={confirmingSend}
        variant="primary"
        title={t("zil_scripts.send_confirm_title")}
        content={t("zil_scripts.send_confirm_text")}
        primaryButtonText={{
          default: t("zil_scripts.send_count", { count: sendIds?.length ?? ready.length }),
          loading: t("zil_scripts.saving"),
        }}
        secondaryButtonText={t("cancel")}
        isSubmitting={sending}
        handleClose={() => {
          if (sending) return;
          setConfirmingSend(false);
          setSendIds(null);
        }}
        handleSubmit={() => void send()}
      />
    </div>
  );
}
