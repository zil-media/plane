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

const PROVIDER_NAME: Record<TVideoEmbed["provider"], string> = {
  instagram: "Instagram",
  tiktok: "TikTok",
  youtube: "YouTube",
  vimeo: "Vimeo",
  drive: "Google Drive",
  facebook: "Facebook",
};

const isLink = (line: string) => /^https?:\/\/\S+$/.test(line);

/**
 * The references the team left on a script: video links play in place (a reel, a TikTok, a YouTube
 * video), any other link opens in a new tab and a plain line reads as a note.
 */
export function PortalReferenceList({ lines }: { lines: string[] }) {
  const { t } = useTranslation();
  // the same line pasted twice shows once
  const unique = [...new Set(lines)];
  const all = unique.map(videoEmbedOf);
  const videos = [
    ...new Map(all.filter((video): video is TVideoEmbed => !!video).map((video) => [video.src, video])).values(),
  ];
  const rest = unique.filter((_, index) => !all[index]);
  return (
    <div className="space-y-4">
      {videos.length > 0 && (
        <div className="flex flex-wrap items-start gap-3">
          {videos.map((video) => (
            <figure
              key={video.src}
              className={cn("space-y-1", video.vertical ? "w-[280px] max-w-full" : "w-[420px] max-w-full")}
            >
              <iframe
                src={video.src}
                title={PROVIDER_NAME[video.provider]}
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
                {t("zil_portal.scripts.open_reference", { provider: PROVIDER_NAME[video.provider] })}
              </a>
            </figure>
          ))}
        </div>
      )}
      {rest.length > 0 && (
        <ul className="space-y-1">
          {rest.map((line) => (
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
    </div>
  );
}
