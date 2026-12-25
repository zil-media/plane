/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
import { Copy, ExternalLink, Mail, Send, UserMinus, UserPlus } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { Switch } from "@makeplane/propel/components/switch";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import type { TZilPortalClientAccess } from "@plane/types";
import { copyTextToClipboard, formatLocalizedDate } from "@plane/utils";
// hooks
import { useZilClientAccess, useZilProjectPortal } from "@/hooks/use-zil-brands";
// services
import { ZilBrandService } from "@/services/zil-brand.service";
// local imports
import { ZilClientInviteModal } from "./client-invite-modal";
import { ZilPublishModal } from "./publish-modal";
import { ZilScriptReviewers } from "./script-reviewers";

const zilBrandService = new ZilBrandService();

/** Zil re-pushes the roster to Ops on its own, in seconds: the portal is read again a few times meanwhile. */
const REFRESH_DELAYS_MS = [4000, 8000, 15000];

const emailKey = (email: string) => email.trim().toLowerCase();

type Props = {
  workspaceSlug: string;
  projectId: string;
  isEditable: boolean;
};

const STATUS_KEY: Record<TZilPortalClientAccess["status"], string> = {
  active: "zil_brand.portal_status_active",
  invited: "zil_brand.portal_status_invited",
  expired: "zil_brand.portal_status_expired",
  never: "zil_brand.portal_status_never",
};

/** When a client was last in the portal (before it recorded visits: their last login), day and hour. */
const seenOf = (client: TZilPortalClientAccess) => {
  const when = client.last_visit ?? client.last_login;
  return when ? formatLocalizedDate(when, "d MMM, HH:mm") : null;
};

/** One of the client's limits on changes: a whole number, saved when it changes and the field is left. */
function ChangeLimit(props: {
  id: string;
  label: string;
  value: number;
  max: number;
  disabled: boolean;
  onSave: (value: number) => Promise<void> | void;
}) {
  const { id, label, value, max, disabled, onSave } = props;
  const [draft, setDraft] = useState(String(value));
  const commit = () => {
    const next = Number(draft);
    if (!Number.isInteger(next) || next < 0 || next > max) {
      setDraft(String(value));
      return;
    }
    if (next !== value) void onSave(next);
  };
  return (
    <label htmlFor={id} className="flex flex-col gap-1 text-13 text-secondary">
      {label}
      <div className="w-28">
        <InputGroup size="xl">
          <Input
            id={id}
            type="number"
            size="xl"
            min={0}
            max={max}
            value={draft}
            disabled={disabled}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={commit}
          />
        </InputGroup>
      </div>
    </label>
  );
}

/**
 * The brand's client portal: on/off, its link and the client accounts. The accounts come from Zil
 * Workspace, so inviting and removing one is relayed to it (it pushes the roster back); their link can be resent.
 */
