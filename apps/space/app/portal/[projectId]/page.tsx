/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { format, isValid, parseISO, startOfMonth } from "date-fns";
import { min, orderBy } from "lodash-es";
import { observer } from "mobx-react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { useTranslation } from "@plane/i18n";
import { SitesPortalService } from "@plane/services";
import { cn } from "@plane/utils";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import { PortalCalendar, monthRange } from "@/components/portal/calendar/calendar";
import { PortalDocuments } from "@/components/portal/documents";
import { PortalMessage, PortalShell } from "@/components/portal/portal-shell";
import { PortalPostDetail } from "@/components/portal/post-detail";
import { PortalReviewStrip } from "@/components/portal/review-strip";
import { PortalScriptReview } from "@/components/portal/script-review/script-review";
import { PortalScriptStrip } from "@/components/portal/script-review/script-strip";
import { PortalTour } from "@/components/portal/tour";
import { usePortalGuard } from "@/components/portal/use-portal-guard";
import { useUserProfile } from "@/hooks/store/use-user-profile";

const portalService = new SitesPortalService();

type TTab = "calendar" | "documents";

/** The brand's one screen: Calendario and Documentos. */
const PortalBrandPage = observer(function PortalBrandPage() {
  const { t } = useTranslation();
  const ready = usePortalGuard();
  const { projectId } = useParams<{ projectId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const postId = searchParams.get("post");
  const documentId = searchParams.get("doc");
  const scriptsId = searchParams.get("scripts");
  const tab: TTab = searchParams.get("tab") === "documents" || documentId ? "documents" : "calendar";
  // the month of the calendar an email is about
  const [askedMonth] = useState(() => {
    const asked = parseISO(`${searchParams.get("month") ?? ""}-01`);
    return isValid(asked) ? asked : null;
  });
  const [month, setMonth] = useState(() => askedMonth ?? startOfMonth(new Date()));
  // the welcome tour: once on a client's first visit (skippable), and again from "Guía"
  const profile = useUserProfile();
  const [touring, setTouring] = useState(false);
  const range = monthRange(month);

  const { data: brand, error: brandError } = useSWR(ready ? `PORTAL_BRAND_${projectId}` : null, () =>
    portalService.brand(projectId)
  );
  const { data: brands } = useSWR(ready ? "PORTAL_BRANDS" : null, () => portalService.brands());

  // the team sees when its clients were last in here ("Último ingreso"): on load, and when they come
  // back to a tab they left open (the API ignores the team previewing, and a visit lasts a while)
  const isClient = !!brand && !brand.preview;
  useEffect(() => {
    if (!isClient) return;
    const report = () => {
      if (document.visibilityState === "visible") void portalService.recordVisit(projectId).catch(() => undefined);
    };
    report();
    document.addEventListener("visibilitychange", report);
    return () => document.removeEventListener("visibilitychange", report);
  }, [isClient, projectId]);
  const {
    data: posts,
    isLoading,
    error: postsError,
  } = useSWR(brand ? `PORTAL_POSTS_${projectId}_${range.start}` : null, () => portalService.posts(projectId, range), {
    keepPreviousData: true,
  });

  // the calendar opens on the current month; if that one is empty but posts wait for review, it opens
  // on the month of the earliest of them instead. Only on the first response: after that the client
  // moves between months on their own.
  const openedOnFirstResponse = useRef(!!askedMonth);
  useEffect(() => {
    if (!posts || openedOnFirstResponse.current) return;
    openedOnFirstResponse.current = true;
    const monthKey = format(month, "yyyy-MM");
    if (posts.posts.some((post) => post.publish_date?.startsWith(monthKey))) return;
    const earliest = min(posts.to_review.map((post) => post.publish_date).filter((date): date is string => !!date));
    if (earliest) setMonth(startOfMonth(parseISO(earliest)));
  }, [posts, month]);

  // the batches of scripts waiting for the client (reviewed one at a time, from a card each)
  const { data: scriptBatches } = useSWR(brand ? `PORTAL_SCRIPT_BATCHES_${projectId}` : null, () =>
    portalService.scriptBatches(projectId)
  );

  const go = (params: Record<string, string | null>) => {
    const next = new URLSearchParams(searchParams.toString());
    for (const [key, value] of Object.entries(params)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    const query = next.toString();
    router.push(`/portal/${projectId}${query ? `?${query}` : ""}`);
  };

  const showMyBrands = (brands?.brands.length ?? 0) > 1;
  // what the post's arrows step through: the month's posts by date and hour, or the posts to review
  // when it was opened from those cards (and isn't in this month)
  const byDate = orderBy(posts?.posts ?? [], [
    (post) => post.publish_date ?? "",
    (post) => post.publish_time ?? "",
  ]).map((post) => post.id);
  const toReview = (posts?.to_review ?? []).map((post) => post.id);
  const sequence = postId && !byDate.includes(postId) && toReview.includes(postId) ? toReview : byDate;

  if (brandError)
    return (
      <PortalShell showMyBrands={showMyBrands}>
        {brandError?.status === 403 ? (
          <PortalMessage assetKey="no-access" title={t("zil_portal.paused_title")} text={t("zil_portal.paused_text")} />
        ) : (
          <PortalMessage
            assetKey="invalid-link"
            title={t("zil_portal.not_found_title")}
            text={t("zil_portal.not_found_text")}
          />
        )}
      </PortalShell>
    );

  if (!ready || !brand)
    return (
      <div className="flex h-screen w-full items-center justify-center bg-surface-1">
        <LogoSpinner />
      </div>
    );

  const firstVisit = !brand.preview && !!profile.data?.id && !profile.data.is_tour_completed;
  const endTour = () => {
    setTouring(false);
    if (!profile.data?.is_tour_completed) void profile.updateUserProfile({ is_tour_completed: true });
  };

  return (
    <PortalShell brand={brand} showMyBrands={showMyBrands} onTour={brand.preview ? undefined : () => setTouring(true)}>
      {(touring || firstVisit) && (
        <div className="fixed top-0 left-0 z-30 grid h-full w-full place-items-center overflow-y-auto bg-backdrop transition-opacity">
          <PortalTour brandName={brand.name} onComplete={endTour} />
        </div>
      )}
      {brand.preview && (
        <p className="rounded-md bg-layer-1 px-3 py-2 text-13 text-secondary">{t("zil_portal.preview_notice")}</p>
      )}
      <nav className="flex gap-1 border-b border-subtle">
        {(
          [
            ["calendar", t("zil_portal.calendar")],
            ["documents", t("zil_portal.documents")],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => go({ tab: key === "documents" ? "documents" : null, doc: null })}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-14",
              tab === key ? "border-accent-strong font-medium text-primary" : "border-transparent text-secondary"
            )}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "calendar" ? (
        <>
          {postsError && (
            <p className="rounded-md bg-layer-1 px-3 py-2 text-13 text-danger-primary">
              {t("zil_portal.calendar_load_error")}
            </p>
          )}
          <PortalScriptStrip batches={scriptBatches?.batches ?? []} onOpen={(id) => go({ scripts: id })} />
          <PortalReviewStrip posts={posts?.to_review ?? []} onOpen={(id) => go({ post: id })} />
          <PortalCalendar
            month={month}
            posts={posts?.posts ?? []}
            loading={isLoading}
            onMonthChange={setMonth}
            onOpen={(id) => go({ post: id })}
            openPostId={postId}
          />
        </>
      ) : (
        <PortalDocuments
          projectId={projectId}
          documentId={documentId}
          preview={!!brand.preview}
          onOpen={(id) => go({ doc: id, tab: "documents" })}
        />
      )}

      <PortalPostDetail
        projectId={projectId}
        postId={postId}
        preview={!!brand.preview}
        sequence={sequence}
        onNavigate={(id) => go({ post: id })}
        onClose={() => go({ post: null })}
      />
      <PortalScriptReview
        projectId={projectId}
        batchId={scriptsId}
        preview={!!brand.preview}
        onClose={() => go({ scripts: null })}
      />
    </PortalShell>
  );
});

export default PortalBrandPage;
