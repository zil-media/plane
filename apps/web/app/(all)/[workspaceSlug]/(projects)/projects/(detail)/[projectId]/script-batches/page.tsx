/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane imports
import { useTranslation } from "@plane/i18n";
// components
import { PageHead } from "@/components/core/page-title";
import { ZilScriptsPanel } from "@/components/zil-scripts/scripts-panel";
// hooks
import { useProject } from "@/hooks/store/use-project";

/** The "Guiones" tab of a brand's project: its scripts, written straight in Ops. */
function ProjectScriptsPage() {
  const { workspaceSlug, projectId } = useParams();
  const { t } = useTranslation();
  const { getProjectById } = useProject();
  const project = projectId ? getProjectById(projectId.toString()) : undefined;
  const title = project?.name ? `${project.name} - ${t("sidebar.scripts")}` : undefined;

  if (!workspaceSlug || !projectId) return null;
  return (
    <>
      <PageHead title={title} />
      <div className="relative h-full w-full overflow-hidden">
        {/* each brand its own: what's half done in one never shows in another */}
        <ZilScriptsPanel
          key={projectId.toString()}
          workspaceSlug={workspaceSlug.toString()}
          projectId={projectId.toString()}
        />
      </div>
    </>
  );
}

export default observer(ProjectScriptsPage);
