/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useId, useRef, useState } from "react";
import { omit } from "lodash-es";
import { ArrowUp, CircleCheck, Plus, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { TextArea } from "@makeplane/propel/components/text-area";
// hooks
import type { TZilSheetDraft, TZilSheetView } from "@/hooks/use-zil-sheet-draft";
import type { TZilProblem, TZilSheetFile, TZilSheetKind } from "@/services/zil-publications.service";
// local imports
import { CoverPicker } from "./cover-picker";
import { NETWORKS, formatBrandDate, isVideo, networkName } from "./helpers";
import { PostPreview } from "./post-preview";
import { Problems } from "./sheet-parts";

const KINDS: TZilSheetKind[] = ["REEL", "POST", "CAROUSEL", "STORY"];
const KNOWN_FIELDS = ["date", "time", "networks", "kind", "text", "files", "cover", "approval"];
/** What the item says now, taken again instead of what was written here. */
const FOLLOW: Record<string, ("text" | "files" | "networks" | "kind")[]> = {
  item_text: ["text"],
  item_files: ["files"],
  item_labels: ["networks", "kind"],
};
const MORE_FIELDS = ["first_comment", "collaborators"];

function Label({ children }: { children: React.ReactNode }) {
  return <span className="text-13 text-tertiary">{children}</span>;
}

const valueText = (change: unknown) => (Array.isArray(change) ? change.map(String).join(", ") : String(change ?? "—"));

/** What the client said, or who says it for them; a post changed after their yes needs one of the two. */
function Approval({ draft, view, problems }: { draft: TZilSheetDraft; view: TZilSheetView; problems: TZilProblem[] }) {
  const { t } = useTranslation();
  const [vouching, setVouching] = useState(false);
  const [who, setWho] = useState("");
  const [reason, setReason] = useState("");
  const { approval } = view;
  if (approval.status === "team") return null;
  const said =
    approval.status === "outside" && approval.outside
      ? t("zil_brand.publish.approved_outside", {
          who: approval.outside.who,
          when: formatBrandDate(approval.outside.when, "d MMM"),
          reason: approval.outside.reason,
        })
      : approval.status === "approved"
        ? t("zil_brand.publish.approved_by", {
            who: approval.by ?? "",
            when: approval.at ? formatBrandDate(approval.at, "d MMM, HH:mm") : "",
          })
        : "";
  const asked = "client_changes" in view.flags || "client_undo" in view.flags;
  const missing = approval.status === "waiting" || approval.status === "changed" || asked;
  // something already scheduled has no checks to pass, but what is asked for still says why
  const why: TZilProblem[] =
    problems.length === 0 && (approval.status === "waiting" || approval.status === "changed")
      ? [
          {
            code: approval.status === "changed" ? "changed_since" : "not_approved",
            level: "warn",
            field: "approval",
            network: "",
            data: {},
          },
        ]
      : problems;
  return (
    <div className="flex flex-col gap-2">
      {said && (
        <p className="flex items-center gap-1.5 text-12 text-tertiary">
          <CircleCheck className="size-3.5 flex-shrink-0" />
          {said}
        </p>
      )}
      <Problems
        problems={draft.live ? why.filter((problem) => !(problem.code in view.flags)) : why}
        action={(problem) =>
          problem.code in view.flags && (
            <Button
              variant="secondary"
              size="xs"
              stretch="auto"
              disabled={draft.saving}
              label={t("zil_brand.publications.resolve")}
              onClick={() => void draft.act("unflag", { flag: problem.code })}
            />
          )
        }
      />
      {approval.changes.length > 0 && (
        <ul className="flex flex-col gap-2 rounded-md border border-subtle p-3 text-12">
          {approval.changes.map((change) => (
            <li key={`${change.field}-${change.network}`} className="flex flex-col gap-0.5">
              <span className="font-medium text-primary">
                {t(`zil_brand.publish.field_${change.field}`)}
                {change.network && ` · ${networkName(change.network)}`}
              </span>
              <span className="line-clamp-4 whitespace-pre-line text-tertiary line-through">
                {valueText(change.before)}
              </span>
              <span className="line-clamp-4 whitespace-pre-line text-primary">{valueText(change.after)}</span>
            </li>
          ))}
        </ul>
      )}
      {missing && !vouching && (
        <div className="flex flex-wrap gap-2">
          {approval.status !== "waiting" && !draft.live && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              disabled={draft.saving}
              label={t("zil_brand.publish.ask_again")}
              onClick={() => void draft.act("ask_client")}
            />
          )}
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("zil_brand.publish.vouch")}
            onClick={() => setVouching(true)}
          />
        </div>
      )}
      {missing && vouching && (
        <div className="flex flex-wrap items-center gap-2">
          <InputGroup size="md">
            <Input
              size="md"
              value={who}
              maxLength={255}
              placeholder={t("zil_brand.publish.vouch_who")}
              aria-label={t("zil_brand.publish.vouch_who")}
              onChange={(event) => setWho(event.target.value)}
            />
          </InputGroup>
          <InputGroup size="md">
            <Input
              size="md"
              value={reason}
              maxLength={255}
              placeholder={t("zil_brand.publish.vouch_reason")}
              aria-label={t("zil_brand.publish.vouch_reason")}
              onChange={(event) => setReason(event.target.value)}
            />
          </InputGroup>
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={!who.trim() || !reason.trim() || draft.saving}
            label={t("save")}
            onClick={() =>
              void draft
                .save({ outside: { who: who.trim(), reason: reason.trim() } })
                .then(() => setVouching(false))
                .catch(() => undefined)
            }
          />
        </div>
      )}
    </div>
  );
}

