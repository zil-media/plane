/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ExternalLink, Play, X } from "lucide-react";
// plane imports
import {
  Dialog,
  DialogBody,
  DialogCloseGroup,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
import { cn, videoEmbedOf } from "@plane/utils";

const PROVIDER_NAME: Record<TVideoEmbed["provider"], string> = {
  instagram: "Instagram",
  tiktok: "TikTok",
  youtube: "YouTube",
  vimeo: "Vimeo",
  drive: "Google Drive",
  facebook: "Facebook",
};

export type TVideoReaction = "fire" | "like" | "doubt" | "dislike";

/** The reactions, in the order they're offered: the emoji and what it means. */
export const VIDEO_REACTIONS: { key: TVideoReaction; emoji: string }[] = [
  { key: "fire", emoji: "🔥" },
  { key: "like", emoji: "👍" },
  { key: "doubt", emoji: "🤔" },
  { key: "dislike", emoji: "👎" },
];

const EMOJI = Object.fromEntries(VIDEO_REACTIONS.map((item) => [item.key, item.emoji])) as Record<
  TVideoReaction,
  string
>;

const isLink = (line: string) => /^https?:\/\/\S+$/.test(line);

/** The cover of a video: the one the network serves directly, or its oEmbed thumbnail (TikTok's from Ops' API). */
function usePoster(video: TVideoEmbed) {
  const [poster, setPoster] = useState(video.poster);
  useEffect(() => {
    setPoster(video.poster);
    if (video.poster || !video.oembed) return;
    const controller = new AbortController();
    const oembed = video.oembed;
    const load = async () => {
      try {
        // Ops' own cover endpoint needs the session; the networks' oEmbed must not get it
        const own = oembed.includes("/api/video-cover/");
        const response = await fetch(oembed, {
          signal: controller.signal,
          credentials: own ? "include" : "omit",
        });
        if (!response.ok) return;
        const data = (await response.json()) as { thumbnail_url?: string };
        if (data.thumbnail_url) setPoster(data.thumbnail_url);
      } catch {
        // left the page, or the network refused: the card shows the network's name instead
      }
    };
    void load();
    return () => controller.abort();
  }, [video.poster, video.oembed]);
  return poster;
}

function VideoCard({
  video,
  number,
  reaction,
  onOpen,
}: {
  video: TVideoEmbed;
  number: number;
  reaction?: TVideoReaction;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  const poster = usePoster(video);
  const [broken, setBroken] = useState(false);
  const name = PROVIDER_NAME[video.provider];
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={t("zil_video.play_on", { provider: name })}
      className="group relative aspect-[9/16] w-full overflow-hidden rounded-lg border border-subtle bg-layer-1 text-left"
    >
      {poster && !broken && (
        <img
          src={poster}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setBroken(true)}
          className="absolute inset-0 size-full object-cover transition-transform duration-300 group-hover:scale-105"
        />
      )}
      <span className="absolute top-1.5 left-1.5 grid size-5 place-items-center rounded-full bg-backdrop text-11 text-on-color">
        {number}
      </span>
      {reaction && (
        <span
          className="shadow-sm absolute right-1.5 bottom-8 grid size-8 animate-fade-in place-items-center rounded-full bg-surface-1 text-16"
          title={t(`zil_video.reaction.${reaction}`)}
        >
          {EMOJI[reaction]}
        </span>
      )}
      <span className="absolute inset-0 grid place-items-center">
        <span className="shadow-sm grid size-10 place-items-center rounded-full bg-surface-1 text-primary transition-transform group-hover:scale-110">
          <Play className="size-4 translate-x-px fill-current" aria-hidden="true" />
        </span>
      </span>
      <span className="absolute inset-x-0 bottom-0 bg-backdrop px-2 py-1.5 text-11 text-on-color">{name}</span>
    </button>
  );
}

type PlayerProps = {
  videos: TVideoEmbed[];
  /** the one playing, or null while closed */
  at: number | null;
  onMove: (at: number | null) => void;
  reactions: Record<string, TVideoReaction>;
  onReact?: (link: string, reaction: TVideoReaction | null) => void;
};

