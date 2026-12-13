/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { Input } from "@makeplane/propel/components/input";
import { CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import type { TZilClientAccessContact } from "@plane/types";
// services
import { ZilBrandService } from "@/services/zil-brand.service";

const zilBrandService = new ZilBrandService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  isOpen: boolean;
  /** the client's contacts in Zil Workspace not yet invited */
  contacts: TZilClientAccessContact[];
  /** the emails that went out, so the list can show them as "Invitando…" */
  onInvited: (emails: string[]) => void;
  onClose: () => void;
};

/**
 * "Invitar cliente", a copy of the publish modal: the client's contacts in Zil Workspace not yet invited,
 * the team ticks who to invite, or types an email. Zil Workspace creates the invite and Ops sends it.
 */
export function ZilClientInviteModal({ workspaceSlug, projectId, isOpen, contacts, onInvited, onClose }: Props) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [inviting, setInviting] = useState(false);
  const typed = email.trim();
  const count = chosen.size + (typed ? 1 : 0);

  const close = () => {
    setChosen(new Set());
    setEmail("");
    setName("");
    onClose();
  };

  const toggle = (value: string) =>
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(value)) next.delete(value);
      else next.add(value);
      return next;
    });

  const invite = async () => {
    setInviting(true);
    const picked = contacts
      .filter((contact) => chosen.has(contact.email))
      .map((contact) => ({ email: contact.email, name: contact.name ?? undefined }));
    // a typed email that is also ticked goes once
    const typedAgain = picked.some((person) => person.email.toLowerCase() === typed.toLowerCase());
    const people = [...picked, ...(typed && !typedAgain ? [{ email: typed, name: name.trim() || undefined }] : [])];
    const results = await Promise.allSettled(
      people.map((person) => zilBrandService.inviteClient(workspaceSlug, projectId, person))
    );
    const done = people.filter((_, index) => results[index].status === "fulfilled").map((person) => person.email);
    const failed = people.flatMap((person, index) => {
      const result = results[index];
      return result.status === "rejected"
        ? [{ email: person.email, error: (result.reason as { error?: string } | undefined)?.error ?? "" }]
        : [];
    });
    setInviting(false);
    if (done.length > 0) {
      setToast({ type: "success", title: t("zil_brand.client_invite_done", { count: done.length }) });
      onInvited(done);
    }
    failed.forEach((item) =>
      setToast({
        type: "error",
        title: t("toast.error"),
        message: item.error
          ? t("zil_brand.client_invite_failed", { email: item.email, error: item.error })
          : t("zil_brand.client_invite_error"),
      })
    );
    if (failed.length === 0) close();
    else {
      // what went out is done: keep only what failed, to retry
      setChosen(new Set([...chosen].filter((value) => failed.some((item) => item.email === value))));
      if (!failed.some((item) => item.email === typed)) {
        setEmail("");
        setName("");
      }
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent size="md">
        <div className="flex flex-col gap-4 py-5">
          <div className="flex items-center justify-between px-5">
            <h4 className="text-18 font-medium text-primary">{t("zil_brand.client_invite_title")}</h4>
            <button type="button" onClick={close} aria-label={t("close")}>
              <CloseOutline className="h-4 w-4" />
            </button>
          </div>
          <p className="px-5 text-13 text-secondary">{t("zil_brand.client_invite_description")}</p>
          <div className="flex max-h-[50vh] w-full flex-col gap-1 overflow-y-auto px-5">
            {contacts.length === 0 ? (
              <p className="py-3 text-center text-13 text-secondary">{t("zil_brand.client_invite_no_contacts")}</p>
            ) : (
              contacts.map((contact) => (
                <label
                  key={contact.email}
                  htmlFor={`invite-${contact.email}`}
                  className="flex w-full cursor-pointer items-center gap-3 rounded-sm px-3 py-2 text-13 text-secondary hover:bg-surface-2"
                >
                  <Checkbox
                    id={`invite-${contact.email}`}
                    checked={chosen.has(contact.email)}
                    onCheckedChange={() => toggle(contact.email)}
                  />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-primary">{contact.name || contact.email}</span>
                    {contact.name && <span className="truncate text-11 text-tertiary">{contact.email}</span>}
                  </span>
                  <span className="flex-shrink-0 text-11 text-tertiary">
                    {contact.roles.map((role) => t(`zil_brand.client_role_${role}`)).join(" · ")}
                  </span>
                </label>
              ))
            )}
          </div>
          <div className="flex flex-col gap-2 px-5">
            <label htmlFor="invite-email" className="flex flex-col gap-1 text-13 text-secondary">
              {t("zil_brand.client_invite_email")}
              <Input
                id="invite-email"
                type="email"
                size="md"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder={t("zil_brand.client_invite_email_placeholder")}
                disabled={inviting}
              />
            </label>
            <label htmlFor="invite-name" className="flex flex-col gap-1 text-13 text-secondary">
              {t("zil_brand.client_invite_name")}
              <Input
                id="invite-name"
                size="md"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder={t("zil_brand.client_invite_name_placeholder")}
                maxLength={120}
                disabled={inviting}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2 border-t border-subtle px-5 pt-4">
            <Button stretch="auto" variant="secondary" size="sm" onClick={close} label={t("cancel")} />
            <Button
              stretch="auto"
              variant="primary"
              size="sm"
              onClick={() => void invite()}
              disabled={count === 0 || inviting}
              label={t("zil_brand.client_invite_submit", { count })}
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