export const ZilClientPortalSection = observer(function ZilClientPortalSection(props: Props) {
  const { workspaceSlug, projectId, isEditable } = props;
  const { t } = useTranslation();
  const { portal, isLoading, setEnabled, resendInvite, setLimits, refresh } = useZilProjectPortal(
    workspaceSlug,
    projectId
  );
  const canInvite = isEditable && !!portal;
  const { access, refreshAccess } = useZilClientAccess(workspaceSlug, projectId, canInvite);
  const [busy, setBusy] = useState<string | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [inviting, setInviting] = useState(false);
  // emails just invited / being removed, shown as such until the portal data catches up
  const [pending, setPending] = useState<string[]>([]);
  const [revoking, setRevoking] = useState<string[]>([]);
  const [removeEmail, setRemoveEmail] = useState<string | null>(null);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);

  useEffect(() => {
    const scheduled = timers.current;
    return () => scheduled.forEach(clearTimeout);
  }, []);

  /** Read the portal (and who was invited) again a few times; at the last one, stop showing the wait. */
  const followUp = () => {
    timers.current.forEach(clearTimeout);
    timers.current = REFRESH_DELAYS_MS.map((delay, index) =>
      setTimeout(() => {
        void refresh();
        void refreshAccess();
        if (index === REFRESH_DELAYS_MS.length - 1) {
          setPending([]);
          setRevoking([]);
        }
      }, delay)
    );
  };

  const inviteOf = (email: string) => access?.invites.find((invite) => emailKey(invite.email) === emailKey(email));
  const known = new Set((portal?.clients ?? []).map((client) => emailKey(client.email)));
  const waiting = pending.filter((email) => !known.has(emailKey(email)));
  // the client's contacts in Zil not yet invited
  const invitable = (access?.contacts ?? []).filter(
    (contact) => !inviteOf(contact.email) && !known.has(emailKey(contact.email)) && !pending.includes(contact.email)
  );

  const removeAccess = async () => {
    const email = removeEmail;
    const invite = email ? inviteOf(email) : undefined;
    if (!email || !invite) return;
    setBusy(`remove-${email}`);
    try {
      await zilBrandService.revokeClientAccess(workspaceSlug, projectId, invite.id);
      setRevoking((now) => [...now, email]);
      setToast({ type: "success", title: t("zil_brand.client_revoked") });
      void refreshAccess();
      followUp();
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.client_revoke_error") });
    } finally {
      setBusy(null);
      setRemoveEmail(null);
    }
  };

  if (isLoading || !portal) return <Loader.Item height="96px" />;

  const run = async (key: string, action: () => Promise<unknown> | undefined, success?: string) => {
    setBusy(key);
    try {
      await action();
      if (success) setToast({ type: "success", title: success });
    } catch {
      setToast({ type: "error", title: t("toast.error"), message: t("zil_brand.portal_error") });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 rounded-md border border-subtle p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Switch
              size="sm"
              checked={portal.enabled}
              disabled={!isEditable || busy === "toggle"}
              onCheckedChange={() => void run("toggle", () => setEnabled(!portal.enabled))}
              aria-label={portal.enabled ? t("zil_brand.portal_enabled") : t("zil_brand.portal_disabled")}
            />
            <span className="text-13 text-primary">
              {portal.enabled ? t("zil_brand.portal_enabled") : t("zil_brand.portal_disabled")}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canInvite && access?.can_manage && (
              <Button
                stretch="auto"
                variant="secondary"
                size="xs"
                icon={<Icon icon={UserPlus} />}
                onClick={() => setInviting(true)}
                label={t("zil_brand.client_invite_open")}
              />
            )}
            {isEditable && portal.enabled && !portal.paused && (
              <Button
                stretch="auto"
                variant="primary"
                size="xs"
                icon={<Icon icon={Send} />}
                onClick={() => setPublishing(true)}
                label={t("zil_brand.publish_open")}
              />
            )}
            <Button
              stretch="auto"
              variant="secondary"
              size="xs"
              icon={<Icon icon={Copy} />}
              onClick={() =>
                void copyTextToClipboard(portal.url).then(() =>
                  setToast({ type: "success", title: t("zil_brand.portal_link_copied") })
                )
              }
              label={t("zil_brand.portal_copy_link")}
            />
            {portal.enabled && (
              <a
                href={portal.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-13 text-accent-primary hover:underline"
              >
                <ExternalLink className="size-3.5" />
                {t("zil_brand.portal_preview")}
              </a>
            )}
          </div>
        </div>
        <p className="text-13 text-tertiary">
          {portal.paused ? t("zil_brand.portal_paused") : t("zil_brand.portal_hint")}
        </p>
        {/* rounds of changes per post and the time to ask for them, from its first review */}
        <div className="flex flex-wrap gap-4">
          <ChangeLimit
            key={`rounds-${portal.change_rounds}`}
            id="portal-change-rounds"
            label={t("zil_brand.portal_change_rounds")}
            value={portal.change_rounds}
            max={20}
            disabled={!isEditable || busy === "limits"}
            onSave={(value) =>
              run("limits", () => setLimits({ change_rounds: value }), t("zil_brand.portal_limits_saved"))
            }
          />
          <ChangeLimit
            key={`days-${portal.change_days}`}
            id="portal-change-days"
            label={t("zil_brand.portal_change_days")}
            value={portal.change_days}
            max={60}
            disabled={!isEditable || busy === "limits"}
            onSave={(value) =>
              run("limits", () => setLimits({ change_days: value }), t("zil_brand.portal_limits_saved"))
            }
          />
        </div>
        <p className="text-11 text-placeholder">{t("zil_brand.portal_limits_hint")}</p>
        <ZilPublishModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          isOpen={publishing}
          changeRounds={portal.change_rounds}
          changeDays={portal.change_days}
          onClose={() => setPublishing(false)}
        />
        <ZilClientInviteModal
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          isOpen={inviting}
          contacts={invitable}
          onInvited={(emails) => {
            setPending((now) => [...now, ...emails]);
            void refreshAccess();
            followUp();
          }}
          onClose={() => setInviting(false)}
        />
        <ConfirmDialog
          isOpen={removeEmail !== null}
          handleClose={() => setRemoveEmail(null)}
          handleSubmit={removeAccess}
          isSubmitting={busy !== null && busy === `remove-${removeEmail}`}
          title={t("zil_brand.client_revoke_title")}
          content={t("zil_brand.client_revoke_content", { email: removeEmail ?? "" })}
          primaryButtonText={{ loading: t("zil_brand.client_revoking"), default: t("zil_brand.client_revoke_confirm") }}
          secondaryButtonText={t("cancel")}
        />
        {portal.clients.length === 0 && waiting.length === 0 ? (
          <p className="text-13 text-placeholder">{t("zil_brand.portal_no_clients")}</p>
        ) : (
          <ul className="flex flex-col divide-y divide-subtle-1">
            {waiting.map((email) => (
              <li key={`pending-${email}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-13 text-primary">{email}</span>
                  <span className="text-11 text-tertiary">{t("zil_brand.client_inviting")}</span>
                </div>
              </li>
            ))}
            {portal.clients.map((client) => (
              <li key={client.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-13 text-primary">{client.email}</span>
                  <span className="text-11 text-tertiary">
                    {revoking.includes(client.email) ? t("zil_brand.client_revoking") : t(STATUS_KEY[client.status])}
                    {/* the last time they were in the portal; before it recorded visits, their last login */}
                    {seenOf(client) && ` · ${t("zil_brand.portal_last_login")} ${seenOf(client)}`}
                  </span>
                </div>
                {isEditable &&
                  portal.enabled &&
                  !portal.paused &&
                  client.has_account &&
                  client.status !== "active" &&
                  !revoking.includes(client.email) && (
                    <Button
                      stretch="auto"
                      variant="ghost"
                      size="xs"
                      icon={<Icon icon={Mail} />}
                      disabled={busy === client.id}
                      onClick={() => void run(client.id, () => resendInvite(client.id), t("zil_brand.portal_resent"))}
                      label={t("zil_brand.portal_resend")}
                    />
                  )}
                {canInvite && access?.can_manage && inviteOf(client.email) && !revoking.includes(client.email) && (
                  <Button
                    stretch="auto"
                    variant="ghost"
                    size="xs"
                    icon={<Icon icon={UserMinus} />}
                    disabled={busy !== null}
                    onClick={() => setRemoveEmail(client.email)}
                    label={t("zil_brand.client_revoke")}
                  />
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      {portal.script_review && (
        <ZilScriptReviewers
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          reviewers={portal.script_review}
          disabled={!isEditable || busy === "limits"}
          onChange={(change) =>
            void run("limits", () => setLimits({ script_review: change }), t("zil_brand.portal_limits_saved"))
          }
        />
      )}
    </div>
  );
});
