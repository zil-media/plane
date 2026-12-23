/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { getComputedDisplayFilters, getComputedDisplayProperties, hasViewDisplayChanges } from "./base";

// what the API stores for a view nobody customized: no calendar, cycle, modules or issue_type keys
const saved = {
  displayFilters: { layout: "list" as const, order_by: "-created_at" as const, sub_issue: true, type: null },
  displayProperties: { key: true, state: true, assignee: true },
};
const onScreen = {
  displayFilters: getComputedDisplayFilters(saved.displayFilters),
  displayProperties: getComputedDisplayProperties(saved.displayProperties),
};

describe("hasViewDisplayChanges", () => {
  it("reports no changes for a view that was just opened", () => {
    expect(hasViewDisplayChanges(onScreen, saved)).toBe(false);
  });

  it("detects a hidden property, and stops once it is saved", () => {
    const current = { ...onScreen, displayProperties: { ...onScreen.displayProperties, key: false } };
    expect(hasViewDisplayChanges(current, saved)).toBe(true);
    expect(hasViewDisplayChanges(current, current)).toBe(false);
  });

  it("detects a display filter change", () => {
    const current = { ...onScreen, displayFilters: { ...onScreen.displayFilters, sub_issue: false } };
    expect(hasViewDisplayChanges(current, saved)).toBe(true);
  });

  it("applies the defaults when the saved view has no display filters", () => {
    const defaults = { layout: "spreadsheet" as const, order_by: "-created_at" as const };
    const current = { ...onScreen, displayFilters: getComputedDisplayFilters({}, defaults) };
    expect(hasViewDisplayChanges(current, { ...saved, displayFilters: {} }, defaults)).toBe(false);
  });
});
