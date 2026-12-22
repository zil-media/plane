/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { ExternalLink } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { ConfirmDialog } from "@plane/blocks/dialog";
// hooks
import type { TZilSheetDraft, TZilSheetView } from "@/hooks/use-zil-sheet-draft";
import type { TZilDeviation, TZilPublicationAction, TZilTarget } from "@/services/zil-publications.service";
// local imports
import { causeText, formatBrandDate, networkName } from "./helpers";
import { TargetIcon } from "./sheet-parts";

/** What asks before it is done: it can't be taken back, or it could go out twice. */
type TAsk = { action: "cancel" | "resend"; target?: TZilTarget };

function Actions({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-wrap items-center gap-2">{children}</div>;
}

type TTargetRowProps = { target: TZilTarget; draft: TZilSheetDraft; onAsk: (ask: TAsk) => void };

function TargetRow({ target, draft, onAsk }: TTargetRowProps) {
  const { t } = useTranslation();
  const [url, setUrl] = useState<string | null>(null);
  const button = (label: string, onClick: () => void) => (
    <Button variant="secondary" size="xs" stretch="auto" disabled={draft.saving} label={label} onClick={onClick} />
  );
  const run = (action: TZilPublicationAction) => () => void draft.act(action, { target: target.id });
  const handle =
    target.handle && !/^\d+$/.test(target.handle) && target.network !== "youtube" ? ` @${target.handle}` : "";
  return (
    <li className="flex flex-col gap-2 border-b border-subtle px-4 py-2.5 last:border-b-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <TargetIcon state={target.removed ? "failed" : target.state} />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="truncate text-13 text-primary">
            {networkName(target.network)}
            {handle}
          </span>
          <span className="text-12 text-tertiary">
            {target.removed
              ? t("zil_brand.publications.alert_removed", { network: networkName(target.network) })
              : t(`zil_brand.publish.state_${target.state}`)}{" "}
            · {formatBrandDate(target.publish_at, "d MMM, HH:mm")}
            {target.scheduled_by && ` · ${target.scheduled_by.name}`}
          </span>
          {target.cause && (
            <span className="text-12 text-danger-primary" title={target.detail || undefined}>
              {causeText(t, target)}
            </span>
          )}
          {target.state === "unconfirmed" && (
            <span className="text-12 text-danger-primary">
              {t(target.undecided ? "zil_brand.publish.undecided" : "zil_brand.publish.looking")}
            </span>
          )}
        </div>
        <Actions>
          {target.url && (
            <a
              href={target.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-13 text-accent-primary hover:underline"
            >
              {t("zil_brand.publish.see_it")}
              <ExternalLink className="size-3.5" />
            </a>
          )}
          {target.state === "unconfirmed" && button(t("zil_brand.publish.look"), run("look"))}
          {target.undecided && button(t("zil_brand.publish.resend"), () => onAsk({ action: "resend", target }))}
          {target.state === "scheduled" && !target.removed && button(t("zil_brand.publish.pause"), run("pause"))}
          {target.state === "paused" && !target.removed && button(t("zil_brand.publish.resume"), run("resume"))}
          {target.state === "by_hand" && url === null && button(t("zil_brand.publish.done"), () => setUrl(""))}
          {target.state !== "published" && button(t("cancel"), () => onAsk({ action: "cancel", target }))}
        </Actions>
      </div>
      {url !== null && target.state === "by_hand" && (
        <Actions>
          <InputGroup size="md">
            <Input
              size="md"
              type="url"
              value={url}
              placeholder={t("zil_brand.publish.done_url")}
              aria-label={t("zil_brand.publish.done_url")}
              onChange={(event) => setUrl(event.target.value)}
            />
          </InputGroup>
          {button(t("zil_brand.publish.done"), () => void draft.act("done", { target: target.id, url: url.trim() }))}
        </Actions>
      )}
    </li>
  );
}

/** Metricool and Ops don't say the same: a person picks which one stays. */
function Deviation({ deviation, draft }: { deviation: TZilDeviation; draft: TZilSheetDraft }) {
  const { t } = useTranslation();
  const { kind, network, there, target } = deviation;
  const button = (label: string, action: TZilPublicationAction) => (
    <Button
      variant="secondary"
      size="xs"
      stretch="auto"
      disabled={draft.saving}
      label={label}
      onClick={() => void draft.act(action, { target })}
    />
  );
  return (
    <div className="flex flex-col gap-2 rounded-md border border-subtle p-3" role="alert">
      <span className="text-13 font-medium text-danger-primary">
        {t(`zil_brand.publications.alert_${kind}`, { network: networkName(network) })}
      </span>
      {(kind === "edited" || kind === "different") && there && (
        <div className="flex flex-col gap-0.5 text-12">
          <span className="text-tertiary">
            {t("zil_brand.publish.in_metricool")} · {formatBrandDate(there.date, "d MMM, HH:mm")}
          </span>
          <p className="line-clamp-4 whitespace-pre-line text-primary">{there.text}</p>
        </div>
      )}
      <Actions>
        {(kind === "edited" || kind === "different") && (
          <>
            {button(t("zil_brand.publish.bring"), "bring")}
            {button(t("zil_brand.publish.push"), "push")}
          </>
        )}
        {kind === "removed" && button(t("zil_brand.publish.remove_too"), "cancel")}
        {kind === "restored" && !deviation.twice && button(t("zil_brand.publish.keep"), "keep")}
        {(kind === "restored" || kind === "orphan") && button(t("zil_brand.publish.cancel_there"), "cancel")}
      </Actions>
    </div>
  );
}

/** Where the post is on each network and what can be done about it, with a confirmation for what matters. */
export function PublicationTargets({ draft, view }: { draft: TZilSheetDraft; view: TZilSheetView }) {
  const { t } = useTranslation();
  const [ask, setAsk] = useState<TAsk | null>(null);
  // one that isn't scheduled says it among what stops it
  const flags = view.targets.length > 0 ? Object.keys(view.flags).filter((flag) => flag !== "reason") : [];
  if (view.targets.length === 0 && view.deviations.length === 0) return null;

  const cancellable = view.targets.filter((target) => target.state !== "published");
  const asked = ask?.target ? [ask.target] : cancellable;
  const networks = asked.map((target) => networkName(target.network)).join(", ");
  return (
    <div className="flex flex-col gap-3">
      {flags.map((flag) => (
        <div key={flag} className="flex flex-wrap items-center gap-2 rounded-md border border-subtle p-3" role="alert">
          <span className="min-w-0 flex-1 text-13 font-medium text-danger-primary">
            {t(`zil_brand.publications.alert_${flag}`)}
          </span>
          <Button
            variant="secondary"
            size="xs"
            stretch="auto"
            disabled={draft.saving}
            label={t("zil_brand.publications.resolve")}
            onClick={() => void draft.act("unflag", { flag })}
          />
        </div>
      ))}
      {view.deviations.map((deviation) => (
        <Deviation key={`${deviation.target}-${deviation.kind}`} deviation={deviation} draft={draft} />
      ))}
      {view.targets.length > 0 && (
        <ul className="rounded-md border border-subtle">
          {view.targets.map((target) => (
            <TargetRow key={target.id} target={target} draft={draft} onAsk={setAsk} />
          ))}
        </ul>
      )}
      {cancellable.length > 1 && (
        <div className="flex">
          <Button
            variant="secondary"
            size="xs"
            stretch="auto"
            disabled={draft.saving}
            label={t("zil_brand.publish.cancel_all")}
            onClick={() => setAsk({ action: "cancel" })}
          />
        </div>
      )}
      <ConfirmDialog
        isOpen={ask !== null}
        variant={ask?.action === "resend" ? "primary" : undefined}
        isSubmitting={draft.saving}
        handleClose={() => setAsk(null)}
        handleSubmit={() =>
          void draft
            .act(ask?.action ?? "cancel", {
              target: ask?.target?.id,
              ...(ask?.action === "resend" ? { looked: true as const } : {}),
            })
            .then(() => setAsk(null))
        }
        title={t(ask?.action === "resend" ? "zil_brand.publish.resend" : "zil_brand.publish.cancel_title")}
        content={
          ask?.action === "resend"
            ? t("zil_brand.publish.looked", { networks, title: view.issue.name })
            : t("zil_brand.publish.cancel_content", { networks })
        }
        primaryButtonText={{
          default: t(ask?.action === "resend" ? "zil_brand.publish.resend" : "zil_brand.publish.cancel_confirm"),
          loading: t("zil_brand.publish.working"),
        }}
        secondaryButtonText={t("zil_brand.publish.back")}
      />
    </div>
  );
}
