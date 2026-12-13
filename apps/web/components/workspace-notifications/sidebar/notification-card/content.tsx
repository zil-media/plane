/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TNotification } from "@plane/types";
import {
  cn,
  convertMinutesToHoursMinutesString,
  renderFormattedDate,
  sanitizeCommentForNotification,
  stripAndTruncateHTML,
} from "@plane/utils";
// components
import { LiteTextEditor } from "@/components/editor/lite-text";
import {
  ADDITIONAL_NOTIFICATION_CONTENT_MAP,
  renderAdditionalAction,
  renderAdditionalValue,
  shouldShowConnector,
} from "../../notification-card/content";

// Types
export type TNotificationFieldData = {
  field: string | undefined;
  newValue: string | undefined;
  oldValue: string | undefined;
  verb: string | undefined;
};

export type TNotificationContentDetails = {
  action?: ReactNode;
  value?: ReactNode;
  /** the value is itself an i18n key (e.g. a priority) */
  translateValue?: boolean;
  showConnector?: boolean;
};

export type TNotificationContentHandler = (data: TNotificationFieldData) => TNotificationContentDetails | null;

export type TNotificationContentMap = {
  [key: string]: TNotificationContentHandler;
};

// Base notification content map for core fields. Action and value texts are i18n keys
// (resolved with t() when rendered), so each person reads the sentence in their language.
const A = (key: string) => `work_item_activity.${key}`;
const PRIORITY_KEYS = new Set(["urgent", "high", "medium", "low", "none"]);
export const BASE_NOTIFICATION_CONTENT_MAP: TNotificationContentMap = {
  duplicate: ({ verb, newValue }) =>
    verb === "created"
      ? { action: A("duplicate_added"), value: newValue || null, showConnector: false }
      : { action: A("not_duplicate"), value: null, showConnector: false },
  assignees: ({ newValue, oldValue }) => ({
    action: newValue !== "" ? A("added_assignee") : A("removed_assignee"),
    value: newValue !== "" ? newValue : oldValue,
    showConnector: false,
  }),
  start_date: ({ newValue }) => ({
    action: newValue !== "" ? A("set_start_date") : A("removed_start_date"),
    value: newValue ? renderFormattedDate(newValue) : null,
    showConnector: false,
  }),
  target_date: ({ newValue }) => ({
    action: newValue !== "" ? A("set_due_date") : A("removed_due_date"),
    value: newValue ? renderFormattedDate(newValue) : null,
    showConnector: false,
  }),
  labels: ({ newValue, oldValue }) => ({
    action: newValue !== "" ? A("added_label") : A("removed_label"),
    value: newValue !== "" ? newValue : oldValue,
    showConnector: false,
  }),
  parent: ({ newValue, oldValue }) => ({
    action: newValue !== "" ? A("set_parent") : A("removed_parent"),
    value: newValue !== "" ? newValue : oldValue,
    showConnector: false,
  }),
  relates_to: ({ newValue, oldValue }) => ({
    action: newValue ? A("relates_added") : A("relates_removed"),
    value: newValue || oldValue || null,
    showConnector: false,
  }),
  blocking: ({ newValue, oldValue }) => ({
    action: newValue ? A("blocking_added") : A("blocking_removed"),
    value: newValue || oldValue || null,
    showConnector: false,
  }),
  blocked_by: ({ newValue, oldValue }) => ({
    action: newValue ? A("blocked_by_added") : A("blocked_by_removed"),
    value: newValue || oldValue || null,
    showConnector: false,
  }),
  comment: ({ newValue }, renderCommentBox?: boolean) => ({
    action: "commented",
    value: renderCommentBox ? null : sanitizeCommentForNotification(newValue),
    showConnector: false,
  }),
  archived_at: ({ newValue }) => ({
    action: newValue === "restore" ? A("restored") : A("archived"),
    value: null,
    showConnector: false,
  }),
  None: () => ({
    action: A("created_and_assigned"),
    value: null,
    showConnector: false,
  }),
  state: ({ newValue }) => ({ action: A("set_state"), value: newValue, showConnector: false }),
  priority: ({ newValue }) => ({
    action: A("set_priority"),
    value: newValue,
    translateValue: !!newValue && PRIORITY_KEYS.has(newValue),
    showConnector: false,
  }),
  name: ({ newValue }) => ({ action: A("set_name"), value: newValue, showConnector: false }),
  estimate_point: ({ newValue }) => ({
    action: newValue ? A("set_estimate") : A("removed_estimate"),
    value: newValue || null,
    showConnector: false,
  }),
  cycles: ({ verb, newValue, oldValue }) => ({
    action: verb === "created" ? A("added_to_cycle") : verb === "updated" ? A("set_cycle") : A("removed_from_cycle"),
    value: newValue || oldValue,
    showConnector: false,
  }),
  modules: ({ verb, newValue, oldValue }) => ({
    action: verb === "created" ? A("added_to_module") : verb === "updated" ? A("set_module") : A("removed_from_module"),
    value: newValue || oldValue,
    showConnector: false,
  }),
  attachment: ({ verb }) => ({
    action: verb === "created" ? A("uploaded_attachment") : A("removed_attachment"),
    value: null,
    showConnector: false,
  }),
  description: ({ newValue }) => ({
    action: A("updated_description"),
    value: stripAndTruncateHTML(newValue || "", 55),
    showConnector: true,
  }),
  estimate_time: ({ newValue, oldValue }) => ({
    value:
      newValue !== ""
        ? convertMinutesToHoursMinutesString(Number(newValue))
        : convertMinutesToHoursMinutesString(Number(oldValue)),
    showConnector: true,
  }),
};

