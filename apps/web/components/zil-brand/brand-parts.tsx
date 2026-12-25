/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Loader } from "@plane/blocks/skeleton";
import type { TZilProjectBrand } from "@/services/zil-brand.service";

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-13 font-medium text-tertiary">{title}</h3>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-13 text-placeholder">{children}</p>;
}

export function Notice({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-subtle bg-layer-1 px-4 py-3 text-13 text-secondary">{children}</p>;
}

export function OpsCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-subtle p-4">
      <span className="text-11 font-medium tracking-wide text-tertiary uppercase">{label}</span>
      {children}
    </div>
  );
}

/** Why what Zil Workspace knows of the brand isn't on the page, when it isn't. */
export function SheetNotice({ sheet, unavailable }: Pick<TZilProjectBrand, "sheet" | "unavailable">) {
  const { t } = useTranslation();
  if (unavailable) return <Notice>{t("zil_brand.unavailable")}</Notice>;
  if (!sheet) return <Notice>{t("zil_brand.no_sheet")}</Notice>;
  return null;
}

export function BrandLoader() {
  return (
    <Loader className="flex flex-col gap-4">
      <Loader.Item height="88px" />
      <Loader.Item height="200px" />
    </Loader>
  );
}
