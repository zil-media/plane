/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { ExternalLink, Play, X } from "lucide-react";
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

const isLink = (line: string) => /^https?:\/\/\S+$/.test(line);

/** The cover of a video: the one the network serves directly, or its oEmbed thumbnail. */
function usePoster(video: TVideoEmbed) {
  const [poster, setPoster] = useState(video.poster);
  useEffect(() => {
    setPoster(video.poster);
    if (video.poster || !video.oembed) return;
    const controller = new AbortController();
    const oembed = video.oembed;
    const load = async () => {
      try {
        const response = await fetch(oembed, { signal: controller.signal });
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

function VideoCard({ video, onOpen }: { video: TVideoEmbed; onOpen: () => void }) {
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
      <span className="absolute inset-0 grid place-items-center">
        <span className="shadow-sm grid size-10 place-items-center rounded-full bg-surface-1 text-primary transition-transform group-hover:scale-110">
          <Play className="size-4 translate-x-px fill-current" aria-hidden="true" />
        </span>
      </span>
      <span className="absolute inset-x-0 bottom-0 bg-backdrop px-2 py-1.5 text-11 text-on-color">{name}</span>
    </button>
  );
}

function VideoPlayer({ video, onClose }: { video: TVideoEmbed | null; onClose: () => void }) {
  const { t } = useTranslation();
  const name = video ? PROVIDER_NAME[video.provider] : "";
  return (
    <Dialog
      open={!!video}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size={video?.vertical ? "xs" : "lg"}>
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{name}</DialogTitle>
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
              <div className="space-y-2">
                <iframe
                  src={video.src}
                  title={name}
                  className={cn(
                    "mx-auto block w-full rounded-md bg-layer-1",
                    video.provider === "instagram"
                      ? "h-[min(72vh,700px)] max-w-[400px]"
                      : video.vertical
                        ? "aspect-[9/16] max-h-[72vh] max-w-[400px]"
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
            )}
          </DialogBody>
        </DialogMain>
      </DialogContent>
    </Dialog>
  );
}

type Props = {
  /** the references, one per line as the team wrote them */
  lines: string[];
  /** also list the lines that aren't videos (links open in a new tab, notes read as text) */
  withOthers?: boolean;
  /** smaller cards, for the editor */
  compact?: boolean;
};

/**
 * The video references of a script as covers: each opens its player (a reel, a TikTok, a YouTube or
 * Vimeo video, a Drive file) in a dialog, so the page stays light however many there are.
 */
export function VideoReferences({ lines, withOthers = false, compact = false }: Props) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<TVideoEmbed | null>(null);
  // the same line pasted twice shows once
  const unique = [...new Set(lines.map((line) => line.trim()).filter(Boolean))];
  const all = unique.map(videoEmbedOf);
  const videos = [
    ...new Map(all.filter((video): video is TVideoEmbed => !!video).map((video) => [video.src, video])).values(),
  ];
  const others = withOthers ? unique.filter((_, index) => !all[index]) : [];
  if (videos.length === 0 && others.length === 0) return null;
  return (
    <div className="space-y-3">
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
          {videos.map((video) => (
            <VideoCard key={video.src} video={video} onOpen={() => setOpen(video)} />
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
      <VideoPlayer video={open} onClose={() => setOpen(null)} />
    </div>
  );
}
