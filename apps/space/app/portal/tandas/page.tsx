/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { Link } from "react-router";
import useSWR from "swr";
import { CalendarDays, CheckCircle2, MapPin } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { SitesPortalService } from "@plane/services";
import type { TZilPortalShoot } from "@plane/types";
import { renderFormattedDate } from "@plane/utils";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import { PortalBrandLogo } from "@/components/portal/brand-logo";
import { PortalMessage, PortalShell } from "@/components/portal/portal-shell";
import { usePortalGuard } from "@/components/portal/use-portal-guard";

const portalService = new SitesPortalService();

/** Today as YYYY-MM-DD in the person's own clock (a shoot date has no hour). */
function today(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

type TGroup = { key: string; title: string; shoots: TZilPortalShoot[] };

/** Hoy, Próximas, Sin fecha, Grabadas: each tanda in one group, the next to shoot first. */
function groupShoots(shoots: TZilPortalShoot[], t: (key: string) => string): TGroup[] {
  const day = today();
  const groups: TGroup[] = [
    { key: "today", title: t("zil_portal.shoots.today"), shoots: [] },
    { key: "upcoming", title: t("zil_portal.shoots.upcoming"), shoots: [] },
    { key: "undated", title: t("zil_portal.shoots.undated"), shoots: [] },
    { key: "recorded", title: t("zil_portal.shoots.recorded"), shoots: [] },
  ];
  const [todays, upcoming, undated, recorded] = groups;
  for (const shoot of shoots) {
    if (shoot.recorded_at) recorded.shoots.push(shoot);
    else if (!shoot.shoot_date) undated.shoots.push(shoot);
    else if (shoot.shoot_date <= day) todays.shoots.push(shoot);
    else upcoming.shoots.push(shoot);
  }
  recorded.shoots.sort((a, b) => (b.recorded_at ?? "").localeCompare(a.recorded_at ?? ""));
  return groups.filter((group) => group.shoots.length > 0);
}

function ShootCard({ shoot }: { shoot: TZilPortalShoot }) {
  const { t } = useTranslation();
  return (
    <li>
      <Link
        to={`/portal/tandas/${shoot.id}`}
        className="flex flex-col gap-3 rounded-md border border-subtle p-4 hover:border-strong hover:bg-layer-1"
      >
        <div className="flex items-center gap-2">
          <PortalBrandLogo
            name={shoot.brand.name}
            logoUrl={shoot.brand.logo_url}
            color={shoot.brand.color}
            size={24}
          />
          <span className="truncate text-13 text-secondary">{shoot.brand.name}</span>
        </div>
        <span className="text-14 font-medium text-primary">{shoot.name}</span>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-13 text-tertiary">
          {shoot.recorded_at ? (
            <span className="flex items-center gap-1">
              <CheckCircle2 className="size-3.5" aria-hidden="true" />
              {t("zil_portal.shoots.recorded_on", { date: renderFormattedDate(shoot.recorded_at) ?? "" })}
            </span>
          ) : (
            shoot.shoot_date && (
              <span className="flex items-center gap-1">
                <CalendarDays className="size-3.5" aria-hidden="true" />
                {renderFormattedDate(shoot.shoot_date)}
              </span>
            )
          )}
          {shoot.location && (
            <span className="flex min-w-0 items-center gap-1">
              <MapPin className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">{shoot.location}</span>
            </span>
          )}
          <span>{t("zil_portal.shoots.pieces_count", { count: shoot.pieces })}</span>
        </div>
      </Link>
    </li>
  );
}

/** "Mis tandas": the shooting days a production collaborator was put on, from every brand. */
const PortalShootsPage = observer(function PortalShootsPage() {
  const { t } = useTranslation();
  const ready = usePortalGuard();
  const { data, error } = useSWR(ready ? "PORTAL_SHOOTS" : null, () => portalService.shoots());
  const shoots = data?.shoots ?? [];
  // one look for the page: the unit when all the brands share it, Zil's otherwise
  const unit =
    shoots.length > 0 && shoots.every((shoot) => shoot.brand.unit === shoots[0].brand.unit)
      ? shoots[0].brand.unit
      : "zil";

  if (error)
    return (
      <PortalShell>
        <PortalMessage
          assetKey="server-error"
          title={t("zil_portal.shoots.error_title")}
          text={t("zil_portal.try_again")}
        />
      </PortalShell>
    );

  if (!ready || !data)
    return (
      <div className="flex h-screen w-full items-center justify-center bg-surface-1">
        <LogoSpinner />
      </div>
    );

  return (
    <PortalShell unit={unit}>
      <div className="flex flex-col gap-1">
        <h1 className="text-18 font-semibold text-primary">{t("zil_portal.shoots.title")}</h1>
        <p className="text-13 text-tertiary">{t("zil_portal.shoots.description")}</p>
      </div>
      {shoots.length === 0 ? (
        <PortalMessage
          assetKey="project"
          title={t("zil_portal.shoots.empty_title")}
          text={t("zil_portal.shoots.empty_text")}
        />
      ) : (
        groupShoots(shoots, t).map((group) => (
          <section key={group.key} className="flex flex-col gap-3">
            <h2 className="text-13 font-medium text-secondary">{group.title}</h2>
            <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {group.shoots.map((shoot) => (
                <ShootCard key={shoot.id} shoot={shoot} />
              ))}
            </ul>
          </section>
        ))
      )}
    </PortalShell>
  );
});

export default PortalShootsPage;
