/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Navigate } from "react-router";
import type { Route } from "./+types/brand";

/** In place of `/brand` in the history: a redirect of the loader leaves it there, and going back returns to it. */
export default function Brand({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId } = params;
  return <Navigate to={`/${workspaceSlug}/projects/${projectId}/brand/knowledge/`} replace />;
}
