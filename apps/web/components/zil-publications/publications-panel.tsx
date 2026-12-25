/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { groupBy, orderBy } from "lodash-es";
import { ExternalLink, FileText } from "lucide-react";
import Link from "next/link";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Loader } from "@plane/blocks/skeleton";
import { cn } from "@plane/utils";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
import { useZilProjectBrandProject } from "@/hooks/use-zil-brands";
import { useZilPlan, useZilPublications } from "@/hooks/use-zil-publications";
import type { TZilPublication, TZilPublicationState } from "@/services/zil-publications.service";
// local imports
import { AttentionList, WatchStatus } from "./attention-list";
import { BrandControls } from "./brand-controls";
import { firstLine, formatBrandDate, kindKey, networkName } from "./helpers";
import { LinkModal } from "./link-modal";
import { MonthSwitcher, currentMonthIndex, monthParam } from "./month-switcher";
import { MoveModal } from "./move-modal";
import { PublicationDialog } from "./publication-dialog";
import { PostLine, ScheduleModal } from "./schedule-modal";
import { StoriesModal } from "./stories-modal";

const BAD = new Set<TZilPublicationState>(["failed", "not_published", "unconfirmed"]);

function Thumbnail({ url }: { url: string }) {
  const [failed, setFailed] = useState(false);
  if (!url || failed)
    return (
      <span className="flex size-10 flex-shrink-0 items-center justify-center rounded-sm border border-subtle bg-layer-1">
        <FileText className="size-4 text-tertiary" />
      </span>
    );
  return (
    <img
      src={url}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
      className="size-10 flex-shrink-0 rounded-sm border border-subtle object-cover"
    />
  );
}

/** What Ops scheduled is a post per network in Metricool, and one publication for whoever reads it. */
const together = (posts: TZilPublication[]) =>
  // a copy on purpose: the post is the cache's own
  // oxlint-disable-next-line oxc/no-map-spread
  Object.values(groupBy(posts, (post) => (post.issue_id ? `${post.issue_id} ${post.publish_at}` : post.id))).map(
    ([first, ...others]) => ({
      ...first,
      thumbnail: first.thumbnail || (others.find((post) => post.thumbnail)?.thumbnail ?? ""),
      paused: first.paused || others.some((post) => post.paused),
      networks: [first, ...others].flatMap((post) => post.networks),
    })
  );

type TRowActions = {
  /** opens the post scheduled from Ops */
  onOpen: (issueId: string) => void;
  /** ties one loaded straight in Metricool to its item; missing where that can't be done */
  onLink?: (post: TZilPublication) => void;
};

