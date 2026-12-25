/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { Navigate } from "react-router";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Tabs, TabsList, TabsPanel } from "@makeplane/propel/components/tabs";
// components
import { PageHead } from "@/components/core/page-title";
import { UnderlineTabLink } from "@/components/navigation/underline-tab-link";
import { ZilBrandAssets } from "@/components/zil-brand/brand-assets";
import { ZilBrandHeader } from "@/components/zil-brand/brand-header";
import { ZilBrandKnowledge } from "@/components/zil-brand/brand-knowledge";
import { ZilBrandTeam } from "@/components/zil-brand/brand-team";
import { ZilClientPortalSection } from "@/components/zil-brand/client-portal";
import { useIsBrandTeam } from "@/components/zil-brand/use-brand-page";
// hooks
import { useProject } from "@/hooks/store/use-project";
import type { Route } from "./+types/page";

/** The sub-pages of the "Marca" tab, each with its own address. The project's guests get two of them. */
const BRAND_TABS = [
  { key: "team", label: "zil_brand.team", teamOnly: false, content: ZilBrandTeam },
  { key: "knowledge", label: "zil_brand.knowledge.title", teamOnly: true, content: ZilBrandKnowledge },
  { key: "portal", label: "zil_brand.portal", teamOnly: true, content: ZilClientPortalSection },
  { key: "assets", label: "zil_brand.assets", teamOnly: false, content: ZilBrandAssets },
];

function ProjectBrandPage({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId, tabId } = params;
  const { t } = useTranslation();
  const { getProjectById } = useProject();
  const isTeam = useIsBrandTeam(workspaceSlug, projectId);
  const project = getProjectById(projectId);
  const base = `/${workspaceSlug}/projects/${projectId}/brand`;
  const tabs = BRAND_TABS.filter((tab) => isTeam || !tab.teamOnly);
  const selected = tabs.find((tab) => tab.key === tabId);

  if (!selected) return <Navigate to={`${base}/${tabs[0].key}`} replace />;
  return (
    <>
      <PageHead title={project?.name ? `${project.name} - ${t(selected.label)}` : undefined} />
      <div className="relative h-full w-full overflow-hidden overflow-y-auto">
        <div className="px-6 pt-6 pb-2">
          <ZilBrandHeader workspaceSlug={workspaceSlug} projectId={projectId} />
        </div>
        <Tabs variant="underline" value={selected.key}>
          <div className="sticky top-0 z-10 w-full border-b border-subtle-1 bg-surface-1 px-6 pt-2">
            <TabsList>
              {tabs.map((tab) => (
                <UnderlineTabLink key={tab.key} value={tab.key} label={t(tab.label)} to={`${base}/${tab.key}`} />
              ))}
            </TabsList>
          </div>
          {tabs.map((tab) => (
            <TabsPanel key={tab.key} value={tab.key}>
              <div className="px-6 pt-3 pb-6">
                <tab.content workspaceSlug={workspaceSlug} projectId={projectId} isEditable={isTeam} />
              </div>
            </TabsPanel>
          ))}
        </Tabs>
      </div>
    </>
  );
}

export default observer(ProjectBrandPage);
