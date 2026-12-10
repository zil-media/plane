/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { LogoSpinner } from "@/components/common/logo-spinner";

/** Over an image or video of the post while it comes through Ops (a Drive file can take a few
 * seconds): the portal's own loader, as its pages show while they load. */
export function MediaLoading() {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-layer-1">
      <LogoSpinner />
    </div>
  );
}
