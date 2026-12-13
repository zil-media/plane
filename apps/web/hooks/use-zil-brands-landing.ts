/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
// hooks
import { useUser } from "@/hooks/store/user";
import { useZilMyBrands } from "@/hooks/use-zil-brands";

// per person too: someone else signing in on the same tab lands on their own page
const landedKey = (workspaceSlug: string, userId: string) => `zil-landed-${userId}-${workspaceSlug}`;

const alreadyLanded = (workspaceSlug: string, userId: string) =>
  typeof window === "undefined" || window.sessionStorage.getItem(landedKey(workspaceSlug, userId)) !== null;

/**
 * Who works on brands lands on "Mis marcas", not on Home: the first time they open the workspace in
 * this browser session (login, the address bar, the workspace switcher all arrive here). After that,
 * "Inicio" shows Home as usual. Returns true while it's still deciding, so Home doesn't flash first.
 */
export function useZilBrandsLanding(workspaceSlug: string | undefined) {
  const router = useRouter();
  const { data: currentUser } = useUser();
  const userId = currentUser?.id;
  // the workspace already decided in this render's lifetime (switching workspace decides again)
  const [decided, setDecided] = useState<string | null>(null);
  const deciding = !!workspaceSlug && !!userId && decided !== workspaceSlug && !alreadyLanded(workspaceSlug, userId);
  const { brands, isLoading } = useZilMyBrands(deciding ? workspaceSlug : undefined);

  useEffect(() => {
    if (!deciding || !workspaceSlug || !userId || isLoading) return;
    window.sessionStorage.setItem(landedKey(workspaceSlug, userId), "1");
    if (brands.some((brand) => brand.kind === "brand" && !brand.archived)) {
      router.replace(`/${workspaceSlug}/my-brands`);
      return;
    }
    setDecided(workspaceSlug);
  }, [deciding, workspaceSlug, userId, isLoading, brands, router]);

  return deciding;
}