/** The files that go out, in order: taken out, put back, moved up or uploaded. */
function Files({ draft, view }: { draft: TZilSheetDraft; view: TZilSheetView }) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const keys = view.files.map((file) => file.key);
  const left = view.item_files.filter((file) => !keys.includes(file.key) && file.key !== view.cover.file?.key);
  const set = (next: string[]) => draft.change({ files: next });
  const row = (file: TZilSheetFile, index: number) => (
    <li key={file.key} className="flex items-center gap-2 border-b border-subtle px-3 py-1.5 last:border-b-0">
      <span className="w-4 flex-shrink-0 text-12 text-tertiary tabular-nums">{index + 1}</span>
      <span className="min-w-0 flex-1 truncate text-12 text-primary" title={file.name}>
        {file.name}
      </span>
      {index > 0 && (
        <IconButton
          variant="ghost"
          size="xs"
          icon={<ArrowUp className="size-3.5" />}
          aria-label={t("zil_brand.publish.file_up", { name: file.name })}
          onClick={() => set([...keys.slice(0, index - 1), file.key, keys[index - 1], ...keys.slice(index + 1)])}
        />
      )}
      <IconButton
        variant="ghost"
        size="xs"
        icon={<X className="size-3.5" />}
        aria-label={t("zil_brand.publish.file_out", { name: file.name })}
        onClick={() => set(keys.filter((key) => key !== file.key))}
      />
    </li>
  );
  return (
    <>
      {view.files.length > 0 && <ul className="rounded-md border border-subtle">{view.files.map(row)}</ul>}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          disabled={draft.uploading}
          label={t(
            draft.uploading
              ? "zil_brand.publish.uploading"
              : view.kind === "REEL" && view.files.length > 0
                ? "zil_brand.publish.replace_video"
                : "zil_brand.publish.add_file"
          )}
          onClick={() => input.current?.click()}
        />
        {left.map((file) => (
          <Button
            key={file.key}
            variant="secondary"
            size="sm"
            stretch="auto"
            icon={<Plus className="size-3.5" />}
            label={file.name}
            onClick={() => set([...keys, file.key])}
          />
        ))}
        <input
          ref={input}
          type="file"
          accept={view.kind === "REEL" ? "video/mp4,video/quicktime" : "image/*,video/mp4,video/quicktime"}
          className="hidden"
          onChange={async (event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            const added = file && (await draft.upload(file));
            if (added) set(view.kind === "REEL" ? [added.key] : [...keys, added.key]);
          }}
        />
      </div>
    </>
  );
}

type Props = { draft: TZilSheetDraft; view: TZilSheetView };

