/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getZilWorkspaceUrl } from "@/helpers/zil-workspace";

type TEdition = { logoClick: () => void; stop: () => void };

/** What Zil Workspace serves at `/zil-logo.js` (leads: `src/zilLogo/index.ts`). */
type TZilLogoModule = {
  mountZilLogo: (host: HTMLElement) => () => void;
  startEdition: (options: {
    surfaces: { cards: string; buttons: string };
    warn: (context: string, error: unknown) => void;
  }) => TEdition;
};

/** Where an edition's snow piles up in Ops: the page panel, and thinner on work item cards and primary buttons. */
const SNOW_SURFACES = {
  cards: "[data-page-panel]",
  buttons: "main a[id^=issue_], main button.bg-accent-primary",
};

const ZIL_PATH =
  "M12.8857 19.0928H21.4629V32H0L10.1328 19.0928H1.67871V6.18555H23.0186L12.8857 19.0928ZM39.0742 32H26.166V6.18555H39.0742V32ZM57.001 32H44.0938V0H57.001V32Z";

/** The browser's own `import`: Vite wraps the ones it sees and reports their failures as a stale deploy,
 * which reloads the page (`reload-on-stale-chunk`). This file isn't ours to deploy. */
// oxlint-disable-next-line no-new-func, no-implied-eval
const importFromWorkspace = new Function("url", "return import(url)") as (url: string) => Promise<TZilLogoModule>;

const warn = (context: string, error: unknown) => console.warn(`[zil-logo] ${context}`, error);

/**
 * The animated Zil logo and its dated editions (Christmas snow, etc.), loaded from Zil Workspace so both
 * apps always show the same one: a new edition is made there and needs no Ops deploy. The still mark is
 * drawn until it loads, and stays if Workspace can't be reached.
 *
 * `onLogoClick` is what the edition does when the logo is clicked (nothing outside an edition).
 */
export function useZilSharedLogo() {
  const hostRef = useRef<HTMLSpanElement>(null);
  const edition = useRef<TEdition | null>(null);
  const [isLive, setIsLive] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let unmountLogo: (() => void) | undefined;
    const load = async () => {
      try {
        const shared = await importFromWorkspace(`${getZilWorkspaceUrl()}/zil-logo.js`);
        if (cancelled || !hostRef.current) return;
        unmountLogo = shared.mountZilLogo(hostRef.current);
        setIsLive(true);
        edition.current = shared.startEdition({ surfaces: SNOW_SURFACES, warn });
      } catch (error) {
        warn("load", error);
      }
    };
    void load();
    return () => {
      cancelled = true;
      unmountLogo?.();
      edition.current?.stop();
      edition.current = null;
    };
  }, []);

  const onLogoClick = useCallback(() => edition.current?.logoClick(), []);

  const logo = (
    <span className="relative block h-5 w-9 shrink-0 text-secondary" aria-hidden="true">
      {!isLive && (
        <svg viewBox="0 0 57 32" className="absolute inset-0 size-full" fill="currentColor">
          <path d={ZIL_PATH} />
        </svg>
      )}
      <span ref={hostRef} className="absolute inset-0" />
    </span>
  );

  return { logo, onLogoClick };
}
