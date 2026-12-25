/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { observer } from "mobx-react";
import { Check, ExternalLink, FileText, FolderOpen, Pencil, Plus, Trash2, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Input } from "@makeplane/propel/components/input";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import type { TZilClientAssetInput } from "@plane/types";
// components
import { getZilErrorMessage, ZilClientAssetModal } from "@/components/pages/folder/zil-client-asset-modal";
import type { TZilBrandAsset, TZilBrandLink } from "@/services/zil-brand.service";
// local imports
import { BrandLoader, Empty, OpsCard, Section, SheetNotice } from "./brand-parts";
import { MetricoolAccountField } from "./metricool-account";
import { useBrandPage } from "./use-brand-page";

type TLinkFormProps = {
  initial: TZilBrandLink;
  isSaving: boolean;
  onSubmit: (link: TZilBrandLink) => void;
  onCancel: () => void;
};

function LinkForm({ initial, isSaving, onSubmit, onCancel }: TLinkFormProps) {
  const { t } = useTranslation();
  const [name, setName] = useState(initial.name);
  const [url, setUrl] = useState(initial.url);
  const urlRef = useRef<HTMLInputElement>(null);
  useEffect(() => urlRef.current?.focus(), []);
  const cancelOnEscape = (event: KeyboardEvent<HTMLInputElement>) => event.key === "Escape" && onCancel();

  return (
    <form
      className="flex flex-col gap-1.5 rounded-md border border-subtle bg-layer-1 p-2"
      onSubmit={(event) => {
        event.preventDefault();
        const link = url.trim();
        onSubmit({ name: name.trim(), url: /^https?:\/\//i.test(link) ? link : `https://${link}` });
      }}
    >
      <Input
        ref={urlRef}
        type="text"
        inputMode="url"
        required
        value={url}
        onChange={(event) => setUrl(event.target.value)}
        onKeyDown={cancelOnEscape}
        placeholder="https://drive.google.com/…"
        size="md"
        disabled={isSaving}
      />
      <div className="flex items-center gap-1.5">
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={cancelOnEscape}
          placeholder={t("zil_brand.link_name_placeholder")}
          size="md"
          maxLength={120}
          disabled={isSaving}
        />
        <button
          type="submit"
          disabled={isSaving}
          className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary"
          aria-label={t("zil_brand.save_link")}
        >
          <Check className="size-4" />
        </button>
        <button
          type="button"
          disabled={isSaving}
          onClick={onCancel}
          className="flex-shrink-0 rounded-sm p-1 text-tertiary hover:bg-layer-2 hover:text-primary"
          aria-label={t("zil_brand.cancel_link")}
        >
          <X className="size-4" />
        </button>
      </div>
    </form>
  );
}

type TLinksFieldProps = {
  links: TZilBrandLink[];
  isEditable: boolean;
  onSave: (links: TZilBrandLink[]) => Promise<boolean>;
};

/** A list of Drive links (materiales, finales): each opens in a new tab; members add, edit and remove them. */
function LinksField({ links, isEditable, onSave }: TLinksFieldProps) {
  const { t } = useTranslation();
  // the index of the link being edited, "new" while adding one
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const save = async (next: TZilBrandLink[]) => {
    setIsSaving(true);
    const saved = await onSave(next);
    setIsSaving(false);
    if (saved) setEditing(null);
  };

  return (
    <div className="flex flex-col gap-1">
      {links.length === 0 && editing !== "new" && (
        <span className="py-0.5 text-13 text-placeholder">{t("zil_brand.no_links")}</span>
      )}
      {links.map((link, index) =>
        editing === index ? (
          <LinkForm
            key={`${link.url}|${link.name}`}
            initial={link}
            isSaving={isSaving}
            onSubmit={(edited) => void save(links.map((current, i) => (i === index ? edited : current)))}
            onCancel={() => setEditing(null)}
          />
        ) : (
          <div key={`${link.url}|${link.name}`} className="group flex min-w-0 items-center gap-1.5 rounded-sm py-0.5">
            <a
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="flex min-w-0 items-center gap-1.5 text-13 text-accent-primary hover:underline"
              title={link.url}
            >
              <FolderOpen className="size-4 flex-shrink-0" />
              <span className="truncate">{link.name || link.url.replace(/^https?:\/\//, "")}</span>
              <ExternalLink className="size-3.5 flex-shrink-0" />
            </a>
            {isEditable && editing === null && (
              <div className="ml-auto flex flex-shrink-0 items-center opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
                <button
                  type="button"
                  onClick={() => setEditing(index)}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
                  aria-label={t("zil_brand.edit_link")}
                >
                  <Pencil className="size-3.5" />
                </button>
                <button
                  type="button"
                  disabled={isSaving}
                  onClick={() => void save(links.filter((_, i) => i !== index))}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                  aria-label={t("zil_brand.remove_link")}
                >
                  <Trash2 className="size-3.5" />
                </button>
              </div>
            )}
          </div>
        )
      )}
      {editing === "new" && (
        <LinkForm
          initial={{ name: "", url: "" }}
          isSaving={isSaving}
          onSubmit={(added) => void save([...links, added])}
          onCancel={() => setEditing(null)}
        />
      )}
      {isEditable && editing === null && (
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="mt-1 flex w-fit items-center gap-1 rounded-sm px-1 py-0.5 text-12 text-tertiary hover:bg-layer-1 hover:text-primary"
        >
          <Plus className="size-3.5" />
          {t("zil_brand.add_link")}
        </button>
      )}
    </div>
  );
}

type TAssetsSectionProps = {
  assets: TZilBrandAsset[];
  isEditable: boolean;
  onCreate: (data: TZilClientAssetInput) => Promise<void>;
  onUpdate: (assetId: string, changes: TZilClientAssetInput) => Promise<void>;
  onDelete: (assetId: string) => Promise<void>;
};

/** The brand's assets and useful links, kept in Zil and the same in every unit that works the brand. */
function AssetsSection({ assets, isEditable, onCreate, onUpdate, onDelete }: TAssetsSectionProps) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<TZilBrandAsset | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<TZilBrandAsset | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const openModal = (asset: TZilBrandAsset | null) => {
    setEditing(asset);
    setIsModalOpen(true);
  };

  const handleDelete = async () => {
    if (!pendingDelete) return;
    setIsDeleting(true);
    try {
      await onDelete(pendingDelete.id);
      setToast({ type: "success", title: t("page_tree.zil_client.assets.deleted") });
      setPendingDelete(null);
    } catch (error) {
      setToast({
        type: "error",
        title: t("page_tree.zil_client.assets.delete_error"),
        message: getZilErrorMessage(error),
      });
    } finally {
      setIsDeleting(false);
    }
  };

  const modalAsset = useMemo(
    () =>
      editing?.kind
        ? {
            id: editing.id,
            kind: editing.kind,
            label: editing.name,
            url: editing.url ?? "",
            externalId: editing.externalId ?? "",
            notes: editing.notes ?? "",
          }
        : null,
    [editing]
  );

  return (
    <Section title={t("zil_brand.assets")}>
      {assets.length === 0 ? (
        <Empty>{t("zil_brand.no_assets")}</Empty>
      ) : (
        <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
          {assets.map((asset) => (
            <li key={asset.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-13 text-primary">{asset.name}</span>
                <span className="text-11 text-tertiary">
                  {asset.kind ? t(`page_tree.zil_client.assets.kinds.${asset.kind}`) : asset.type}
                </span>
                {asset.notes && <span className="text-11 whitespace-pre-line text-secondary">{asset.notes}</span>}
              </div>
              <div className="flex flex-shrink-0 items-center gap-1">
                {isEditable && asset.kind && (
                  <>
                    <button
                      type="button"
                      onClick={() => openModal(asset)}
                      className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-primary"
                      aria-label={t("page_tree.zil_client.assets.edit")}
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setPendingDelete(asset)}
                      className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                      aria-label={t("page_tree.zil_client.assets.delete")}
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </>
                )}
                {asset.url && (
                  <a
                    href={asset.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-1 text-tertiary hover:text-primary"
                    aria-label={asset.name}
                  >
                    <ExternalLink className="size-4" />
                  </a>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {isEditable && (
        <button
          type="button"
          onClick={() => openModal(null)}
          className="flex w-fit items-center gap-1 rounded-sm px-1 py-0.5 text-12 text-tertiary hover:bg-layer-1 hover:text-primary"
        >
          <Plus className="size-3.5" />
          {t("page_tree.zil_client.assets.add")}
        </button>
      )}
      <ZilClientAssetModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        asset={modalAsset}
        onCreate={onCreate}
        onUpdate={onUpdate}
      />
      <ConfirmDialog
        isOpen={!!pendingDelete}
        handleClose={() => setPendingDelete(null)}
        handleSubmit={handleDelete}
        isSubmitting={isDeleting}
        title={t("page_tree.zil_client.assets.delete")}
        content={t("page_tree.zil_client.assets.delete_confirm", { name: pendingDelete?.name ?? "" })}
      />
    </Section>
  );
}

type Props = {
  workspaceSlug: string;
  projectId: string;
};

/** "Activos": where the brand's things are (Drive folders, Metricool), its assets and its identity files. */
export const ZilBrandAssets = observer(function ZilBrandAssets({ workspaceSlug, projectId }: Props) {
  const { t } = useTranslation();
  const { data, isEditable, saveOps, createAsset, updateAsset, deleteAsset } = useBrandPage(workspaceSlug, projectId);
  if (!data) return <BrandLoader />;

  const { brand, ops, sheet, unavailable } = data;

  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <OpsCard label={t("zil_brand.materials")}>
          <LinksField
            links={ops.materials_links}
            isEditable={isEditable}
            onSave={(links) => saveOps({ materials_links: links })}
          />
        </OpsCard>
        <OpsCard label={t("zil_brand.finals")}>
          <LinksField
            links={ops.finals_links}
            isEditable={isEditable}
            onSave={(links) => saveOps({ finals_links: links })}
          />
        </OpsCard>
        <OpsCard label="Metricool">
          <MetricoolAccountField workspaceSlug={workspaceSlug} projectId={projectId} brandName={brand.name} />
        </OpsCard>
      </div>

      <SheetNotice sheet={sheet} unavailable={unavailable} />

      {sheet && (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <AssetsSection
            assets={sheet.assets ?? []}
            isEditable={isEditable}
            onCreate={createAsset}
            onUpdate={updateAsset}
            onDelete={deleteAsset}
          />

          <Section title={t("zil_brand.files")}>
            {!sheet.files?.length ? (
              <Empty>{t("zil_brand.no_files")}</Empty>
            ) : (
              <ul className="flex flex-col divide-y divide-subtle rounded-md border border-subtle">
                {sheet.files.map((file) => (
                  <li key={file.id} className="flex items-center justify-between gap-3 px-3 py-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <FileText className="size-3.5 flex-shrink-0 text-tertiary" />
                      <span className="truncate text-13 text-primary">{file.name}</span>
                    </div>
                    {file.url && (
                      <a
                        href={file.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex-shrink-0 text-tertiary hover:text-primary"
                        aria-label={file.name}
                      >
                        <ExternalLink className="size-4" />
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>
      )}
    </div>
  );
});
