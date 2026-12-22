/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import { ImageIcon } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
// services
import type { TZilSheetFile } from "@/services/zil-publications.service";

// a frame only to show it: small enough to travel with the month's list
const PREVIEW_SIDE = 420;
const FRAME_MS = 40;

function drawFrame(video: HTMLVideoElement) {
  const scale = Math.min(1, PREVIEW_SIDE / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d")?.drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.75);
}

const clock = (ms: number) =>
  `${Math.floor(ms / 60_000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}.${Math.floor((ms % 1000) / 100)}`;

type Props = {
  videoUrl: string;
  cover: { ms: number | null; file: TZilSheetFile | null };
  /** the chosen frame as it was drawn */
  preview: string;
  /** the work item's pictures, to use one of them */
  images: TZilSheetFile[];
  /** TikTok goes with a frame whatever the others use */
  withTikTok: boolean;
  mediaUrl: (key: string) => string;
  busy: boolean;
  onChange: (cover: { ms: number | null; file: string | null }, preview: string) => void;
  onUpload: (file: File) => Promise<TZilSheetFile | null>;
};

/**
 * The cover of a video, which someone always chooses: a frame of it, found with the slider, or a
 * picture. Shows it whole and as the profile's grid crops it.
 */
export function CoverPicker(props: Props) {
  const { videoUrl, cover, preview, images, withTikTok, mediaUrl, busy, onChange, onUpload } = props;
  const { t } = useTranslation();
  const video = useRef<HTMLVideoElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [length, setLength] = useState(0);
  const [at, setAt] = useState(cover.ms ?? 0);
  // the frame on screen is the one of the slider
  const [settled, setSettled] = useState(false);
  const [unplayable, setUnplayable] = useState(false);

  const seek = (ms: number) => {
    setAt(ms);
    setSettled(false);
    if (video.current) video.current.currentTime = ms / 1000;
  };
  const takeFrame = () => {
    if (!video.current) return;
    const ms = Math.round(video.current.currentTime * 1000);
    // the picture stays for the other networks only when TikTok is what needs the frame
    onChange({ ms, file: withTikTok ? (cover.file?.key ?? null) : null }, drawFrame(video.current));
  };
  const takeImage = (key: string | null) => onChange({ ms: cover.ms, file: key }, preview);

  const chosen = cover.file ? mediaUrl(cover.file.key) : cover.ms !== null ? preview : "";
  return (
    <div className="flex flex-wrap items-start gap-4">
      <div className="flex w-44 flex-col gap-2">
        {unplayable ? (
          <p className="rounded-md border border-subtle p-3 text-12 text-danger-primary" role="alert">
            {t("zil_brand.publish.cover_unplayable")}
          </p>
        ) : (
          <>
            <video
              ref={video}
              src={videoUrl}
              crossOrigin="use-credentials"
              muted
              playsInline
              preload="auto"
              aria-label={t("zil_brand.publish.cover_frame")}
              className="max-h-72 w-full rounded-md border border-subtle bg-layer-1 object-contain"
              onLoadedMetadata={(event) => {
                setLength(Math.floor(event.currentTarget.duration * 1000));
                event.currentTarget.currentTime = at / 1000;
              }}
              onSeeked={() => setSettled(true)}
              onError={() => setUnplayable(true)}
            />
            <input
              type="range"
              min={0}
              max={length}
              step={FRAME_MS}
              value={Math.min(at, length)}
              disabled={length === 0}
              aria-label={t("zil_brand.publish.cover_frame")}
              aria-valuetext={clock(at)}
              onChange={(event) => seek(Number(event.target.value))}
              className="w-full"
              style={{ accentColor: "var(--background-color-accent-primary)" }}
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-12 text-tertiary tabular-nums">{clock(at)}</span>
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                disabled={busy || !settled}
                label={t("zil_brand.publish.cover_use_frame")}
                onClick={takeFrame}
              />
            </div>
          </>
        )}
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {cover.ms !== null || cover.file ? (
          <div className="flex items-end gap-3">
            {[
              { label: t("zil_brand.publish.cover_chosen"), shape: "aspect-[9/16]" },
              { label: t("zil_brand.publish.cover_grid"), shape: "aspect-[3/4]" },
            ].map(({ label, shape }) => (
              <figure key={shape} className="flex w-20 flex-col gap-1">
                {chosen ? (
                  <img src={chosen} alt="" className={`w-full rounded-sm border border-subtle object-cover ${shape}`} />
                ) : (
                  <span
                    className={`flex w-full items-center justify-center rounded-sm border border-subtle bg-layer-1 text-12 text-tertiary tabular-nums ${shape}`}
                  >
                    {clock(cover.ms ?? 0)}
                  </span>
                )}
                <figcaption className="text-12 text-tertiary">{label}</figcaption>
              </figure>
            ))}
          </div>
        ) : (
          <span className="flex aspect-[9/16] w-20 items-center justify-center rounded-sm border border-dashed border-subtle">
            <ImageIcon className="size-4 text-tertiary" />
          </span>
        )}
        {cover.file && withTikTok && (
          <p className="text-12 text-tertiary">
            {cover.ms === null
              ? t("zil_brand.publish.cover_tiktok")
              : t("zil_brand.publish.cover_tiktok_at", { at: clock(cover.ms) })}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={busy}
            label={t("zil_brand.publish.cover_upload")}
            onClick={() => input.current?.click()}
          />
          {cover.file && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              disabled={busy}
              label={t("zil_brand.publish.cover_remove_image")}
              onClick={() => takeImage(null)}
            />
          )}
          <input
            ref={input}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="hidden"
            onChange={async (event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              const added = file && (await onUpload(file));
              if (added) takeImage(added.key);
            }}
          />
        </div>
        {images.length > 0 && (
          <div className="flex flex-col gap-1">
            <span className="text-12 text-tertiary">{t("zil_brand.publish.cover_from_item")}</span>
            <div className="flex flex-wrap gap-2">
              {images.map((image) => (
                <button
                  key={image.key}
                  type="button"
                  disabled={busy}
                  title={image.name}
                  aria-label={image.name}
                  aria-pressed={cover.file?.key === image.key}
                  onClick={() => takeImage(image.key)}
                >
                  <img
                    src={mediaUrl(image.key)}
                    alt=""
                    loading="lazy"
                    className="h-16 w-10 rounded-sm border border-subtle object-cover hover:opacity-80"
                  />
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