/** Everything of a post that can be looked at and corrected, with each problem next to what it is about. */
export function SheetEditor({ draft, view }: Props) {
  const { t } = useTranslation();
  const id = useId();
  const [shown, setShown] = useState("");
  const [people, setPeople] = useState<string | null>(null);
  const network = view.networks.includes(shown) ? shown : (view.networks[0] ?? "");
  const own = view.texts[network];
  const videos = view.files.filter(isVideo);
  const picksCover =
    !view.by_hand &&
    view.kind !== "STORY" &&
    videos.length === 1 &&
    !videos[0].broken &&
    (view.kind === "REEL" || view.files.length === 1);

  // a save of something scheduled that was refused says why where the change is
  const problems = draft.refused.length > 0 ? draft.refused : view.problems;
  const of = (...fields: string[]) => problems.filter((problem) => fields.includes(problem.field));
  const rest = problems.filter((problem) => ![...KNOWN_FIELDS, ...MORE_FIELDS, "video_title"].includes(problem.field));
  const more = view.first_comment || view.collaborators.length > 0 || view.by_hand || of(...MORE_FIELDS).length > 0;

  const quick = (label: string, onClick: () => void) => (
    <Button variant="secondary" size="xs" stretch="auto" disabled={draft.saving} label={label} onClick={onClick} />
  );
  const act = (problem: TZilProblem) => {
    if (problem.code === "repeated" && problem.level === "block")
      return quick(t("zil_brand.publish.repeat_ok"), () => void draft.save({ repeat: true }).catch(() => undefined));
    if (problem.code === "text_unsure")
      return quick(t("zil_brand.publish.text_ok"), () => draft.change({ text: view.text }));
    const follow = FOLLOW[problem.code];
    if (follow && !draft.live)
      return quick(t("zil_brand.publish.follow"), () => void draft.save({ follow }).catch(() => undefined));
    return null;
  };
  const writeText = (text: string) =>
    draft.change(own === undefined ? { text } : { texts: { ...view.texts, [network]: text } }, true);

  return (
    <div className="grid gap-6 md:grid-cols-[260px_1fr]">
      <PostPreview view={view} network={network} onNetwork={setShown} mediaUrl={draft.mediaUrl} />

      <div className="flex min-w-0 flex-col gap-4">
        {view.note && (
          <p className="rounded-md border border-subtle p-3 text-12 whitespace-pre-line text-secondary">{view.note}</p>
        )}
        <Problems problems={rest} />

        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-3">
            <label className="flex flex-col gap-1">
              <Label>{t("zil_brand.publish.field_date")}</Label>
              <InputGroup size="md">
                <Input
                  size="md"
                  type="date"
                  value={view.date ?? ""}
                  onChange={(event) => draft.change({ date: event.target.value || null }, true)}
                />
              </InputGroup>
            </label>
            <label className="flex flex-col gap-1">
              <Label>{t("zil_brand.publish.field_time")}</Label>
              <InputGroup size="md">
                <Input
                  size="md"
                  type="time"
                  value={view.time ?? ""}
                  onChange={(event) => draft.change({ time: event.target.value || null }, true)}
                />
              </InputGroup>
            </label>
          </div>
          <Problems problems={of("date", "time")} />
        </div>

        <div className="flex flex-col gap-2">
          <Label>{t("zil_brand.publish.field_networks")}</Label>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            {NETWORKS.filter((name) => view.account?.handles[name] || view.networks.includes(name)).map((name) => (
              <label
                key={name}
                htmlFor={`${id}-${name}`}
                className="flex cursor-pointer items-center gap-2 text-13 text-primary"
              >
                <Checkbox
                  id={`${id}-${name}`}
                  checked={view.networks.includes(name)}
                  // taking the only one out of something scheduled is cancelling it, which has its own button
                  disabled={draft.live && view.networks.length === 1 && view.networks.includes(name)}
                  onCheckedChange={(on) =>
                    draft.change({
                      networks: on ? [...view.networks, name] : view.networks.filter((other) => other !== name),
                    })
                  }
                />
                {networkName(name)}
              </label>
            ))}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {KINDS.map((kind) => (
              <Button
                key={kind}
                variant={view.kind === kind ? "primary" : "secondary"}
                size="xs"
                stretch="auto"
                aria-pressed={view.kind === kind}
                label={t(
                  kind === "CAROUSEL"
                    ? "zil_brand.publish.kind_carousel"
                    : `zil_brand.publications.kind_${kind.toLowerCase()}`
                )}
                onClick={() => draft.change({ kind })}
              />
            ))}
          </div>
          <Problems problems={of("networks", "kind")} />
        </div>

        {view.kind !== "STORY" && (
          <div className="flex flex-col gap-2">
            <Label>
              {own === undefined
                ? t("zil_brand.publish.field_text")
                : t("zil_brand.publish.text_own", { network: networkName(network) })}
            </Label>
            <div className="flex w-full rounded-md border border-subtle">
              <TextArea
                size="md"
                surface="field"
                rows={7}
                aria-label={t("zil_brand.publish.field_text")}
                value={own ?? view.text}
                onChange={(event) => writeText(event.target.value)}
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 text-12 text-tertiary">
              {view.networks.length > 1 ? (
                own === undefined ? (
                  quick(t("zil_brand.publish.text_split", { network: networkName(network) }), () =>
                    draft.change({ texts: { ...view.texts, [network]: view.text } })
                  )
                ) : (
                  quick(t("zil_brand.publish.text_join"), () => draft.change({ texts: omit(view.texts, network) }))
                )
              ) : (
                <span />
              )}
              <span className="tabular-nums">{(own ?? view.text).length}</span>
            </div>
            <Problems problems={of("text")} action={act} />
            {view.source.before && view.source.before.trim() !== view.text.trim() && (
              <details className="text-12 text-tertiary">
                <summary className="cursor-pointer">{t("zil_brand.publish.text_before")}</summary>
                <p className="mt-1 rounded-md border border-subtle p-3 whitespace-pre-line">{view.source.before}</p>
              </details>
            )}
          </div>
        )}

        <div className="flex flex-col gap-2">
          <Label>{t("zil_brand.publish.field_files")}</Label>
          <Files draft={draft} view={view} />
          <Problems problems={of("files")} action={act} />
        </div>

        {picksCover && (
          <div className="flex flex-col gap-2">
            <Label>{t("zil_brand.publish.field_cover")}</Label>
            <CoverPicker
              key={videos[0].key}
              videoUrl={draft.mediaUrl(videos[0].key)}
              cover={view.cover}
              preview={view.cover_preview}
              images={view.item_files.filter((file) => file.type.startsWith("image/") && !file.broken)}
              withTikTok={view.networks.includes("tiktok")}
              mediaUrl={draft.mediaUrl}
              busy={draft.saving || draft.uploading}
              onChange={(cover, preview) => draft.change({ cover, cover_preview: preview })}
              onUpload={draft.upload}
            />
            <Problems problems={of("cover")} />
          </div>
        )}

        {view.networks.includes("youtube") && (
          <label className="flex flex-col gap-1">
            <Label>{t("zil_brand.publish.field_video_title")}</Label>
            <InputGroup size="md">
              <Input
                size="md"
                value={view.video_title}
                maxLength={100}
                onChange={(event) => draft.change({ video_title: event.target.value }, true)}
              />
            </InputGroup>
            <Problems problems={of("video_title")} />
          </label>
        )}

        <details open={!!more} className="flex flex-col gap-3">
          <summary className="cursor-pointer text-13 text-tertiary">{t("zil_brand.publish.more")}</summary>
          <div className="mt-3 flex flex-col gap-3">
            {view.kind !== "STORY" && (
              <>
                <label className="flex flex-col gap-1">
                  <Label>{t("zil_brand.publish.field_first_comment")}</Label>
                  <InputGroup size="md">
                    <Input
                      size="md"
                      value={view.first_comment}
                      onChange={(event) => draft.change({ first_comment: event.target.value }, true)}
                    />
                  </InputGroup>
                </label>
                <label className="flex flex-col gap-1">
                  <Label>{t("zil_brand.publish.field_collaborators")}</Label>
                  <InputGroup size="md">
                    <Input
                      size="md"
                      placeholder="@"
                      value={people ?? view.collaborators.map((name) => `@${name}`).join(" ")}
                      onChange={(event) => setPeople(event.target.value)}
                      onBlur={() => {
                        if (people === null) return;
                        draft.change({
                          collaborators: people
                            .split(/[\s,]+/)
                            .map((name) => name.replace(/^@/, ""))
                            .filter(Boolean),
                        });
                        setPeople(null);
                      }}
                    />
                  </InputGroup>
                </label>
              </>
            )}
            <Problems problems={of(...MORE_FIELDS)} />
            {!draft.live && (
              <label htmlFor={`${id}-hand`} className="flex cursor-pointer items-center gap-2 text-13 text-primary">
                <Checkbox
                  id={`${id}-hand`}
                  checked={view.by_hand}
                  onCheckedChange={(on) => draft.change({ by_hand: on === true })}
                />
                {t("zil_brand.publish.by_hand")}
              </label>
            )}
            {view.by_hand && (
              <InputGroup size="md">
                <Input
                  size="md"
                  maxLength={255}
                  value={view.by_hand_note}
                  placeholder={t("zil_brand.publish.by_hand_note")}
                  aria-label={t("zil_brand.publish.by_hand_note")}
                  onChange={(event) => draft.change({ by_hand_note: event.target.value }, true)}
                />
              </InputGroup>
            )}
          </div>
        </details>

        <Approval draft={draft} view={view} problems={of("approval")} />
      </div>
    </div>
  );
}
