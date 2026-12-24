/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Play } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
import { cn, videoEmbedOf } from "@plane/utils";
// local imports
import { FeedEntry } from "./feed-entry";
import { EMOJI, PROVIDER_NAME, usePoster } from "./shared";
import type { TReference, TVideoReaction } from "./shared";
import { VideoFeed } from "./video-feed";

/** The video of a line: its link, with whatever was noted beside it ("… me gusta el ritmo"). */
function referenceOf(line: string): TReference | null {
  const link = /https?:\/\/\S+/.exec(line)?.[0];
  const video = link ? videoEmbedOf(link) : null;
  return video && { ...video, line };
}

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

/** A line as it was written, with its links to open. */
export function Linked({ line }: { line: string }) {
  return line.split(/(https?:\/\/\S+)/).map((piece, at) =>
    at % 2 === 1 ? (
      <a
        // the pieces of a line don't move
        // oxlint-disable-next-line react/no-array-index-key
        key={at}
        href={piece}
        target="_blank"
        rel="noopener noreferrer"
        className="text-accent-primary underline"
      >
        {piece}
      </a>
    ) : (
      piece
    )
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
  const all = unique.map(referenceOf);
  const videos = [
    ...new Map(all.filter((video): video is TReference => !!video).map((video) => [video.src, video])).values(),
  ];
  // a video that has something noted beside it (or another link) is also read as it was written
  const others = withOthers ? unique.filter((line, index) => !all[index] || !isLink(line)) : [];
  if (videos.length === 0 && others.length === 0) return null;
  const reacted = videos.filter((video) => reactions[video.line]).length;
  return (
    <div className="space-y-3">
      {onReact &&
        videos.length > 0 &&
        (reacted === videos.length ? (
          <p className="text-13 text-secondary">{t("zil_video.all_reacted")}</p>
        ) : (
          <FeedEntry
            videos={videos}
            reacted={reacted}
            onOpen={() => setAt(videos.findIndex((video) => !reactions[video.line]))}
          />
        ))}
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
              reaction={reactions[video.line]}
              onOpen={() => setAt(index)}
            />
          ))}
        </div>
      )}
      {others.length > 0 && (
        <ul className="space-y-1">
          {others.map((line) => (
            <li key={line} className="ml-4 list-disc">
              <Linked line={line} />
            </li>
          ))}
        </ul>
      )}
      <VideoFeed videos={videos} start={at} onClose={() => setAt(null)} reactions={reactions} onReact={onReact} />
    </div>
  );
}
