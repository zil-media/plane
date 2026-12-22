/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useEffectEvent, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Check, ChevronDown, Clapperboard, ExternalLink, ImageOff, MoveLeft } from "lucide-react";
import useSWR, { useSWRConfig } from "swr";
import { Button } from "@makeplane/propel/components/button";
// plane imports
import { ChevronLeftOutline, ChevronRightOutline, DueDateOutline, StateOutline } from "@makeplane/propel/icons";
import { LabelPropertyIcon, StateGroupIcon } from "@plane/blocks/icons";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import { SitesPortalService } from "@plane/services";
import { setToast } from "@plane/blocks/toast";
import type { TZilPortalComment, TZilPortalDraft, TZilPortalMedia, TZilPortalPostDetail } from "@plane/types";
import { cn, getFileURL } from "@plane/utils";
// local imports
import { draftsKey } from "./changes";
import { PortalComments } from "./comments";
import type { TPortalPlayback } from "./comments";
import { dateLocale, dayLabel, isVideo } from "./helpers";
import { MediaLoading } from "./media-loading";
import { PortalContent } from "./portal-content";
import { PortalScriptSheet } from "./script-review/script-sheet";
import { PortalVideoPlayer } from "./video-player";
import type { TVideoMarker } from "./video-player";
import type { TWatchedReport } from "./use-watched";

const portalService = new SitesPortalService();

/** A comment's text, plain, for its mark's hover. */
const plainText = (html: string) =>
  typeof window === "undefined"
    ? ""
    : (new DOMParser().parseFromString(html, "text/html").body.textContent ?? "").trim();

/** The marks of one video's timeline: the comments pinned to a second of it, and the client's own
 * changes not sent yet (drawn apart). */
const markersOf = (
  comments: TZilPortalComment[] | undefined,
  drafts: TZilPortalDraft[] | undefined,
  media: string,
  draftLabel: string
): TVideoMarker[] => [
  ...(comments ?? [])
    .filter((comment) => comment.moment?.media === media)
    .map((comment) => ({
      id: comment.id,
      at: comment.moment?.at ?? 0,
      author: comment.author,
      text: plainText(comment.html),
    })),
  ...(drafts ?? [])
    .filter((draft) => draft.moment?.media === media)
    .map((draft) => ({ id: draft.id, at: draft.moment?.at ?? 0, author: draftLabel, text: draft.text, draft: true })),
];

/** One image or video of the post: uploaded to Ops or a Drive file streamed by Ops, or, when Ops
 * can't play a Drive file right now, a "being processed" card (the team gets the warning in Ops). */
function PostMediaItem({
  item,
  markers,
  activeMarker,
  onPlayer,
  onTime,
  onMarker,
  onWatched,
}: {
  item: TZilPortalMedia;
  markers: TVideoMarker[];
  activeMarker: string | null;
  onPlayer: (element: HTMLVideoElement | null) => void;
  onTime: (seconds: number) => void;
  onMarker: (marker: TVideoMarker) => void;
  onWatched?: TWatchedReport;
}) {
  const { t } = useTranslation();
  if (item.kind === "unavailable")
    return (
      <div className="flex aspect-video w-full flex-col items-center justify-center gap-2 p-6 text-center">
        <Clapperboard className="size-6 text-tertiary" aria-hidden="true" />
        <p className="text-14 font-medium text-primary">{t("zil_portal.video_processing_title")}</p>
        <p className="text-13 text-tertiary">{t("zil_portal.video_processing_text")}</p>
      </div>
    );
  // uploaded to Ops or a Drive file, both come through Ops' own portal API
  const src = getFileURL(item.url);
  if (isVideo(item.type))
    return (
      <PortalVideoPlayer
        src={src}
        name={item.name}
        markers={markers}
        activeMarker={activeMarker}
        onPlayer={onPlayer}
        onTime={onTime}
        onMarker={onMarker}
        onWatched={onWatched}
      />
    );
  return <PostMediaImage src={src} name={item.name} />;
}

/** An image of the post: a skeleton while it comes (a Drive image goes through Ops and can take a
 * couple of seconds), then the whole image at once; a card when it doesn't come. */
