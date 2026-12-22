/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { AlertTriangle, Copy, ExternalLink } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { setToast } from "@plane/blocks/toast";
import { cn, copyTextToClipboard } from "@plane/utils";
// services
import type {
  TZilAlertAction,
  TZilPublicationAlert,
  TZilPublicationAlertKind,
  TZilPublicationWatch,
} from "@/services/zil-publications.service";
import { ZilPublicationsService } from "@/services/zil-publications.service";
// local imports
import { causeText, firstLine, formatBrandDate, kindKey, networkName } from "./helpers";
import { PublicationDialog } from "./publication-dialog";

const zilPublicationsService = new ZilPublicationsService();

/** When Metricool was last read, in red once what is shown may be old. */
export function WatchStatus({ watch }: { watch: TZilPublicationWatch }) {
  const { t } = useTranslation();
  const when = watch.checked_at ? formatBrandDate(watch.checked_at, "d MMM, HH:mm") : null;
  if (watch.stale)
    return (
      <p className="text-13 text-danger-primary" role="alert">
        {when ? t("zil_brand.publications.stale", { when }) : t("zil_brand.publications.never_checked")}
      </p>
    );
  return <p className="text-13 text-tertiary">{t("zil_brand.publications.checked", { when: when ?? "" })}</p>;
}

/** These close once the thing itself is done, in the post's own dialog or by Metricool coming back. */
const CLOSED_BY_DOING = new Set<TZilPublicationAlertKind>([
  "service",
  "not_sent",
  "send_unconfirmed",
  "edited",
  "removed",
  "restored",
  "different",
  "orphan",
  "client_changes",
  "client_undo",
  "reason",
  "by_hand",
  "brand_stopped",
]);

type TAlertRowProps = {
  alert: TZilPublicationAlert;
  /** where to act on it; none for Metricool's own trouble, which closes by itself */
  projectId: string | null;
  workspaceSlug: string;
  onChanged: () => Promise<unknown>;
  onOpen: () => void;
};

