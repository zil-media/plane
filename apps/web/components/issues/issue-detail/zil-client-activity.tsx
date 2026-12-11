/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
import { CircleCheck, Eye, Play } from "lucide-react";
import { useTranslation } from "@plane/i18n";
import type { TZilPostClientActivity } from "@plane/types";
// components
import { SidebarPropertyListItem } from "@/components/common/layout/sidebar/property-list-item";
// services
import { ZilBrandService } from "@/services/zil-brand.service";

const zilBrandService = new ZilBrandService();

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

type Props = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
};

/**
 * What the brand's clients did with a post published to them, from their portal: who opened it and
 * when, how much of each video they watched (each second once) and who approved it. Nothing for a
 * work item that isn't a brand's post published to its clients.
 */
export function IssueZilClientActivity({ workspaceSlug, projectId, issueId }: Props) {
  const { t } = useTranslation();
  const { data } = useSWR(`ZIL_POST_CLIENT_ACTIVITY_${projectId}_${issueId}`, () =>
    zilBrandService.getPostClientActivity(workspaceSlug, projectId, issueId)
  );
  const activity: TZilPostClientActivity | null | undefined = data?.activity;
  if (!activity) return null;

  const seen = activity.clients.filter((client) => client.last_seen_at);
  const videos = activity.clients.flatMap((client) =>
    client.videos.map((video) => ({ ...video, who: client.name || client.email }))
  );

  return (
    <>
      <SidebarPropertyListItem icon={Eye} label={t("zil_brand.activity_seen")}>
        <div className="flex min-w-0 flex-col gap-0.5 py-1.5 text-body-xs-regular">
          {seen.length === 0 ? (
            <span className="text-placeholder">{t("zil_brand.activity_not_seen")}</span>
          ) : (
            seen.map((client) => (
              <span key={client.email} className="break-words text-secondary">
                <span className="text-primary">{client.name || client.email}</span>
                {` · ${when(client.last_seen_at as string)} · `}
                {t("zil_brand.activity_times", { count: client.views })}
              </span>
            ))
          )}
        </div>
      </SidebarPropertyListItem>
      {videos.length > 0 && (
        <SidebarPropertyListItem icon={Play} label={t("zil_brand.activity_watched")}>
          <div className="flex min-w-0 flex-col gap-0.5 py-1.5 text-body-xs-regular">
            {videos.map((video) => (
              <span key={`${video.who}-${video.media}`} className="break-words text-secondary">
                <span className="text-primary">{video.who}</span>
                {` · ${t("zil_brand.activity_watched_of", {
                  watched: clock(video.watched),
                  duration: clock(video.duration),
                  percent: video.duration ? Math.min(100, Math.round((video.watched / video.duration) * 100)) : 0,
                })}`}
                {videos.some((other) => other.media !== video.media) && video.name && (
                  <span className="text-tertiary">{` · ${video.name}`}</span>
                )}
              </span>
            ))}
          </div>
        </SidebarPropertyListItem>
      )}
      {activity.approved_at && (
        <SidebarPropertyListItem icon={CircleCheck} label={t("zil_brand.activity_approved")}>
          <span className="min-w-0 py-1.5 text-body-xs-regular break-words text-secondary">
            {activity.approved_by && <span className="text-primary">{activity.approved_by}</span>}
            {`${activity.approved_by ? " · " : ""}${when(activity.approved_at)}`}
          </span>
        </SidebarPropertyListItem>
      )}
    </>
  );
}