function PostRow({ post, onOpen, onLink }: { post: TZilPublication } & TRowActions) {
  const { t } = useTranslation();
  const issueId = post.issue_id;
  const ahead = new Date(post.publish_at).getTime() > Date.now();
  // a story has no text; in anything else, its absence is worth seeing
  const text = firstLine(post) || (post.kind === "STORY" ? post.title : t("zil_brand.publications.no_text"));
  return (
    <li className="flex items-start gap-3 border-b border-subtle px-4 py-3 last:border-b-0">
      <span className="w-10 flex-shrink-0 text-13 font-medium text-primary tabular-nums">
        {formatBrandDate(post.publish_at, "HH:mm")}
      </span>
      <Thumbnail url={post.thumbnail} />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate text-13 text-primary" title={post.text}>
          {text || t(kindKey(post.kind))}
        </span>
        {(text || post.paused) && (
          <span className="text-12 text-tertiary">
            {[text && t(kindKey(post.kind)), post.paused && t("zil_brand.publish.state_paused")]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
        <div className="flex flex-wrap gap-x-3 gap-y-0.5">
          {post.networks.map((row) => {
            const label = `${networkName(row.network)}: ${t(`zil_brand.publications.state_${row.state}`)}`;
            return row.url ? (
              <a
                key={row.network}
                href={row.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-12 text-accent-primary hover:underline"
              >
                {label}
                <ExternalLink className="size-3" />
              </a>
            ) : (
              <span
                key={row.network}
                title={row.detail || undefined}
                className={cn("text-12", BAD.has(row.state) ? "text-danger-primary" : "text-secondary")}
              >
                {label}
              </span>
            );
          })}
        </div>
      </div>
      {issueId ? (
        <Button
          variant="secondary"
          size="xs"
          stretch="auto"
          label={t("zil_brand.publish.open_post")}
          onClick={() => onOpen(issueId)}
        />
      ) : (
        ahead &&
        onLink && (
          <Button
            variant="secondary"
            size="xs"
            stretch="auto"
            label={t("zil_brand.publish.link")}
            onClick={() => onLink(post)}
          />
        )
      )}
    </li>
  );
}

function Days({ title, posts, ...actions }: { title: string; posts: TZilPublication[] } & TRowActions) {
  if (posts.length === 0) return null;
  return (
    <section className="flex flex-col gap-3">
      <h3 className="text-13 font-medium text-tertiary">{title}</h3>
      {Object.entries(groupBy(posts, (post) => post.publish_at.slice(0, 10))).map(([day, ofDay]) => (
        <div key={day} className="flex flex-col gap-1">
          <h4 className="text-12 font-medium text-secondary">{formatBrandDate(`${day}T12:00:00`, "EEEE d MMM")}</h4>
          <ul className="rounded-md border border-subtle">
            {ofDay.map((post) => (
              <PostRow key={post.id} post={post} {...actions} />
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

type Props = { workspaceSlug: string; projectId: string };

/**
 * The "Programación" tab: what needs attention first, then the month as Metricool has it, what is
 * still to go out and what already did, and the calendar's posts that aren't there yet. From here the
 * brand is scheduled, moved and stopped.
 */
export function ZilPublicationsPanel({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const [monthIndex, setMonthIndex] = useState(currentMonthIndex);
  const [dialog, setDialog] = useState<"schedule" | "stories" | "move" | null>(null);
  const [opened, setOpened] = useState<string | null>(null);
  const [linking, setLinking] = useState<TZilPublication | null>(null);
  const brand = useZilProjectBrandProject(workspaceSlug, projectId);
  const { allowPermissions } = useUserPermissions();
  const can = (...roles: EUserPermissions[]) =>
    allowPermissions(roles, EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const isTeam = can(EUserPermissions.ADMIN, EUserPermissions.MEMBER);
  const month = monthParam(monthIndex);
  const { data, error, isLoading, mutate } = useZilPublications(workspaceSlug, projectId, month);
  const { data: plan } = useZilPlan(workspaceSlug, projectId, month, !!data?.account);

  const [ahead, done] = useMemo(() => {
    const now = Date.now();
    const posts = together(data?.posts ?? []);
    const isAhead = (post: TZilPublication) => new Date(post.publish_at).getTime() > now;
    return [posts.filter(isAhead), orderBy(posts, (post) => post.publish_at, "desc").filter((post) => !isAhead(post))];
  }, [data?.posts]);

  if (error && !data)
    return <p className="p-6 text-13 text-danger-primary">{t("zil_brand.publications.load_error")}</p>;
  if (isLoading || !data)
    return (
      <Loader className="flex flex-col gap-4 p-6">
        <Loader.Item height="56px" width="320px" />
        <Loader.Item height="88px" />
        <Loader.Item height="200px" />
      </Loader>
    );

  if (!data.enabled || !data.account)
    return (
      <div className="flex flex-col gap-1 p-6">
        <p className="text-13 text-primary">
          {t(data.enabled ? "zil_brand.publications.no_account" : "zil_brand.publications.disabled")}
        </p>
        {data.enabled && (
          <Link
            href={`/${workspaceSlug}/projects/${projectId}/brand/assets`}
            className="w-fit text-13 text-accent-primary hover:underline"
          >
            {t("zil_brand.publications.go_link")}
          </Link>
        )}
      </div>
    );

  const waiting = (plan?.posts ?? []).filter((post) => post.group !== "done");
  const actions = { onOpen: setOpened, onLink: isTeam && data.account.from_ops ? setLinking : undefined };
  return (
    <div className="flex min-w-0 flex-col gap-6 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h2 className="text-18 font-semibold text-primary">{t("sidebar.publications")}</h2>
          {error ? (
            <p className="text-13 text-danger-primary" role="alert">
              {t("zil_brand.publications.load_error")}
            </p>
          ) : (
            <WatchStatus watch={data.watch} />
          )}
          <a
            href={data.account.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex w-fit items-center gap-1 text-13 text-accent-primary hover:underline"
          >
            {t("zil_brand.publications.open_metricool")}
            <ExternalLink className="size-3.5" />
          </a>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <MonthSwitcher monthIndex={monthIndex} onChange={setMonthIndex} />
          {isTeam && plan && (
            <>
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                label={t("zil_brand.publish.stories")}
                onClick={() => setDialog("stories")}
              />
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                label={t("zil_brand.publish.move")}
                onClick={() => setDialog("move")}
              />
              <Button
                variant="primary"
                size="md"
                stretch="auto"
                label={t("zil_brand.publish.schedule")}
                onClick={() => setDialog("schedule")}
              />
            </>
          )}
        </div>
      </div>
      <AttentionList
        alerts={data.alerts}
        workspaceSlug={workspaceSlug}
        projectId={projectId}
        onChanged={() => mutate()}
      />
      {isTeam && plan && (
        <BrandControls
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          account={data.account}
          note={plan.note}
          isAdmin={can(EUserPermissions.ADMIN)}
        />
      )}
      {waiting.length > 0 && (
        <section className="flex flex-col gap-3">
          <h3 className="text-13 font-medium text-tertiary">
            {t("zil_brand.publish.not_scheduled_count", { count: waiting.length })}
          </h3>
          <ul className="rounded-md border border-subtle">
            {waiting.map((post) => (
              <PostLine key={post.issue.id} post={post}>
                {isTeam && (
                  <Button
                    variant="secondary"
                    size="xs"
                    stretch="auto"
                    label={t("zil_brand.publish.prepare")}
                    onClick={() => setOpened(post.issue.id)}
                  />
                )}
              </PostLine>
            ))}
          </ul>
        </section>
      )}
      {data.account.checked_at === null ? (
        <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">
          {t("zil_brand.publications.first_read")}
        </p>
      ) : data.posts.length === 0 ? (
        <p className="rounded-md border border-subtle p-6 text-13 text-tertiary">{t("zil_brand.publications.empty")}</p>
      ) : (
        <>
          <Days title={t("zil_brand.publications.ahead", { count: ahead.length })} posts={ahead} {...actions} />
          <Days title={t("zil_brand.publications.done", { count: done.length })} posts={done} {...actions} />
        </>
      )}
      {dialog === "schedule" && (
        <ScheduleModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          brandName={brand?.name ?? data.account.name}
          month={monthIndex}
          isAdmin={can(EUserPermissions.ADMIN)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "stories" && (
        <StoriesModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          handles={data.account.handles}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "move" && plan && (
        <MoveModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          posts={plan.posts}
          onClose={() => setDialog(null)}
        />
      )}
      {linking && plan && (
        <LinkModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          post={linking}
          items={plan.posts}
          onClose={() => setLinking(null)}
        />
      )}
      {opened && (
        <PublicationDialog
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          issueId={opened}
          onClose={() => setOpened(null)}
        />
      )}
    </div>
  );
}
