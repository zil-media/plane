/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Play } from "lucide-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
import { cn, videoEmbedOf } from "@plane/utils";
// local imports
import { EMOJI, PROVIDER_NAME, usePoster } from "./shared";
import type { TVideoReaction } from "./shared";
import { VideoFeed } from "./video-feed";

const isLink = (line: string) => /^https?:\/\/\S+$/.test(line);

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
 * The video references of a script as numbered covers, in the order the team listed them: each opens the
 * feed on it (a reel, a TikTok, a YouTube or Vimeo video, a Drive file), where the rest are a swipe away
 * and the client can say what they think of each.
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
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-13 text-secondary">
            {reacted === videos.length
              ? t("zil_video.all_reacted")
              : t("zil_video.react_prompt", { done: reacted, total: videos.length })}
          </p>
          {reacted < videos.length && (
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              icon={<Play className="size-3.5 fill-current" />}
              label={t(reacted === 0 ? "zil_video.start" : "zil_video.resume")}
              onClick={() => setAt(videos.findIndex((video) => !reactions[video.url]))}
            />
          )}
        </div>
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
      <VideoFeed videos={videos} start={at} onClose={() => setAt(null)} reactions={reactions} onReact={onReact} />
    </div>
  );
}
