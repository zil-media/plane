/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * PROTOTYPE: hardcoded sample for the community-manager board (cm-board.tsx). Nothing here comes from the API.
 * Throw this file away (or replace `CM_BOARD_SAMPLE` with a fetch) when the real data exists.
 */

export type TCmBoardBrand = {
  /** Made-up id: the row links to /{workspace}/projects/{projectId}/issues, which may 404 locally. */
  projectId: string;
  name: string;
  color: string;
  /** First names of the CMs that handle the brand. */
  cms: string[];
  /** Scripts of the month by state. */
  scripts: { draft: number; withClient: number; changes: number; approved: number };
  /** Posts of the month by state. `missingMedia` are posts already with the client (or ready to send) that still have no video or image. */
  calendar: { unsent: number; waiting: number; changes: number; approved: number; missingMedia: number };
  /** Numbers read from Metricool for the month; null when the brand has no linked Metricool account. */
  metricool: { scheduled: number; published: number; failed: number } | null;
  /** Client comments (portal) nobody on the team has answered yet. */
  unansweredComments: number;
  /** Days since the client last opened the portal; null = never. */
  lastClientVisitDays: number | null;
};

/** Month the sample describes (month is 0-based). Any other month shows the empty state. */
export const CM_BOARD_SAMPLE_MONTH = { year: 2026, month: 11 };

export const CM_BOARD_SAMPLE: TCmBoardBrand[] = [
  {
    projectId: "sample-wendys",
    name: "Wendy's",
    color: "#E2203D",
    cms: ["Milagros", "Ian", "Valentina", "David", "Oriana"],
    scripts: { draft: 0, withClient: 0, changes: 1, approved: 24 },
    calendar: { unsent: 0, waiting: 0, changes: 2, approved: 63, missingMedia: 0 },
    metricool: { scheduled: 25, published: 33, failed: 5 },
    unansweredComments: 3,
    lastClientVisitDays: 1,
  },
  {
    projectId: "sample-merienda",
    name: "Merienda",
    color: "#F2A33A",
    cms: ["Valentina"],
    scripts: { draft: 0, withClient: 2, changes: 0, approved: 10 },
    calendar: { unsent: 0, waiting: 4, changes: 0, approved: 50, missingMedia: 0 },
    metricool: { scheduled: 36, published: 18, failed: 0 },
    unansweredComments: 0,
    lastClientVisitDays: 3,
  },
  {
    projectId: "sample-combustion",
    name: "Combustion",
    color: "#1F2937",
    cms: ["Ian", "David"],
    scripts: { draft: 1, withClient: 0, changes: 0, approved: 8 },
    calendar: { unsent: 0, waiting: 0, changes: 1, approved: 28, missingMedia: 0 },
    metricool: { scheduled: 8, published: 19, failed: 1 },
    unansweredComments: 1,
    lastClientVisitDays: 6,
  },
  {
    projectId: "sample-auraluxe",
    name: "Auraluxe",
    color: "#8B5CF6",
    cms: ["Oriana"],
    scripts: { draft: 0, withClient: 0, changes: 2, approved: 6 },
    calendar: { unsent: 3, waiting: 0, changes: 4, approved: 11, missingMedia: 0 },
    metricool: { scheduled: 4, published: 3, failed: 4 },
    unansweredComments: 2,
    lastClientVisitDays: 12,
  },
  {
    projectId: "sample-milanco",
    name: "Milanco",
    color: "#0EA5E9",
    cms: ["David", "Milagros"],
    scripts: { draft: 2, withClient: 3, changes: 0, approved: 1 },
    calendar: { unsent: 4, waiting: 6, changes: 1, approved: 6, missingMedia: 0 },
    metricool: { scheduled: 2, published: 1, failed: 3 },
    unansweredComments: 0,
    lastClientVisitDays: 2,
  },
  {
    projectId: "sample-misiones-deco",
    name: "Misiones Deco",
    color: "#16A34A",
    cms: ["Milagros"],
    scripts: { draft: 0, withClient: 0, changes: 0, approved: 0 },
    calendar: { unsent: 0, waiting: 16, changes: 0, approved: 0, missingMedia: 5 },
    metricool: { scheduled: 0, published: 0, failed: 0 },
    unansweredComments: 0,
    lastClientVisitDays: 9,
  },
  {
    projectId: "sample-palmyra",
    name: "Palmyra",
    color: "#14B8A6",
    cms: ["Ian"],
    scripts: { draft: 3, withClient: 0, changes: 0, approved: 0 },
    calendar: { unsent: 12, waiting: 0, changes: 0, approved: 0, missingMedia: 0 },
    metricool: { scheduled: 0, published: 0, failed: 0 },
    unansweredComments: 0,
    lastClientVisitDays: 21,
  },
  {
    projectId: "sample-santo",
    name: "Santo",
    color: "#B45309",
    cms: ["Valentina", "Oriana"],
    scripts: { draft: 0, withClient: 1, changes: 0, approved: 7 },
    calendar: { unsent: 0, waiting: 3, changes: 0, approved: 17, missingMedia: 0 },
    metricool: { scheduled: 14, published: 3, failed: 0 },
    unansweredComments: 1,
    lastClientVisitDays: 0,
  },
  {
    projectId: "sample-joyas-esmeralda",
    name: "Joyas Esmeralda Atelier de Alta Joyería y Relojería Argentina",
    color: "#059669",
    cms: ["Milagros", "Ian", "Valentina", "David", "Oriana"],
    scripts: { draft: 1, withClient: 2, changes: 1, approved: 4 },
    calendar: { unsent: 2, waiting: 5, changes: 3, approved: 10, missingMedia: 1 },
    metricool: { scheduled: 6, published: 0, failed: 0 },
    unansweredComments: 4,
    lastClientVisitDays: 5,
  },
  {
    projectId: "sample-habitat",
    name: "Habitat",
    color: "#7C3AED",
    cms: ["David"],
    scripts: { draft: 0, withClient: 0, changes: 0, approved: 9 },
    calendar: { unsent: 0, waiting: 0, changes: 0, approved: 24, missingMedia: 0 },
    metricool: { scheduled: 10, published: 10, failed: 0 },
    unansweredComments: 0,
    lastClientVisitDays: 14,
  },
  {
    projectId: "sample-trendy",
    name: "Trendy",
    color: "#EC4899",
    cms: ["Oriana", "Ian"],
    scripts: { draft: 0, withClient: 0, changes: 1, approved: 5 },
    calendar: { unsent: 0, waiting: 2, changes: 1, approved: 9, missingMedia: 0 },
    metricool: null,
    unansweredComments: 0,
    lastClientVisitDays: null,
  },
];