function PostMediaImage({ src, name }: { src: string | undefined; name: string }) {
  const { t } = useTranslation();
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    // already in the browser's cache: loaded before React listened
    if (image.current?.complete) setState(image.current.naturalWidth ? "ready" : "failed");
  }, []);
  if (state === "failed" || !src)
    return (
      <div className="flex aspect-video w-full flex-col items-center justify-center gap-2 p-6 text-center">
        <ImageOff className="size-6 text-tertiary" aria-hidden="true" />
        <p className="text-14 font-medium text-primary">{t("zil_portal.image_failed_title")}</p>
        <p className="text-13 text-tertiary">{t("zil_portal.image_failed_text")}</p>
      </div>
    );
  return (
    <div className="relative">
      {state === "loading" && <MediaLoading />}
      <img
        ref={image}
        src={src}
        alt={name}
        onLoad={() => setState("ready")}
        onError={() => setState("failed")}
        className={cn(
          "max-h-[60vh] w-full object-contain transition-opacity duration-300",
          state === "loading" ? "h-[60vh] opacity-0" : "opacity-100"
        )}
      />
    </div>
  );
}

/** The post's media side by side, one at a time: a carousel's slides (a Drive folder's images, in
 * order) or a reel and its cover. Swipe or scroll, or the arrows; the counter says which one. */
function PostMediaStrip({ count, children }: { count: number; children: ReactNode }) {
  const { t } = useTranslation();
  const strip = useRef<HTMLDivElement>(null);
  const [index, setIndex] = useState(0);
  const slides = () => Array.from(strip.current?.children ?? []) as HTMLElement[];
  const onScroll = () => {
    const left = strip.current?.scrollLeft ?? 0;
    const offsets = slides().map((slide) => Math.abs(slide.offsetLeft - left));
    setIndex(offsets.indexOf(Math.min(...offsets)));
  };
  const go = (to: number) => {
    const slide = slides()[Math.max(0, Math.min(count - 1, to))];
    if (slide) strip.current?.scrollTo({ left: slide.offsetLeft, behavior: "smooth" });
  };
  return (
    <div className="py-2">
      <div className="relative">
        <div ref={strip} onScroll={onScroll} className="relative flex snap-x snap-mandatory gap-2 overflow-x-auto">
          {children}
        </div>
        {count > 1 && (
          <>
            <span className="absolute top-2 right-2 rounded-sm bg-surface-1 px-1.5 py-0.5 text-11 text-secondary">
              {t("zil_portal.slide_of", { current: index + 1, total: count })}
            </span>
            {index > 0 && (
              <button
                type="button"
                aria-label={t("zil_portal.previous_slide")}
                onClick={() => go(index - 1)}
                className="absolute top-1/2 left-2 grid size-8 -translate-y-1/2 place-items-center rounded-full border border-subtle bg-surface-1 text-secondary hover:text-primary"
              >
                <ChevronLeftOutline height={16} width={16} strokeWidth={2} />
              </button>
            )}
            {index < count - 1 && (
              <button
                type="button"
                aria-label={t("zil_portal.next_slide")}
                onClick={() => go(index + 1)}
                className="absolute top-1/2 right-2 grid size-8 -translate-y-1/2 place-items-center rounded-full border border-subtle bg-surface-1 text-secondary hover:text-primary"
              >
                <ChevronRightOutline height={16} width={16} strokeWidth={2} />
              </button>
            )}
          </>
        )}
      </div>
      {count > 1 && (
        <div className="mt-2 flex justify-center gap-1.5">
          {Array.from({ length: count }, (_, dot) => (
            <button
              key={dot}
              type="button"
              aria-label={t("zil_portal.slide_of", { current: dot + 1, total: count })}
              aria-current={dot === index}
              onClick={() => go(dot)}
              className={cn("size-1.5 rounded-full", dot === index ? "bg-accent-primary" : "bg-layer-3")}
            />
          ))}
        </div>
      )}
    </div>
  );
}

type Props = {
  projectId: string;
  postId: string | null;
  preview: boolean;
  /** the posts the arrows step through, in order (the calendar's, by date) */
  sequence: string[];
  onNavigate: (postId: string) => void;
  onClose: () => void;
};