function AlertRow({ alert, projectId, workspaceSlug, onChanged, onOpen }: TAlertRowProps) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const { post, publication } = alert;
  const variant = alert.kind === "service" && alert.cause === "auth" ? "service_auth" : alert.kind;
  const title = t(`zil_brand.publications.alert_${variant}`, {
    network: networkName(alert.network),
    detail: alert.detail,
  });
  const hint =
    alert.kind === "not_sent"
      ? causeText(t, alert)
      : t(
          alert.kind === "failed"
            ? `zil_brand.publications.cause_${alert.cause || "unknown"}`
            : `zil_brand.publications.alert_${variant}_hint`
        );

  const act = async (action: TZilAlertAction) => {
    if (!projectId) return;
    setBusy(true);
    try {
      await zilPublicationsService.actOnAlert(workspaceSlug, projectId, alert.id, action);
      await onChanged();
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.publications.action_error") });
    } finally {
      setBusy(false);
    }
  };
  const copyMessage = () =>
    copyTextToClipboard(alert.client_message ?? "").then(() =>
      setToast({ type: "success", title: t("zil_brand.publications.message_copied") })
    );

  return (
    <li className="flex flex-col gap-2 border-b border-subtle px-4 py-3 last:border-b-0">
      <div className="flex items-start gap-3">
        <AlertTriangle
          className={cn(
            "mt-0.5 size-4 flex-shrink-0",
            alert.kind === "draft" || alert.kind === "manual" || alert.kind === "late"
              ? "text-tertiary"
              : "text-danger-primary"
          )}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="text-13 font-medium text-primary">
            {alert.brand_name && `${alert.brand_name}: `}
            {title}
          </span>
          {post && (
            <span className="truncate text-13 text-secondary">
              {[
                formatBrandDate(post.publish_at, "d MMM, HH:mm"),
                t(kindKey(post.kind)),
                firstLine(post) || publication?.title,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          )}
          {!post && publication && <span className="truncate text-13 text-secondary">{publication.title}</span>}
          <span className="text-12 text-tertiary">
            {[alert.at_risk > 0 && t("zil_brand.publications.at_risk", { count: alert.at_risk }), hint]
              .filter(Boolean)
              .join(" ")}
          </span>
          {alert.taken_by && (
            <span className="text-12 text-secondary">
              {t("zil_brand.publications.taken_by", { name: alert.taken_by.name })}
            </span>
          )}
        </div>
      </div>
      {projectId && (
        <div className="flex flex-wrap items-center gap-2 pl-7">
          {publication && (
            <Button
              variant="secondary"
              size="xs"
              stretch="auto"
              label={t("zil_brand.publish.open_post")}
              onClick={onOpen}
            />
          )}
          {alert.client_message && (
            <Button
              variant="secondary"
              size="xs"
              stretch="auto"
              icon={<Icon icon={Copy} />}
              label={t("zil_brand.publications.copy_message")}
              onClick={() => void copyMessage()}
            />
          )}
          <Button
            variant="secondary"
            size="xs"
            stretch="auto"
            disabled={busy}
            label={t(alert.taken_by ? "zil_brand.publications.release" : "zil_brand.publications.take")}
            onClick={() => void act(alert.taken_by ? "release" : "take")}
          />
          {!CLOSED_BY_DOING.has(alert.kind) && (
            <Button
              variant="secondary"
              size="xs"
              stretch="auto"
              disabled={busy}
              label={t(
                alert.kind === "account_changed"
                  ? "zil_brand.publications.accept_account"
                  : "zil_brand.publications.resolve"
              )}
              onClick={() => void act("resolve")}
            />
          )}
          {alert.metricool_url && (
            <a
              href={alert.metricool_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-13 text-accent-primary hover:underline"
            >
              {t("zil_brand.publications.open_metricool")}
              <ExternalLink className="size-3.5" />
            </a>
          )}
        </div>
      )}
    </li>
  );
}

type Props = {
  alerts: TZilPublicationAlert[];
  workspaceSlug: string;
  /** the brand they are all of; the board's alerts each carry theirs */
  projectId?: string;
  /** show only the first ones until asked for the rest */
  limit?: number;
  onChanged: () => Promise<unknown>;
};

/** What needs someone: what happened, what to do about it and the buttons for it. Nothing when all is well. */
export function AttentionList({ alerts, workspaceSlug, projectId, limit, onChanged }: Props) {
  const { t } = useTranslation();
  const [showAll, setShowAll] = useState(false);
  // kept here and not in the alert: dealing with it closes the alert, not what is being looked at
  const [opened, setOpened] = useState<{ projectId: string; issueId: string } | null>(null);
  const visible = limit && !showAll ? alerts.slice(0, limit) : alerts;
  return (
    <>
      {alerts.length > 0 && (
        <section className="flex flex-col gap-2">
          <h3 className="text-13 font-medium text-tertiary">
            {t("zil_brand.publications.attention", { count: alerts.length })}
          </h3>
          <ul className="rounded-md border border-subtle">
            {visible.map((alert) => (
              <AlertRow
                key={alert.id}
                alert={alert}
                projectId={alert.metricool_url ? (projectId ?? alert.project_id ?? null) : null}
                workspaceSlug={workspaceSlug}
                onChanged={onChanged}
                onOpen={() => {
                  const project = projectId ?? alert.project_id;
                  if (project && alert.publication)
                    setOpened({ projectId: project, issueId: alert.publication.issue_id });
                }}
              />
            ))}
          </ul>
          {visible.length < alerts.length && (
            <div className="flex">
              <Button
                variant="secondary"
                size="xs"
                stretch="auto"
                label={t("zil_brand.publications.show_all", { count: alerts.length })}
                onClick={() => setShowAll(true)}
              />
            </div>
          )}
        </section>
      )}
      {opened && (
        <PublicationDialog
          workspaceSlug={workspaceSlug}
          {...opened}
          onClose={() => {
            setOpened(null);
            void onChanged();
          }}
        />
      )}
    </>
  );
}
