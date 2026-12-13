/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { Link } from "react-router";
import useSWR from "swr";
import { ArrowLeft, CalendarDays, CheckCircle2, ExternalLink, MapPin } from "lucide-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { SitesPortalService } from "@plane/services";
import type { TZilPortalShootDetail, TZilPortalShootLink } from "@plane/types";
import { cn, renderFormattedDate } from "@plane/utils";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import { PortalBrandLogo } from "@/components/portal/brand-logo";
import { PortalContent } from "@/components/portal/portal-content";
import { PortalMessage, PortalShell } from "@/components/portal/portal-shell";
import { usePortalGuard } from "@/components/portal/use-portal-guard";

const portalService = new SitesPortalService();

const fieldClass =
  "w-full rounded-md border border-subtle bg-surface-1 p-3 text-13 text-primary placeholder:text-placeholder focus:border-accent-strong focus:outline-none";

function Links({ links }: { links: TZilPortalShootLink[] }) {
  if (links.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1">
      {links.map((link) => (
        <li key={link.url}>
          <a
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex max-w-full items-center gap-1 text-13 text-accent-primary hover:underline"
          >
            <ExternalLink className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">{link.title}</span>
          </a>
        </li>
      ))}
    </ul>
  );
}

/** "Grabado": the link to the raw footage, then the tanda goes to the editor. */
function RecordForm({
  shoot,
  onDone,
}: {
  shoot: TZilPortalShootDetail;
  onDone: (next: TZilPortalShootDetail) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  // the shoot's Drive folder, when Zil made it: what most of the time gets pasted
  const [link, setLink] = useState(shoot.drive_folder_url ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  if (!open)
    return (
      <div className="flex">
        <Button
          variant="primary"
          size="lg"
          stretch="auto"
          onClick={() => setOpen(true)}
          label={t("zil_portal.shoots.mark_recorded")}
        />
      </div>
    );

  const submit = async () => {
    const value = link.trim();
    if (!/^https?:\/\//.test(value)) {
      setError(t("zil_portal.shoots.bad_link"));
      return;
    }
    setSaving(true);
    setError("");
    try {
      onDone(await portalService.recordShoot(shoot.id, value));
    } catch {
      setError(t("zil_portal.shoots.save_error"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col gap-3 rounded-md border border-subtle bg-layer-1 p-4">
      <div className="flex flex-col gap-1">
        <h3 className="text-14 font-medium text-primary">{t("zil_portal.shoots.recorded_title")}</h3>
        <p className="text-13 text-secondary">{t("zil_portal.shoots.recorded_text")}</p>
      </div>
      <input
        type="url"
        value={link}
        onChange={(event) => setLink(event.target.value)}
        placeholder={t("zil_portal.shoots.link_placeholder")}
        aria-label={t("zil_portal.shoots.recorded_title")}
        className={fieldClass}
      />
      {error && <p className="text-13 text-danger-primary">{error}</p>}
      <div className="flex justify-end gap-2">
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          onClick={() => setOpen(false)}
          label={t("zil_portal.shoots.cancel")}
        />
        <span className={cn("inline-flex", saving && "opacity-70")}>
          <Button
            variant="primary"
            size="sm"
            stretch="auto"
            onClick={() => void submit()}
            disabled={!link.trim() || saving}
            label={t("zil_portal.shoots.confirm_recorded")}
          />
        </span>
      </div>
    </div>
  );
}

/** The tanda's comments with the team: internal, never the client's. */
function ShootComments({ shoot, onAdded }: { shoot: TZilPortalShootDetail; onAdded: () => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const send = async () => {
    if (!text.trim() || sending) return;
    setSending(true);
    setError("");
    try {
      await portalService.addShootComment(shoot.id, text.trim());
      setText("");
      onAdded();
    } catch {
      setError(t("zil_portal.shoots.save_error"));
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-14 font-medium text-primary">{t("zil_portal.shoots.comments")}</h2>
        <p className="text-13 text-tertiary">{t("zil_portal.shoots.comments_hint")}</p>
      </div>
      {shoot.comments.map((comment) => (
        <div key={comment.id} className="flex flex-col gap-1">
          <div className="flex items-baseline gap-2">
            <span className="text-13 font-medium text-primary">{comment.author}</span>
            <span className="text-12 text-tertiary">{renderFormattedDate(comment.created_at)}</span>
          </div>
          <PortalContent
            id={comment.id}
            assetBase={`/api/public/portal/shoots/${shoot.id}/assets/`}
            html={comment.html}
          />
        </div>
      ))}
      <div className="flex flex-col gap-2">
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={t("zil_portal.shoots.comment_placeholder")}
          rows={3}
          maxLength={5000}
          className={cn(fieldClass, "resize-none")}
        />
        {error && <p className="text-13 text-danger-primary">{error}</p>}
        <div className="flex justify-end">
          <span className={cn("inline-flex", sending && "opacity-70")}>
            <Button
              variant="primary"
              size="sm"
              stretch="auto"
              onClick={() => void send()}
              disabled={!text.trim() || sending}
              label={t("zil_portal.shoots.send")}
            />
          </span>
        </div>
      </div>
    </section>
  );
}

/** One tanda: date, place, the pieces with their scripts and references, "Grabado" and the comments. */
const PortalShootPage = observer(function PortalShootPage() {
  const { t } = useTranslation();
  const ready = usePortalGuard();
  const { shootId } = useParams<{ shootId: string }>();
  const {
    data: shoot,
    error,
    mutate,
  } = useSWR(ready ? `PORTAL_SHOOT_${shootId}` : null, () => portalService.shoot(shootId));
  const [dropping, setDropping] = useState<string | null>(null);
  const assetBase = `/api/public/portal/shoots/${shootId}/assets/`;

  if (error)
    return (
      <PortalShell>
        <PortalMessage
          assetKey="invalid-link"
          title={t("zil_portal.shoots.error_title")}
          text={t("zil_portal.try_again")}
        />
      </PortalShell>
    );

  if (!ready || !shoot)
    return (
      <div className="flex h-screen w-full items-center justify-center bg-surface-1">
        <LogoSpinner />
      </div>
    );

  const drop = async (pieceId: string, name: string) => {
    if (!window.confirm(t("zil_portal.shoots.not_shot_confirm", { name }))) return;
    setDropping(pieceId);
    try {
      await mutate(await portalService.dropShootPiece(shoot.id, pieceId), { revalidate: false });
    } catch {
      window.alert(t("zil_portal.shoots.save_error"));
    } finally {
      setDropping(null);
    }
  };

  return (
    <PortalShell unit={shoot.brand.unit}>
      <Link to="/portal/tandas" className="flex items-center gap-1 text-13 text-secondary hover:text-primary">
        <ArrowLeft className="size-4" aria-hidden="true" />
        {t("zil_portal.shoots.back")}
      </Link>

      <header className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <PortalBrandLogo name={shoot.brand.name} logoUrl={shoot.brand.logo_url} color={shoot.brand.color} size={24} />
          <span className="truncate text-13 text-secondary">{shoot.brand.name}</span>
        </div>
        <h1 className="text-18 font-semibold text-primary">{shoot.name}</h1>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-13 text-secondary">
          {shoot.shoot_date && (
            <span className="flex items-center gap-1">
              <CalendarDays className="size-4" aria-hidden="true" />
              {renderFormattedDate(shoot.shoot_date)}
            </span>
          )}
          {shoot.location && (
            <span className="flex items-center gap-1">
              <MapPin className="size-4" aria-hidden="true" />
              {shoot.location}
            </span>
          )}
          <span>{t("zil_portal.shoots.pieces_count", { count: shoot.pieces.length })}</span>
        </div>
      </header>

      {shoot.recorded_at ? (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-subtle bg-layer-1 p-4 text-13 text-primary">
          <CheckCircle2 className="size-4 text-success-primary" aria-hidden="true" />
          <span>{t("zil_portal.shoots.recorded_on", { date: renderFormattedDate(shoot.recorded_at) ?? "" })}</span>
          {shoot.recorded_link && (
            <a
              href={shoot.recorded_link}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-accent-primary hover:underline"
            >
              <ExternalLink className="size-3.5" aria-hidden="true" />
              {t("zil_portal.shoots.open_footage")}
            </a>
          )}
        </div>
      ) : (
        <RecordForm shoot={shoot} onDone={(next) => void mutate(next, { revalidate: false })} />
      )}

      <PortalContent id={`shoot-${shoot.id}`} assetBase={assetBase} html={shoot.description_html} />
      <Links links={shoot.links} />

      <section className="flex flex-col gap-3">
        <h2 className="text-14 font-medium text-primary">{t("zil_portal.shoots.pieces")}</h2>
        <ol className="flex flex-col gap-3">
          {shoot.pieces.map((piece, index) => (
            <li key={piece.id} className="flex flex-col gap-3 rounded-md border border-subtle p-4">
              <div className="flex items-start justify-between gap-3">
                <span className="text-14 font-medium text-primary">
                  <span className="mr-2 text-tertiary">{index + 1}.</span>
                  {piece.name}
                </span>
                {!shoot.recorded_at && (
                  <button
                    type="button"
                    onClick={() => void drop(piece.id, piece.name)}
                    disabled={dropping === piece.id}
                    className="shrink-0 text-12 whitespace-nowrap text-tertiary hover:text-primary disabled:opacity-60"
                  >
                    {t("zil_portal.shoots.not_shot")}
                  </button>
                )}
              </div>
              {piece.description_html && piece.description_html !== "<p></p>" ? (
                <PortalContent id={piece.id} assetBase={assetBase} html={piece.description_html} />
              ) : (
                <p className="text-13 text-tertiary">{t("zil_portal.shoots.no_script")}</p>
              )}
              {piece.links.length > 0 && (
                <div className="flex flex-col gap-1">
                  <span className="text-12 font-medium text-tertiary">{t("zil_portal.shoots.references")}</span>
                  <Links links={piece.links} />
                </div>
              )}
            </li>
          ))}
        </ol>
      </section>

      <ShootComments shoot={shoot} onAdded={() => void mutate()} />
    </PortalShell>
  );
});

export default PortalShootPage;
