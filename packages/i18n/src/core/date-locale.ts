/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { setDefaultOptions } from "date-fns";
import { enUS } from "date-fns/locale/en-US";
import type { Locale } from "date-fns";
import type { TLanguage } from "../types";

// One lazy loader per supported language, so a user only downloads the date-fns locale they use.
// Languages without a date-fns locale fall back to en-US.
const DATE_LOCALE_LOADERS: Record<TLanguage, () => Promise<Locale>> = {
  en: () => Promise.resolve(enUS),
  fr: () => import("date-fns/locale/fr").then((m) => m.fr),
  es: () => import("date-fns/locale/es").then((m) => m.es),
  ja: () => import("date-fns/locale/ja").then((m) => m.ja),
  "zh-CN": () => import("date-fns/locale/zh-CN").then((m) => m.zhCN),
  "zh-TW": () => import("date-fns/locale/zh-TW").then((m) => m.zhTW),
  ru: () => import("date-fns/locale/ru").then((m) => m.ru),
  it: () => import("date-fns/locale/it").then((m) => m.it),
  cs: () => import("date-fns/locale/cs").then((m) => m.cs),
  sk: () => import("date-fns/locale/sk").then((m) => m.sk),
  de: () => import("date-fns/locale/de").then((m) => m.de),
  ua: () => import("date-fns/locale/uk").then((m) => m.uk),
  pl: () => import("date-fns/locale/pl").then((m) => m.pl),
  ko: () => import("date-fns/locale/ko").then((m) => m.ko),
  "pt-BR": () => import("date-fns/locale/pt-BR").then((m) => m.ptBR),
  id: () => import("date-fns/locale/id").then((m) => m.id),
  ro: () => import("date-fns/locale/ro").then((m) => m.ro),
  "vi-VN": () => import("date-fns/locale/vi").then((m) => m.vi),
  "tr-TR": () => import("date-fns/locale/tr").then((m) => m.tr),
  "ka-ge": () => import("date-fns/locale/ka").then((m) => m.ka),
  nl: () => import("date-fns/locale/nl").then((m) => m.nl),
  bg: () => import("date-fns/locale/bg").then((m) => m.bg),
};

let currentDateLocale: Locale = enUS;

/** The date-fns locale of the active language, once {@link applyDateLocale} has loaded it. */
export const getDateLocale = (): Locale => currentDateLocale;

/**
 * Loads the date-fns locale for `lng` and makes it the date-fns default, so every `format`,
 * `formatDistance*` and friends in the app (and react-day-picker, via {@link getDateLocale}) speak
 * the user's language. Call before switching the i18n language so the first render already has it.
 */
export async function applyDateLocale(lng: string): Promise<void> {
  const load = DATE_LOCALE_LOADERS[lng as TLanguage];
  let locale: Locale = enUS;
  if (load) {
    try {
      locale = await load();
    } catch (error) {
      console.error(`[i18n] Failed to load the date locale for "${lng}", using en-US.`, error);
    }
  }
  currentDateLocale = locale;
  setDefaultOptions({ locale });
}