/** The player of one reference, with the previous and next ones a click (or an arrow key) away. */
function VideoPlayer({ videos, at, onMove, reactions, onReact }: PlayerProps) {
  const { t } = useTranslation();
  // the step to the next reference after a reaction, cancelled if the person moves or closes first
  const advance = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(advance.current), [at]);
  const video = at === null ? null : (videos[at] ?? null);
  const name = video ? PROVIDER_NAME[video.provider] : "";
  const reaction = video ? reactions[video.url] : undefined;
  const hasPrevious = at !== null && at > 0;
  const hasNext = at !== null && at < videos.length - 1;
  useEffect(() => {
    if (at === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowLeft" && at > 0) onMove(at - 1);
      if (event.key === "ArrowRight" && at < videos.length - 1) onMove(at + 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [at, videos.length, onMove]);
  const react = (value: TVideoReaction) => {
    if (!video || !onReact) return;
    onReact(video.url, reaction === value ? null : value);
    // a reaction moves on to the next reference, like reviewing them in a row (after a beat, to see it land)
    if (reaction !== value && hasNext && at !== null) {
      window.clearTimeout(advance.current);
      advance.current = window.setTimeout(() => onMove(at + 1), 450);
    }
  };
  return (
    <Dialog
      open={!!video}
      onOpenChange={(open) => {
        if (!open) {
          // closed right after reacting: it stays closed instead of opening the next one
          window.clearTimeout(advance.current);
          onMove(null);
        }
      }}
    >
      <DialogContent size={video?.vertical ? "xs" : "lg"}>
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>
                {name}
                {videos.length > 1 && at !== null && (
                  <span className="font-normal ml-2 text-13 text-tertiary">
                    {t("zil_video.position", { current: at + 1, total: videos.length })}
                  </span>
                )}
              </DialogTitle>
            </DialogHeading>
            <DialogCloseGroup>
              <IconButton
                variant="ghost"
                size="xs"
                aria-label={t("close")}
                icon={<Icon icon={X} />}
                render={<DialogClose />}
              />
            </DialogCloseGroup>
          </DialogHeader>
          <DialogBody>
            {video && (
              <div className="space-y-3">
                <div className="flex items-center gap-2">
                  {videos.length > 1 && (
                    <IconButton
                      variant="ghost"
                      size="sm"
                      aria-label={t("zil_video.previous")}
                      icon={<Icon icon={ChevronLeft} />}
                      disabled={!hasPrevious}
                      onClick={() => at !== null && onMove(at - 1)}
                    />
                  )}
                  <iframe
                    key={video.src}
                    src={video.src}
                    title={name}
                    className={cn(
                      "mx-auto block w-full min-w-0 flex-1 rounded-md bg-layer-1",
                      video.provider === "instagram"
                        ? "h-[min(68vh,680px)] max-w-[380px]"
                        : video.vertical
                          ? "aspect-[9/16] max-h-[68vh] max-w-[380px]"
                          : "aspect-video"
                    )}
                    allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
                    allowFullScreen
                    referrerPolicy="strict-origin-when-cross-origin"
                    // the players are other sites (Instagram, YouTube…): none plays without its own origin, and being
                    // another origin it can't reach the page or lift the sandbox
                    // oxlint-disable-next-line react/iframe-missing-sandbox
                    sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-presentation"
                  />
                  {videos.length > 1 && (
                    <IconButton
                      variant="ghost"
                      size="sm"
                      aria-label={t("zil_video.next")}
                      icon={<Icon icon={ChevronRight} />}
                      disabled={!hasNext}
                      onClick={() => at !== null && onMove(at + 1)}
                    />
                  )}
                </div>
                <div className="flex flex-col items-center gap-2">
                  {onReact ? (
                    <div className="flex items-center gap-1 rounded-full border border-subtle bg-layer-1 p-1">
                      <span className="px-2 text-12 text-secondary">{t("zil_video.ask")}</span>
                      {VIDEO_REACTIONS.map((item) => (
                        <button
                          key={item.key}
                          type="button"
                          onClick={() => react(item.key)}
                          aria-pressed={reaction === item.key}
                          aria-label={t(`zil_video.reaction.${item.key}`)}
                          title={t(`zil_video.reaction.${item.key}`)}
                          className={cn(
                            "grid size-10 place-items-center rounded-full text-24 transition-transform duration-150 hover:scale-125 active:scale-95",
                            reaction === item.key
                              ? "scale-110 bg-accent-subtle ring-2 ring-accent-strong"
                              : reaction && "opacity-50 hover:opacity-100"
                          )}
                        >
                          {item.emoji}
                        </button>
                      ))}
                    </div>
                  ) : (
                    reaction && (
                      <span className="inline-flex items-center gap-1.5 text-13 text-secondary">
                        <span className="text-18">{EMOJI[reaction]}</span>
                        {t("zil_video.client_reacted", { reaction: t(`zil_video.reaction.${reaction}`) })}
                      </span>
                    )
                  )}
                  <a
                    href={video.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-12 text-tertiary hover:text-secondary"
                  >
                    <ExternalLink className="size-3" aria-hidden="true" />
                    {t("zil_video.open_on", { provider: name })}
                  </a>
                </div>
              </div>
            )}
          </DialogBody>
        </DialogMain>
      </DialogContent>
    </Dialog>
  );
}

type Props = {
  /** the references, one per line as the team wrote them (shown in that order, numbered) */
  lines: string[];
  /** also list the lines that aren't videos (links open in a new tab, notes read as text) */
  withOthers?: boolean;
  /** smaller cards, for the editor */
  compact?: boolean;
  /** what the client thinks of each video ({link: reaction}) */
  reactions?: Record<string, TVideoReaction>;
  /** the client reacting (null takes the reaction back); without it the reactions are only shown */
  onReact?: (link: string, reaction: TVideoReaction | null) => void;
};

/**
 * The video references of a script as numbered covers, in the order the team listed them: each opens
 * its player (a reel, a TikTok, a YouTube or Vimeo video, a Drive file) in a dialog that steps through
 * the rest, where the client can say whether each one works for them.
 */
export function VideoReferences({ lines, withOthers = false, compact = false, reactions = {}, onReact }: Props) {
  const { t } = useTranslation();
  const [at, setAt] = useState<number | null>(null);
  // the same line pasted twice shows once
  const unique = [...new Set(lines.map((line) => line.trim()).filter(Boolean))];
  const all = unique.map(videoEmbedOf);
  const videos = [
    ...new Map(all.filter((video): video is TVideoEmbed => !!video).map((video) => [video.src, video])).values(),
  ];
  const others = withOthers ? unique.filter((_, index) => !all[index]) : [];
  if (videos.length === 0 && others.length === 0) return null;
  const reacted = videos.filter((video) => reactions[video.url]).length;
  return (
    <div className="space-y-3">
      {onReact && videos.length > 0 && (
        <p className="text-13 text-secondary">
          {reacted === videos.length
            ? t("zil_video.all_reacted")
            : t("zil_video.react_prompt", { done: reacted, total: videos.length })}
        </p>
      )}
      {videos.length > 0 && (
        <div
          className={cn(
            "grid gap-2",
            compact
              ? "grid-cols-[repeat(auto-fill,minmax(96px,1fr))]"
              : "grid-cols-[repeat(auto-fill,minmax(132px,1fr))]"
          )}
          aria-label={t("zil_video.title")}
        >
          {videos.map((video, index) => (
            <VideoCard
              key={video.src}
              video={video}
              number={index + 1}
              reaction={reactions[video.url]}
              onOpen={() => setAt(index)}
            />
          ))}
        </div>
      )}
      {others.length > 0 && (
        <ul className="space-y-1">
          {others.map((line) => (
            <li key={line} className="ml-4 list-disc">
              {isLink(line) ? (
                <a href={line} target="_blank" rel="noopener noreferrer" className="text-accent-primary underline">
                  {line}
                </a>
              ) : (
                line
              )}
            </li>
          ))}
        </ul>
      )}
      <VideoPlayer videos={videos} at={at} onMove={setAt} reactions={reactions} onReact={onReact} />
    </div>
  );
}
