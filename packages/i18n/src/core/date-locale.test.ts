/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { format, formatDistanceToNow, getDefaultOptions, setDefaultOptions, subDays } from "date-fns";
import { enUS } from "date-fns/locale/en-US";
import { afterEach, describe, expect, it } from "vitest";
import { SUPPORTED_LANGUAGES } from "../constants/language";
import { applyDateLocale, getDateLocale } from "./date-locale";

afterEach(() => setDefaultOptions({ locale: enUS }));

describe("applyDateLocale", () => {
  it("makes date-fns format in Spanish", async () => {
    await applyDateLocale("es");
    expect(getDateLocale().code).toBe("es");
    expect(format(new Date(2027, 0, 12), "MMM dd")).toBe("ene 12");
    expect(format(new Date(2027, 0, 12), "EEEE")).toBe("martes");
    expect(formatDistanceToNow(subDays(new Date(), 2), { addSuffix: true })).toBe("hace 2 días");
  });

  it("keeps English output on en", async () => {
    await applyDateLocale("es");
    await applyDateLocale("en");
    expect(format(new Date(2027, 0, 12), "MMM dd, yyyy")).toBe("Jan 12, 2027");
    expect(formatDistanceToNow(subDays(new Date(), 2), { addSuffix: true })).toBe("2 days ago");
  });

  it("falls back to en-US for an unknown language", async () => {
    await applyDateLocale("xx");
    expect(getDefaultOptions().locale?.code).toBe("en-US");
  });

  it.each(SUPPORTED_LANGUAGES.map(({ value }) => value))("resolves a date-fns locale for %s", async (value) => {
    await applyDateLocale(value);
    expect(getDateLocale().code).toBeTruthy();
    if (value !== "en") expect(getDateLocale().code).not.toBe("en-US");
  });
});
