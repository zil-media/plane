/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { orderBy } from "lodash-es";
import { ExternalLink } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Select } from "@plane/blocks/select";
import { setToast } from "@plane/blocks/toast";
// components
import { networkName } from "@/components/zil-publications/helpers";
// hooks
import { useZilMetricool } from "@/hooks/use-zil-publications";
import type { TZilMetricoolOption } from "@/services/zil-publications.service";
// local imports
import { ZilBrandLogo } from "./brand-logo";

type Props = { workspaceSlug: string; projectId: string; brandName: string };

/** The user connected on each network; Facebook's is a page number, which says nothing to a person. */
const handlesText = (handles: Record<string, string>) =>
  Object.entries(handles)
    .map(([network, handle]) =>
      network === "youtube" || /^\d+$/.test(handle) ? networkName(network) : `${networkName(network)} @${handle}`
    )
    .join(" · ");

const plain = (name: string) =>
  name
    .normalize("NFD")
    .replace(/[^a-zA-Z0-9]/g, "")
    .toLowerCase();

/** Which Metricool account is the brand's. An admin of the workspace picks it and confirms its logo and users. */
export function MetricoolAccountField({ workspaceSlug, projectId, brandName }: Props) {
  const { t } = useTranslation();
  const [choosing, setChoosing] = useState(false);
  const [picked, setPicked] = useState<TZilMetricoolOption | null>(null);
  const [unlinking, setUnlinking] = useState(false);
  const [busy, setBusy] = useState(false);
  const { link, options, optionsFailed, choose, unlink } = useZilMetricool(workspaceSlug, projectId, choosing);

  // the accounts named like the brand come first
  const sorted = useMemo(() => {
    const brand = plain(brandName);
    return orderBy(options ?? [], [
      (option) => !(plain(option.name).includes(brand) || brand.includes(plain(option.name) || "-")),
      (option) => option.taken_by !== null,
    ]);
  }, [options, brandName]);

  if (!link) return null;
  if (!link.enabled) return <p className="text-13 text-placeholder">{t("zil_brand.publications.disabled")}</p>;

  const run = async (action: () => Promise<void>, done: () => void) => {
    setBusy(true);
    try {
      await action();
      done();
    } catch (failure) {
      const code = (failure as { code?: string } | undefined)?.code;
      setToast({
        type: "error",
        title: t("toast.error"),
        message: t(
          code === "taken"
            ? "zil_brand.publications.account_taken"
            : code === "in_use"
              ? "zil_brand.publish.account_in_use"
              : "zil_brand.publications.link_error"
        ),
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2">
      {link.account ? (
        <div className="flex min-w-0 flex-col gap-0.5">
          <a
            href={link.account.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex w-fit max-w-full items-center gap-1 text-13 text-accent-primary hover:underline"
          >
            <span className="truncate">{link.account.name}</span>
            <ExternalLink className="size-3.5 flex-shrink-0" />
          </a>
          <span className="text-12 text-tertiary">{handlesText(link.account.handles)}</span>
        </div>
      ) : (
        <span className="text-13 text-placeholder">{t("zil_brand.board.metricool_no_account")}</span>
      )}
      {choosing && (
        <Select<TZilMetricoolOption>
          getValues={() => sorted}
          value={null}
          onChange={(blogId: string) => {
            const option = sorted.find((candidate) => candidate.blog_id === blogId);
            if (option?.taken_by)
              setToast({
                type: "error",
                title: t("zil_brand.publications.account_taken_by", { brand: option.taken_by }),
              });
            else if (option) setPicked(option);
          }}
          getOptionValue={(option) => option.blog_id}
          getOptionLabel={(option) => option.name}
          getOptionSearchText={(option) => `${option.name} ${Object.values(option.handles).join(" ")}`}
          getOptionDescription={(option) =>
            option.taken_by
              ? t("zil_brand.publications.account_taken_by", { brand: option.taken_by })
              : handlesText(option.handles)
          }
          disabled={!options}
          emptyMessage={t("zil_brand.publications.no_accounts")}
          placeholder={t("zil_brand.publications.choose_account")}
        >
          <Select.Trigger variant="select-ghost-lg" className="w-full min-w-0">
            <span className="truncate text-left text-placeholder">
              {t(
                optionsFailed
                  ? "zil_brand.publications.link_error"
                  : options
                    ? "zil_brand.publications.choose_account"
                    : "zil_brand.publications.loading_accounts"
              )}
            </span>
          </Select.Trigger>
        </Select>
      )}
      {link.can_link && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="xs"
            stretch="auto"
            label={t(
              choosing
                ? "cancel"
                : link.account
                  ? "zil_brand.publications.change_account"
                  : "zil_brand.publications.link_account"
            )}
            onClick={() => setChoosing((now) => !now)}
          />
          {link.account && !choosing && (
            <Button
              variant="secondary"
              size="xs"
              stretch="auto"
              label={t("zil_brand.publications.unlink_account")}
              onClick={() => setUnlinking(true)}
            />
          )}
        </div>
      )}
      <ConfirmDialog
        isOpen={picked !== null}
        variant="primary"
        customIcon={picked ? <ZilBrandLogo name={picked.name} logoUrl={picked.picture} size={32} /> : undefined}
        handleClose={() => setPicked(null)}
        handleSubmit={() =>
          run(
            () => choose(picked?.blog_id ?? ""),
            () => {
              setPicked(null);
              setChoosing(false);
            }
          )
        }
        isSubmitting={busy}
        title={t("zil_brand.publications.link_title", { brand: brandName })}
        content={t("zil_brand.publications.link_content", {
          account: picked?.name ?? "",
          handles: picked ? handlesText(picked.handles) || "—" : "",
        })}
        primaryButtonText={{
          loading: t("zil_brand.publications.linking"),
          default: t("zil_brand.publications.link_account"),
        }}
        secondaryButtonText={t("cancel")}
      />
      <ConfirmDialog
        isOpen={unlinking}
        handleClose={() => setUnlinking(false)}
        handleSubmit={() => run(unlink, () => setUnlinking(false))}
        isSubmitting={busy}
        title={t("zil_brand.publications.unlink_title")}
        content={t("zil_brand.publications.unlink_content")}
        primaryButtonText={{
          loading: t("zil_brand.publications.unlinking"),
          default: t("zil_brand.publications.unlink_account"),
        }}
        secondaryButtonText={t("cancel")}
      />
    </div>
  );
}
