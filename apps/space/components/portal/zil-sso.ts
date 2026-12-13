/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { SPACE_BASE_PATH } from "@plane/constants";

/** Zil Workspace's base URL, like the web app's (helpers/zil-workspace.ts): VITE_ZIL_URL, else the
 * Ops host with "ops." swapped for "workspace.". */
function zilWorkspaceUrl(): string {
  const envUrl = (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_ZIL_URL;
  if (envUrl) return envUrl.replace(/\/+$/, "");
  if (typeof window !== "undefined") {
    const { protocol, hostname, port } = window.location;
    if (hostname === "localhost" || hostname === "127.0.0.1") return "http://localhost:3000";
    if (hostname.startsWith("ops.")) return `${protocol}//workspace.${hostname.slice(4)}`;
    return `${protocol}//${hostname}${port ? `:${port}` : ""}`;
  }
  return "";
}

/** A production collaborator's way in: their Zil account. Workspace signs them in to Ops and Ops
 * sends them back to `portalPath` (a path inside the portal, e.g. "/portal/tandas"). */
export function zilSsoUrl(portalPath: string): string {
  const base = (SPACE_BASE_PATH || "/spaces").replace(/\/+$/, "");
  return `${zilWorkspaceUrl()}/api/sso/plane?next=${encodeURIComponent(`${base}${portalPath}`)}`;
}
