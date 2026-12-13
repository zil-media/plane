/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { setDefaultOptions, subDays } from "date-fns";
import { enUS } from "date-fns/locale/en-US";
import { es } from "date-fns/locale/es";
import { ja } from "date-fns/locale/ja";
import { afterEach, describe, expect, it } from "vitest";
import {
  calculateTimeAgo,
  formatDateRange,
  formatLocalizedDate,
  getMonthName,
  getWeekdayName,
  localizeDateFormatToken,
  renderFormattedDate,
  renderFormattedDateWithoutYear,
} from "./datetime";

const JAN_12_2027 = new Date(2027, 0, 12, 17, 57);

afterEach(() => setDefaultOptions({ locale: enUS }));

describe("with the English locale", () => {
  it("keeps the tokens and output as they were", () => {
    expect(localizeDateFormatToken("MMM dd, yyyy")).toBe("MMM dd, yyyy");
    expect(renderFormattedDate(JAN_12_2027)).toBe("Jan 12, 2027");
    expect(renderFormattedDate(JAN_12_2027, "MMM d, yyyy h:mma")).toBe("Jan 12, 2027 5:57PM");
    expect(renderFormattedDateWithoutYear(JAN_12_2027)).toBe("Jan 12");
    expect(formatDateRange(new Date(2025, 0, 24), new Date(2025, 0, 28))).toBe("Jan 24 - 28, 2025");
    expect(formatDateRange(new Date(2025, 0, 24), new Date(2025, 1, 6))).toBe("Jan 24 - Feb 06, 2025");
    expect(formatDateRange(new Date(2024, 11, 28), new Date(2025, 0, 4))).toBe("Dec 28, 2024 - Jan 04, 2025");
    expect(calculateTimeAgo(subDays(new Date(), 2))).toBe("2 days ago");
    expect(getMonthName(0)).toBe("January");
    expect(getMonthName(11, true)).toBe("Dec");
    expect(getWeekdayName(0)).toBe("Sunday");
    expect(getWeekdayName(6, true)).toBe("Sat");
  });
});

describe("with the Spanish locale", () => {
  it("writes the day before the month", () => {
    setDefaultOptions({ locale: es });
    expect(localizeDateFormatToken("MMM dd, yyyy")).toBe("dd MMM yyyy");
    expect(localizeDateFormatToken("MMM d, yyyy h:mma")).toBe("d MMM yyyy HH:mm");
    expect(localizeDateFormatToken("hh:mm a")).toBe("HH:mm");
    expect(localizeDateFormatToken("MMM dd")).toBe("dd MMM");
    expect(localizeDateFormatToken("MMM, yyyy")).toBe("MMM yyyy");
    expect(localizeDateFormatToken("MMM")).toBe("MMM");
    expect(localizeDateFormatToken("yyyy-MM-dd")).toBe("yyyy-MM-dd");
    expect(renderFormattedDate(JAN_12_2027)).toBe("12 ene 2027");
    expect(renderFormattedDateWithoutYear(JAN_12_2027)).toBe("12 ene");
    expect(formatLocalizedDate(JAN_12_2027, "EEEE, MMM d")).toBe("martes, 12 ene");
  });

  it("translates relative times and names", () => {
    setDefaultOptions({ locale: es });
    expect(calculateTimeAgo(subDays(new Date(), 2))).toBe("hace 2 días");
    expect(getMonthName(0)).toBe("Enero");
    expect(getMonthName(11, true)).toBe("Dic");
    expect(getWeekdayName(0)).toBe("Domingo");
  });

  it("merges ranges day first", () => {
    setDefaultOptions({ locale: es });
    expect(formatDateRange(new Date(2025, 0, 24), new Date(2025, 0, 28))).toBe("24 - 28 ene 2025");
    expect(formatDateRange(new Date(2025, 0, 24), new Date(2025, 1, 6))).toBe("24 ene - 06 feb 2025");
    expect(formatDateRange(new Date(2024, 11, 28), new Date(2025, 0, 4))).toBe("28 dic 2024 - 04 ene 2025");
  });

  it("leaves payload dates alone", () => {
    setDefaultOptions({ locale: es });
    expect(formatLocalizedDate(JAN_12_2027, "yyyy-MM-dd")).toBe("2027-01-12");
  });
});

describe("with a month-first locale other than English", () => {
  it("does not reorder the tokens", () => {
    setDefaultOptions({ locale: ja });
    expect(localizeDateFormatToken("MMM dd, yyyy")).toBe("MMM dd, yyyy");
  });
});
