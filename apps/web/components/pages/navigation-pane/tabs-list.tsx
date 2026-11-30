/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { Tab, TabsList } from "@makeplane/propel/components/tabs";
import { useTranslation } from "@plane/i18n";
// plane web components
import { ORDERED_PAGE_NAVIGATION_TABS_LIST } from "@/components/pages/navigation-pane/tab-panels";
import type { TPageNavigationPaneTab } from "@/components/pages/navigation-pane/tab-panels";

type Props = {
  /** tabs this page doesn't have (the client conversation outside the "Cliente" folder) */
  hiddenTabs?: TPageNavigationPaneTab[];
};

export function PageNavigationPaneTabsList({ hiddenTabs = [] }: Props) {
  // translation
  const { t } = useTranslation();

  return (
    <div className="w-full px-3.5">
      <TabsList>
        {ORDERED_PAGE_NAVIGATION_TABS_LIST.filter((tab) => !hiddenTabs.includes(tab.key)).map((tab) => (
          <Tab key={tab.key} value={tab.key} label={t(tab.i18n_label)} />
        ))}
      </TabsList>
    </div>
  );
}
