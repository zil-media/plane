/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { useTranslation } from "@plane/i18n";
import { Loader } from "@plane/blocks/skeleton";
// hooks
import { useZilProjectBrand, useZilProjectBrandProject } from "@/hooks/use-zil-brands";
// local imports
import { ZilBrandLogo } from "./brand-logo";

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** Whose brand it is, above its sub-pages: known from the person's brands before the sheet comes in. */
export function ZilBrandHeader({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const mine = useZilProjectBrandProject(workspaceSlug, projectId);
  const { data } = useZilProjectBrand(workspaceSlug, projectId);
  const brand = data?.brand ?? mine;
  const live = data?.sheet?.brand;

  if (!brand)
    return (
      <Loader>
        <Loader.Item height="56px" width="320px" />
      </Loader>
    );
  return (
    <div className="flex items-center gap-4">
      <ZilBrandLogo
        name={brand.name}
        logoUrl={live?.logoUrl || brand.logo_url}
        color={live?.color || brand.color}
        size={56}
      />
      <div className="flex min-w-0 flex-col gap-1">
        <h2 className="text-18 font-semibold text-primary">{live?.name || brand.name}</h2>
        <span className="text-13 text-tertiary">
          {brand.identifier}
          {brand.archived && ` · ${t("zil_brand.archived")}`}
        </span>
      </div>
    </div>
  );
}
