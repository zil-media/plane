/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef } from "react";
import { ChevronsDown } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
// local imports
import { VIDEO_REACTIONS, stillness, usePoster } from "./shared";

/** How long each cover stays before the next one comes up. */
const STAY = 1500;

function Cover({ video }: { video: TVideoEmbed }) {
  const poster = usePoster(video);
  return (
    <span className="block h-full w-full flex-shrink-0 bg-layer-3">
      {poster && <img src={poster} alt="" referrerPolicy="no-referrer" className="size-full object-cover" />}
    </span>
  );
}

/** The covers going by in a little phone, the way they will be seen. */
function Preview({ videos }: { videos: TVideoEmbed[] }) {
  const strip = useRef<HTMLSpanElement>(null);
  const shown = videos.slice(0, 4);
  const count = shown.length;
  useEffect(() => {
    if (count < 2 || stillness()) return;
    // each one waits and slides up; after the last comes the first again, and it starts over unnoticed
    const frames = Array.from({ length: count + 1 }, (_, at) => ({ transform: `translateY(${-100 * at}%)` }));
    const motion = strip.current?.animate(
      frames.flatMap((frame, at) =>
        at === count
          ? [{ ...frame, offset: 1 }]
          : [
              { ...frame, offset: at / count, easing: "linear" },
              { ...frame, offset: (at + 0.7) / count, easing: "cubic-bezier(0.3, 0, 0.1, 1)" },
            ]
      ),
      { duration: STAY * count, iterations: Infinity }
    );
    return () => motion?.cancel();
  }, [count]);
  return (
    <span
      aria-hidden="true"
      className="relative block h-20 w-12 flex-shrink-0 overflow-hidden rounded-lg bg-black ring-2 ring-white/80"
    >
      <span ref={strip} className="flex h-full flex-col">
        {shown.map((video) => (
          <Cover key={video.src} video={video} />
        ))}
        {shown[0] && <Cover video={shown[0]} />}
      </span>
    </span>
  );
}

type Props = {
  videos: TVideoEmbed[];
  /** how many already have a reaction */
  reacted: number;
  onOpen: () => void;
};

/** The way into the feed: it shows what is on the other side, so it makes them want to go. */
export function FeedEntry({ videos, reacted, onOpen }: Props) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      onClick={onOpen}
      className="group flex w-full items-center gap-4 rounded-xl bg-accent-primary p-3 text-left text-on-color transition-transform hover:scale-[1.01] active:scale-[0.99] motion-reduce:transition-none"
    >
      <Preview videos={videos} />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5 text-16 font-semibold">
          {t(reacted === 0 ? "zil_video.start" : "zil_video.resume")}
          <ChevronsDown
            className="size-5 flex-shrink-0 transition-transform group-hover:translate-y-1 motion-reduce:transition-none"
            aria-hidden="true"
          />
        </span>
        <span className="block text-13 opacity-90">
          {t("zil_video.react_prompt", { done: reacted, total: videos.length })}
        </span>
      </span>
      <span className="hidden flex-shrink-0 gap-1 pr-2 text-24 sm:flex" aria-hidden="true">
        {VIDEO_REACTIONS.slice(0, 3).map((item) => (
          <span key={item.key}>{item.emoji}</span>
        ))}
      </span>
    </button>
  );
}
