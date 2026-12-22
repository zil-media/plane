/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { cn } from "@plane/utils";
// hooks
import type { TZilSheetView } from "@/hooks/use-zil-sheet-draft";
// local imports
import { isVideo, networkName } from "./helpers";

type Props = {
  view: TZilSheetView;
  /** the network it is shown as */
  network: string;
  onNetwork: (network: string) => void;
  mediaUrl: (key: string) => string;
};

/** The post as it will look: its files, in order, and its text, network by network. */
export function PostPreview({ view, network, onNetwork, mediaUrl }: Props) {
  const { t } = useTranslation();
  const [index, setIndex] = useState(0);
  const at = Math.min(index, Math.max(view.files.length - 1, 0));
  const file = view.files[at];
  const handle = view.account?.handles[network];
  const tall = view.kind === "REEL" || view.kind === "STORY";
  const poster = view.cover.file ? mediaUrl(view.cover.file.key) : view.cover_preview || undefined;
  return (
    <div className="flex flex-col gap-3">
      {view.networks.length > 1 && (
        <div className="flex flex-wrap gap-1">
          {view.networks.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={name === network}
              onClick={() => onNetwork(name)}
              className={cn(
                "rounded-sm px-2 py-1 text-12",
                name === network ? "bg-layer-1 font-medium text-primary" : "text-tertiary hover:text-primary"
              )}
            >
              {networkName(name)}
            </button>
          ))}
        </div>
      )}
      <div className="overflow-hidden rounded-md border border-subtle">
        <p className="truncate px-3 py-2 text-12 font-medium text-primary">
          {handle && !/^\d+$/.test(handle) && network !== "youtube" ? `@${handle}` : view.account?.name}
        </p>
        <div className={cn("relative bg-layer-1", tall ? "aspect-[9/16]" : "aspect-[4/5]")}>
          {!file || file.broken ? (
            <div className="flex size-full flex-col items-center justify-center gap-2 px-6 text-center text-12 text-danger-primary">
              <TriangleAlert className="size-5" />
              {t(`zil_brand.publish.problem_${file ? "file_unreadable" : "no_file"}`, { name: file?.name ?? "" })}
            </div>
          ) : isVideo(file) ? (
            <video
              key={file.key}
              src={mediaUrl(file.key)}
              poster={poster}
              controls
              playsInline
              preload={poster ? "none" : "metadata"}
              aria-label={file.name}
              className="size-full object-contain"
            >
              <track kind="captions" />
            </video>
          ) : (
            <img src={mediaUrl(file.key)} alt={file.name} className="size-full object-contain" />
          )}
          {view.files.length > 1 && (
            <div className={cn("absolute inset-x-0 flex justify-center", isVideo(file) ? "top-2" : "bottom-2")}>
              <span className="flex items-center gap-1 rounded-md bg-surface-1 px-1">
                <IconButton
                  variant="ghost"
                  size="xs"
                  disabled={at === 0}
                  icon={<ChevronLeft className="size-3.5" />}
                  aria-label={t("prev")}
                  onClick={() => setIndex(at - 1)}
                />
                <span className="text-12 text-secondary tabular-nums">
                  {at + 1}/{view.files.length}
                </span>
                <IconButton
                  variant="ghost"
                  size="xs"
                  disabled={at === view.files.length - 1}
                  icon={<ChevronRight className="size-3.5" />}
                  aria-label={t("next")}
                  onClick={() => setIndex(at + 1)}
                />
              </span>
            </div>
          )}
        </div>
        {view.kind !== "STORY" && (
          <div className="px-3 py-2">
            <p className="line-clamp-3 text-12 whitespace-pre-line text-secondary">
              {view.texts[network] ?? view.text}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