/**
 * A post as the client sees it: a copy of the space app's work item peek in "modal" mode
 * (components/issues/peek-overview/layout.tsx + side-peek-view.tsx): header, title and copy, the
 * properties rows (estado, fecha, red/formato), divider, comments. Media go above the copy, big.
 */
export function PortalPostDetail({ projectId, postId, preview, sequence, onNavigate, onClose }: Props) {
  const { t, currentLocale } = useTranslation();
  const { mutate } = useSWRConfig();
  const {
    data: post,
    error,
    mutate: mutatePost,
  } = useSWR(postId ? `PORTAL_POST_${projectId}_${postId}` : null, () =>
    portalService.retrievePost(projectId, postId as string)
  );
  // the post's players, and where the one last played is: a comment can point at that second
  const players = useRef<Record<string, HTMLVideoElement | null>>({});
  const [current, setCurrent] = useState<TPortalPlayback["current"]>(null);
  // the comment whose mark was picked: it stands out in the conversation
  const [focused, setFocused] = useState<string | null>(null);
  useEffect(() => {
    setCurrent(null);
    setFocused(null);
  }, [postId]);
  // the team sees which posts its clients opened: each one opened, arrows included (not the team previewing)
  useEffect(() => {
    if (postId && !preview) void portalService.recordPostView(projectId, postId).catch(() => undefined);
  }, [projectId, postId, preview]);
  // the same conversation the comments below show (one request, shared): the timelines' marks
  const { data: conversation } = useSWR(postId ? `PORTAL_COMMENTS_${projectId}_${postId}` : null, () =>
    portalService.comments(projectId, postId as string)
  );
  // the client's own changes not sent yet (a team member previewing has none)
  const { data: drafted } = useSWR(postId && !preview ? draftsKey(projectId, postId) : null, () =>
    portalService.drafts(projectId, postId as string)
  );

  // the order the arrows follow, kept while the dialog is open: approving a post takes it out of the
  // list it was opened from, and the arrows must still know where they are
  const [order, setOrder] = useState<string[]>([]);
  const sequenceKey = sequence.join(",");
  useEffect(() => {
    if (!postId) {
      setOrder((now) => (now.length > 0 ? [] : now));
      return;
    }
    // follow the page's list while it has this post; when it drops out of it (approved, it leaves
    // "Para revisar"), keep the last one
    const next = sequenceKey ? sequenceKey.split(",") : [];
    setOrder((now) => {
      if (next.includes(postId)) return now.join(",") === sequenceKey ? now : next;
      return now.includes(postId) ? now : [postId];
    });
  }, [postId, sequenceKey]);
  const position = postId ? order.indexOf(postId) : -1;
  const previousId = position > 0 ? order[position - 1] : null;
  const nextId = position >= 0 && position < order.length - 1 ? order[position + 1] : null;
  // ← and → go to the previous and next post (not while typing or on a video's timeline)
  useEffect(() => {
    if (!postId) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, [contenteditable=true], [role=slider], video")) return;
      if (event.key === "ArrowLeft" && previousId) onNavigate(previousId);
      if (event.key === "ArrowRight" && nextId) onNavigate(nextId);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [postId, previousId, nextId, onNavigate]);

  // approving: the post moves on to Programado; "Deshacer" takes it back for a few minutes
  const [approving, setApproving] = useState(false);
  const hasDrafts = (drafted?.drafts.length ?? 0) > 0;
  const approval = async (undo: boolean) => {
    if (!postId || approving) return;
    setApproving(true);
    try {
      const next = undo
        ? await portalService.undoApprovePost(projectId, postId)
        : await portalService.approvePost(projectId, postId);
      await mutatePost((now: TZilPortalPostDetail | undefined) => (now ? { ...now, ...next } : now), {
        revalidate: false,
      });
      // the calendar's colors and the "Para revisar" cards follow
      void mutate((key) => typeof key === "string" && key.startsWith(`PORTAL_POSTS_${projectId}_`));
    } catch (failure) {
      const scheduled = (failure as { data?: { code?: string } } | undefined)?.data?.code === "scheduled";
      setToast({
        type: "error",
        title: t(scheduled ? "zil_portal.undo_scheduled" : undo ? "zil_portal.undo_error" : "zil_portal.approve_error"),
      });
      void mutatePost();
    } finally {
      setApproving(false);
    }
  };

  const track = (item: TZilPortalMedia) => (seconds: number) => {
    const at = Math.floor(seconds);
    setCurrent((now) => (now?.media === item.id && now.at === at ? now : { media: item.id, name: item.name, at }));
  };
  const seek = useCallback((media: string, at: number, scroll = true) => {
    const player = players.current[media];
    if (!player) return;
    player.currentTime = at;
    if (scroll) player.scrollIntoView({ behavior: "smooth", block: "center" });
    void player.play().catch(() => undefined);
  }, []);
  const pause = useCallback(() => {
    if (current) players.current[current.media]?.pause();
  }, [current]);
  // the videos the portal plays itself (Drive's preview can't jump to a second)
  const playable = new Set(
    (post?.media ?? []).filter((item) => item.kind !== "unavailable" && isVideo(item.type)).map((item) => item.id)
  );

  // The modal used to be a Headless UI `Dialog` + `Transition`. Propel's `DialogContent` sizes can't
  // express this geometry (whole screen on a phone, `h-[80%] w-3/5` on a computer), so, as upstream's
  // own work item peek (components/issues/peek-overview/layout.tsx), it is hand-rolled: Escape and a
  // press outside close it, Tab stays inside, and focus moves in on open and back on close.
  const isOpen = !!postId;
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const onDismiss = useEffectEvent(() => onClose());

  useEffect(() => {
    if (!isOpen) return;
    // popups opened from inside the panel (menus, pickers, tooltips) are portalled outside it
    const isInsideNestedPopup = (target: EventTarget | null) =>
      target instanceof Element &&
      !panelRef.current?.contains(target) &&
      !!target.closest('[data-prevent-outside-click], [role="menu"], [role="listbox"], [role="dialog"]');

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (event.defaultPrevented || isInsideNestedPopup(event.target)) return;
        onDismiss();
        return;
      }
      const panel = panelRef.current;
      if (event.key !== "Tab" || !panel || isInsideNestedPopup(document.activeElement)) return;
      const focusable = panel.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), video[controls], [contenteditable="true"], [tabindex]:not([tabindex="-1"])'
      );
      if (focusable.length === 0) {
        event.preventDefault();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const atBoundary = document.activeElement === panel || !panel.contains(document.activeElement);
      if (event.shiftKey && (document.activeElement === first || atBoundary)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || atBoundary)) {
        event.preventDefault();
        first.focus();
      }
    };

    const handleOutsideClick = (event: MouseEvent) => {
      const target = event.target;
      if (!(target instanceof Element)) return;
      if (panelRef.current?.contains(target) || isInsideNestedPopup(target)) return;
      onDismiss();
    };

    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panelRef.current?.focus();
    document.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handleOutsideClick);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handleOutsideClick);
      previouslyFocused?.focus();
    };
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <>
      <div aria-hidden="true" className="fixed inset-0 z-[28] animate-fade-in bg-backdrop motion-reduce:animate-none" />
      {/* the peek's modal size on a computer; the whole screen on a phone */}
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={post ? titleId : undefined}
        tabIndex={-1}
        className="fixed inset-0 z-[28] animate-fade-in bg-surface-1 transition-all duration-300 outline-none motion-reduce:animate-none md:inset-auto md:top-1/2 md:left-1/2 md:h-[80%] md:w-3/5 md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-lg"
      >
        <div className="flex size-full flex-col overflow-hidden">
          {/* header (PeekOverviewHeader) */}
          <div className="w-full flex-shrink-0 p-5">
            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={onClose}
                aria-label={t("zil_portal.close")}
                className="text-tertiary hover:text-secondary"
              >
                <MoveLeft className="size-4" />
              </button>
              <div className="flex min-w-0 items-center gap-3 text-13 text-secondary">
                {post?.publish_date && (
                  <span className="block min-w-0 truncate first-letter:uppercase">
                    {dayLabel(post.publish_date, dateLocale(currentLocale))}
                    {post.publish_time ? ` · ${post.publish_time}` : ""}
                  </span>
                )}
                {order.length > 1 && position >= 0 && (
                  <div className="flex flex-shrink-0 items-center gap-1">
                    <button
                      type="button"
                      disabled={!previousId}
                      onClick={() => previousId && onNavigate(previousId)}
                      aria-label={t("zil_portal.previous_post")}
                      className="rounded-sm p-0.5 text-tertiary hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
                    >
                      <ChevronLeftOutline className="size-4" />
                    </button>
                    <span className="tabular-nums">
                      {t("zil_portal.post_position", { current: position + 1, total: order.length })}
                    </span>
                    <button
                      type="button"
                      disabled={!nextId}
                      onClick={() => nextId && onNavigate(nextId)}
                      aria-label={t("zil_portal.next_post")}
                      className="rounded-sm p-0.5 text-tertiary hover:bg-layer-1 hover:text-secondary disabled:opacity-40"
                    >
                      <ChevronRightOutline className="size-4" />
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>
          {error ? (
            <p className="px-6 text-13 text-tertiary">{t("zil_portal.post_unavailable")}</p>
          ) : post ? (
            <div className="size-full overflow-y-auto px-6">
              {/* title and copy (PeekOverviewIssueDetails) */}
              <div className="w-full space-y-2">
                <h4 id={titleId} className="text-20 font-medium break-words">
                  {post.name}
                </h4>
                {post.media.length > 0 && (
                  <PostMediaStrip key={post.id} count={post.media.length}>
                    {post.media.map((item) => (
                      <div
                        key={item.id}
                        className="w-full flex-shrink-0 snap-center overflow-hidden rounded-md bg-layer-1"
                      >
                        <PostMediaItem
                          item={item}
                          markers={markersOf(
                            conversation?.comments,
                            drafted?.drafts,
                            item.id,
                            t("zil_portal.your_draft")
                          )}
                          activeMarker={focused}
                          onPlayer={(element) => {
                            players.current[item.id] = element;
                          }}
                          onTime={track(item)}
                          onMarker={(marker) => {
                            seek(item.id, marker.at, false);
                            setFocused(marker.id);
                          }}
                          onWatched={
                            preview
                              ? undefined
                              : (ranges, duration) =>
                                  void portalService
                                    .recordVideoWatch(projectId, post.id, {
                                      media: item.id,
                                      name: item.name,
                                      duration,
                                      ranges,
                                    })
                                    .catch(() => undefined)
                          }
                        />
                      </div>
                    ))}
                  </PostMediaStrip>
                )}
                {post.copy ? (
                  post.copy.map(({ networks, text }) => (
                    <div key={networks.join()} className="space-y-1">
                      {(post.copy?.length ?? 0) > 1 && (
                        <p className="text-13 text-tertiary first-letter:uppercase">{networks.join(", ")}</p>
                      )}
                      <p className="text-14 break-words whitespace-pre-line text-primary">{text}</p>
                    </div>
                  ))
                ) : (
                  <PortalContent id={post.id} projectId={projectId} html={post.description_html} />
                )}
                {post.links.length > 0 && (
                  <ul className="space-y-1">
                    {post.links.map((link) => (
                      <li key={link.url}>
                        <a
                          href={link.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-13 text-accent-primary hover:underline"
                        >
                          <ExternalLink className="size-3.5" />
                          {link.title}
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
                {post.script && (
                  <details className="group border-y border-subtle">
                    <summary className="flex w-full cursor-pointer list-none items-center justify-between py-3 text-left text-14 text-primary [&::-webkit-details-marker]:hidden">
                      <span>{t("zil_portal.approved_script", { version: post.script.version ?? 1 })}</span>
                      <ChevronDown
                        className="size-4 text-tertiary transition-transform group-open:rotate-180"
                        aria-hidden="true"
                      />
                    </summary>
                    <div className="pb-4">
                      <PortalScriptSheet
                        script={{ ...post.script, body_html: null, questions: [] }}
                        verdict={{ decision: null, comments: [], answers: {}, reactions: {}, reason: "" }}
                        editable={false}
                        commentable={false}
                        onChange={() => undefined}
                      />
                    </div>
                  </details>
                )}
              </div>
              {/* properties (PeekOverviewIssueProperties) */}
              <div className="mt-6 w-full space-y-2">
                <div className="flex h-8 items-center gap-3">
                  <div className="flex w-2/5 flex-shrink-0 items-center gap-1 text-13 text-tertiary sm:w-1/4">
                    <StateOutline className="size-4 flex-shrink-0" />
                    <span>{t("common.state")}</span>
                  </div>
                  <div className="flex min-w-0 flex-1 items-center gap-1.5 py-0.5 text-13">
                    <StateGroupIcon
                      stateGroup={post.status === "published" ? "completed" : "started"}
                      color={post.status_color ?? undefined}
                    />
                    {t(`zil_portal.status.${post.status}`)}
                  </div>
                </div>
                <div className="flex h-8 items-center gap-3">
                  <div className="flex w-2/5 flex-shrink-0 items-center gap-1 text-13 text-tertiary sm:w-1/4">
                    <DueDateOutline className="size-4 flex-shrink-0" />
                    <span>{t("zil_portal.publish_date")}</span>
                  </div>
                  <div className="min-w-0 flex-1 text-13 first-letter:uppercase">
                    {post.publish_date ? (
                      `${dayLabel(post.publish_date, dateLocale(currentLocale))}${post.publish_time ? ` · ${post.publish_time}` : ""}`
                    ) : (
                      <span className="text-secondary">{t("zil_portal.to_define")}</span>
                    )}
                  </div>
                </div>
                {post.labels.length > 0 && (
                  <div className="flex min-h-8 items-start gap-3">
                    <div className="flex h-8 w-2/5 flex-shrink-0 items-center gap-1 text-13 text-tertiary sm:w-1/4">
                      <LabelPropertyIcon className="size-4 flex-shrink-0" />
                      <span>{t("zil_portal.network_format")}</span>
                    </div>
                    <div className="flex min-w-0 flex-1 flex-wrap gap-1 py-1.5">
                      {post.labels.map((label) => (
                        <span
                          key={label.name}
                          className="inline-flex items-center gap-1 rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-secondary"
                        >
                          <span className="size-1.5 rounded-full" style={{ backgroundColor: label.color }} />
                          {label.name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              {/* divider */}
              <div className="my-5 h-[1] w-full border-t border-subtle" />
              {/* comments (PeekOverviewIssueActivity) */}
              <div className="w-full pb-5">
                <PortalComments
                  key={post.id}
                  projectId={projectId}
                  postId={post.id}
                  preview={preview}
                  playback={{ current, playable, seek, pause, focused }}
                  review={post.review}
                  onReview={(review) =>
                    void mutatePost((now: TZilPortalPostDetail | undefined) => (now ? { ...now, review } : now), {
                      revalidate: false,
                    })
                  }
                />
              </div>
            </div>
          ) : (
            <Loader className="px-6">
              <Loader.Item height="30px" />
              <div className="mt-3 space-y-2">
                <Loader.Item height="20px" width="70%" />
                <Loader.Item height="20px" width="60%" />
                <Loader.Item height="20px" width="60%" />
              </div>
            </Loader>
          )}
          {post && !preview && (post.can_approve || post.can_undo_approval) && (
            <div className="flex w-full flex-shrink-0 items-center justify-between gap-3 border-t border-subtle px-5 py-3">
              {post.can_undo_approval ? (
                <>
                  <span className="flex min-w-0 items-center gap-1.5 text-13 text-success-primary">
                    <Check className="size-4 flex-shrink-0" aria-hidden="true" />
                    {t("zil_portal.approved_post")}
                  </span>
                  <div className="flex flex-shrink-0 items-center gap-2">
                    <Button
                      variant="secondary"
                      size="lg"
                      stretch="auto"
                      label={t("zil_portal.undo")}
                      onClick={() => void approval(true)}
                      disabled={approving}
                    />
                    {nextId && (
                      <Button
                        variant="primary"
                        size="lg"
                        stretch="auto"
                        label={t("zil_portal.next")}
                        onClick={() => onNavigate(nextId)}
                      />
                    )}
                  </div>
                </>
              ) : (
                <>
                  <span className="min-w-0 text-13 text-secondary">
                    {hasDrafts ? t("zil_portal.approve_drafts_hint") : t("zil_portal.approve_hint")}
                  </span>
                  <Button
                    variant="primary"
                    size="lg"
                    stretch="auto"
                    icon={<Check className="size-4" />}
                    label={t("zil_portal.approve")}
                    onClick={() => void approval(false)}
                    disabled={approving || hasDrafts}
                    loading={approving}
                  />
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
