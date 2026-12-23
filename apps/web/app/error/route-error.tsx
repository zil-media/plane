/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import { isRouteErrorResponse } from "react-router";
// lib
import { isStaleAssetError, recoverFromStaleAsset } from "@/lib/stale-asset-error";
import { reportClientError } from "@/lib/support/report-client-error";
// local
import { CustomErrorComponent } from "./index";

/** What a route's ErrorBoundary shows: reports the error, or reloads when it is a stale chunk. */
export function RouteError({ error }: { error: unknown }) {
  useEffect(() => {
    // Route responses (404s, redirects) are navigation, not defects.
    if (!isRouteErrorResponse(error)) reportClientError(error);
  }, [error]);
  // A stale chunk failure surfaces here as React Router's own wrapper error
  // (the failed dynamic import itself never reaches a window event) — recover
  // the same way entry.client.tsx does instead of just showing the error page.
  if (import.meta.env.PROD && isStaleAssetError(error)) recoverFromStaleAsset();

  return <CustomErrorComponent error={error} />;
}
