/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
// hooks
import { useZilMyBrands } from "@/hooks/use-zil-brands";

const landedKey = (workspaceSlug: string) => `zil-landed-${workspaceSlug}`;

const alreadyLanded = (workspaceSlug: string | undefined) =>
  !workspaceSlug || typeof window === "undefined" || window.sessionStorage.getItem(landedKey(workspaceSlug)) !== null;

/**
 * Who works on brands lands on "Mis marcas", not on Home: the first time they open the workspace in
 * this browser session (login, the address bar, the workspace switcher all arrive here). After that,
 * "Inicio" shows Home as usual. Returns true while it's still deciding, so Home doesn't flash first.
 */
export function useZilBrandsLanding(workspaceSlug: string | undefined) {
  const router = useRouter();
  // the workspace already decided in this render's lifetime (switching workspace decides again)
  const [decided, setDecided] = useState<string | null>(null);
  const deciding = !!workspaceSlug && decided !== workspaceSlug && !alreadyLanded(workspaceSlug);
  const { brands, isLoading } = useZilMyBrands(deciding ? workspaceSlug : undefined);

  useEffect(() => {
    if (!deciding || !workspaceSlug || isLoading) return;
    window.sessionStorage.setItem(landedKey(workspaceSlug), "1");
    if (brands.some((brand) => brand.kind === "brand" && !brand.archived)) {
      router.replace(`/${workspaceSlug}/my-brands`);
      return;
    }
    setDecided(workspaceSlug);
  }, [deciding, workspaceSlug, isLoading, brands, router]);

  return deciding;
}
