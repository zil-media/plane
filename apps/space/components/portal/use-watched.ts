/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useEffectEvent, useRef } from "react";

/** How often a playing video reports what was played since its last report. */
const REPORT_EVERY_MS = 5000;
/** A jump between two time updates longer than this is a seek, not playback. */
const MAX_STEP = 1.5;

export type TWatchedReport = (ranges: [number, number][], duration: number) => void;

/**
 * The stretches of a video actually played ([[start, end]] in seconds): a seek ends one, so jumping
 * ahead doesn't count as watched. They go to `report` every few seconds while it plays, on pause and
 * end, when the tab is hidden and when the player goes away. No `report`: nothing is collected.
 */
export function useWatched(report: TWatchedReport | undefined) {
  const pending = useRef<[number, number][]>([]);
  const last = useRef<number | null>(null);
  const duration = useRef(0);

  const flush = useEffectEvent(() => {
    last.current = null;
    const ranges = pending.current.filter(([start, end]) => end - start >= 0.5);
    pending.current = [];
    if (report && ranges.length > 0 && duration.current > 0) report(ranges, duration.current);
  });

  // `report` may be a new function on every render: it's read when reporting, not followed
  const enabled = !!report;
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => flush(), REPORT_EVERY_MS);
    const onHide = () => {
      if (document.visibilityState === "hidden") flush();
    };
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onHide);
      flush();
    };
  }, [enabled]);

  return {
    /** a time update of the playing video */
    onTime: (element: HTMLVideoElement) => {
      if (!report || element.paused || element.seeking) return;
      // a live stream reports Infinity, a video still loading NaN: keep the last real length
      if (Number.isFinite(element.duration) && element.duration > 0) duration.current = element.duration;
      const now = element.currentTime;
      const previous = last.current;
      const open = pending.current[pending.current.length - 1];
      if (previous !== null && open && now >= previous && now - previous <= MAX_STEP) open[1] = now;
      else pending.current.push([now, now]);
      last.current = now;
    },
    /** a seek: what follows is a new stretch */
    onSeek: () => {
      last.current = null;
    },
    /** paused or ended: report now */
    onStop: (element: HTMLVideoElement) => {
      if (Number.isFinite(element.duration) && element.duration > 0) duration.current = element.duration;
      flush();
    },
  };
}
