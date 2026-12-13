/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ExternalLink } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
import { cn, videoEmbedOf } from "@plane/utils";

export const VIDEO_PROVIDER_NAME: Record<TVideoEmbed["provider"], string> = {
  instagram: "Instagram",
  tiktok: "TikTok",
  youtube: "YouTube",
  vimeo: "Vimeo",
  drive: "Google Drive",
  facebook: "Facebook",
};

/** The players of the video links in the references, as the client will see them in the portal. */
export function ReferenceVideos({ text }: { text: string }) {
  const { t } = useTranslation();
  // the same video pasted twice plays once
  const videos = [
    ...new Map(
      text
        .split("\n")
        .map(videoEmbedOf)
        .filter((video): video is TVideoEmbed => !!video)
        .map((video) => [video.src, video])
    ).values(),
  ];
  if (videos.length === 0) return null;
  return (
    <div className="flex flex-wrap items-start gap-3">
      {videos.map((video) => (
        <figure key={video.src} className={cn("space-y-1", video.vertical ? "w-[280px]" : "w-[420px] max-w-full")}>
          <iframe
            src={video.src}
            title={VIDEO_PROVIDER_NAME[video.provider]}
            className={cn(
              "w-full rounded-md border border-subtle bg-layer-1",
              video.provider === "instagram" ? "h-[580px]" : video.vertical ? "aspect-[9/16]" : "aspect-video"
            )}
            loading="lazy"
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
            className="inline-flex items-center gap-1 text-11 text-tertiary hover:text-secondary"
          >
            <ExternalLink className="size-3" aria-hidden="true" />
            {t("zil_scripts.open_reference", { provider: VIDEO_PROVIDER_NAME[video.provider] })}
          </a>
        </figure>
      ))}
    </div>
  );
}