// Helper to get content details from maps
const getNotificationContentDetails = (
  fieldData: TNotificationFieldData,
  renderCommentBox?: boolean
): TNotificationContentDetails | null => {
  const { field } = fieldData;
  if (!field) return null;

  // Check base map first
  const baseHandler = BASE_NOTIFICATION_CONTENT_MAP[field];
  if (baseHandler) {
    // Special case for comment field that needs renderCommentBox
    if (field === "comment") {
      return (baseHandler as (data: TNotificationFieldData, renderCommentBox?: boolean) => TNotificationContentDetails)(
        fieldData,
        renderCommentBox
      );
    }
    return baseHandler(fieldData);
  }

  // Check additional map from plane-web (EE extensions)
  const additionalHandler = ADDITIONAL_NOTIFICATION_CONTENT_MAP[field];
  if (additionalHandler) {
    return additionalHandler(fieldData);
  }

  return null;
};

export function NotificationContent({
  notification,
  workspaceId,
  workspaceSlug,
  projectId,
  renderCommentBox = false,
  isUnread = false,
}: {
  notification: TNotification;
  workspaceId: string;
  workspaceSlug: string;
  projectId: string;
  renderCommentBox?: boolean;
  isUnread?: boolean;
}) {
  const { t } = useTranslation();
  const { data, triggered_by_details: triggeredBy } = notification;
  const emphasisClassName = isUnread ? "font-semibold" : "font-medium";
  const notificationField = data?.issue_activity.field;
  const newValue = data?.issue_activity.new_value;
  const oldValue = data?.issue_activity.old_value;
  const verb = data?.issue_activity.verb;

  const fieldData: TNotificationFieldData = {
    field: notificationField,
    newValue,
    oldValue,
    verb,
  };

  const renderTriggerName = () => (
    <span className={cn("text-primary", emphasisClassName)}>
      {triggeredBy?.is_bot ? triggeredBy.first_name : triggeredBy?.display_name}{" "}
    </span>
  );

  // Get content details from map
  const contentDetails = getNotificationContentDetails(fieldData, renderCommentBox);

  // Render action - use map value if defined, otherwise fall through to default handler
  // Note: undefined = fall through to default, null = explicitly no action text
  const renderAction = (): ReactNode => {
    if (!notificationField) return "";
    // the most frequent one for the team (client and teammate comments), in the person's language
    if (notificationField === "comment") return t("commented");
    // Check if action is explicitly defined in map (including null); map actions are i18n keys
    if (contentDetails && "action" in contentDetails) {
      const { action } = contentDetails;
      return typeof action === "string" ? t(action) : action;
    }
    // Fallback to default action handler for fields not in map or without action defined
    return renderAdditionalAction(notificationField, verb, t);
  };

  // Render value - use map value if defined, otherwise fall through to default handler
  const renderValue = (): ReactNode => {
    // Check if value is explicitly defined in map
    if (contentDetails && "value" in contentDetails) {
      const { value, translateValue } = contentDetails;
      return translateValue && typeof value === "string" ? t(value) : value;
    }
    // Fallback to default value handler for fields not in map or without value defined
    return renderAdditionalValue(notificationField, newValue, oldValue);
  };

  // Determine if connector should be shown - prefer map value, fallback to function
  const showConnector =
    contentDetails?.showConnector !== undefined ? contentDetails.showConnector : shouldShowConnector(notificationField);

  // no space before the closing period when the sentence ends with the action ("removed the start date.")
  const value = renderValue();
  const hasTrailingContent =
    verb !== "deleted" &&
    (showConnector || (value !== null && value !== undefined && value !== "") || notificationField === "comment");

  return (
    <>
      {renderTriggerName()}
      <span className="text-tertiary">
        {renderAction()}
        {hasTrailingContent ? " " : ""}
      </span>
      {verb !== "deleted" && (
        <>
          {showConnector && <span className="text-tertiary">{t("work_item_activity.connector_to")} </span>}
          <span className={cn("text-primary", emphasisClassName)}>{value}</span>
          {notificationField === "comment" && renderCommentBox && (
            <div className="origin-left scale-75">
              <LiteTextEditor
                editable={false}
                id=""
                initialValue={newValue ?? ""}
                workspaceId={workspaceId}
                workspaceSlug={workspaceSlug}
                projectId={projectId}
                displayConfig={{
                  fontSize: "small-font",
                }}
              />
            </div>
          )}
          {"."}
        </>
      )}
    </>
  );
}
