/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import { observer } from "mobx-react";
import { Navigate } from "react-router";
// plane imports
import { PROFILE_SETTINGS_TABS } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { TProfileSettingsTabs } from "@plane/types";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import { PageHead } from "@/components/core/page-title";
import { ProfileSettingsContent } from "@/components/settings/profile/content";
import { ProfileSettingsSidebarRoot } from "@/components/settings/profile/sidebar";
// hooks
import { useUser, useUserSettings } from "@/hooks/store/user";
import { useAppRouter } from "@/hooks/use-app-router";
// local imports
import type { Route } from "../+types/layout";

// Identity and credentials are owned by Zil Workspace (SSO), so these tabs are
// disabled in Ops: users must not edit their own name/email or manage passwords
// here. Requests for them bounce back to the workspace.
const REDIRECTED_PROFILE_TABS = new Set<string>(["general", "security"]);

function ProfileSettingsPage(props: Route.ComponentProps) {
  const { profileTabId } = props.params;
  // router
  const router = useAppRouter();
  // store hooks
  const { data: currentUser } = useUser();
  const { data: userSettings } = useUserSettings();
  // translation
  const { t } = useTranslation();
  // derived values
  const isAValidTab = PROFILE_SETTINGS_TABS.includes(profileTabId as TProfileSettingsTabs);
  const isRedirectedTab = REDIRECTED_PROFILE_TABS.has(profileTabId);

  // Bounce disabled identity/security tabs to the user's workspace.
  useEffect(() => {
    if (!isRedirectedTab) return;
    const slug = userSettings?.workspace?.last_workspace_slug || userSettings?.workspace?.fallback_workspace_slug;
    router.push(slug ? `/${slug}` : "/");
  }, [isRedirectedTab, userSettings, router]);

  // one that is gone: older emails link to the one that chose what arrived by email
  if (!isAValidTab) return <Navigate to="/settings/profile/preferences/" replace />;

  if (!currentUser || isRedirectedTab)
    return (
      <div className="grid size-full place-items-center px-4">
        <LogoSpinner />
      </div>
    );

  return (
    <>
      <PageHead title={`${t("profile.label")} - ${t("general_settings")}`} />
      <div className="relative size-full">
        <div className="flex size-full">
          <ProfileSettingsSidebarRoot
            activeTab={profileTabId as TProfileSettingsTabs}
            className="w-[250px]"
            updateActiveTab={(tab) => router.push(`/settings/profile/${tab}`)}
          />
          <ProfileSettingsContent
            activeTab={profileTabId as TProfileSettingsTabs}
            className="mx-auto w-fit max-w-225 grow px-page-x py-20"
          />
        </div>
      </div>
    </>
  );
}

export default observer(ProfileSettingsPage);
