import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import en from "./locales/en.json";
import fr from "./locales/fr.json";

// RB-03: English default, French locale, stable dot-path message codes.
// The completeness gate (web/scripts/i18n-check.mjs, `npm run i18n:check`)
// fails when a code used in the source is missing from a locale.
export const DEFAULT_LOCALE = "en";
export const LOCALES = ["en", "fr"] as const;

export type Locale = (typeof LOCALES)[number];

void i18n.use(initReactI18next).init({
  lng: DEFAULT_LOCALE,
  fallbackLng: DEFAULT_LOCALE,
  resources: {
    en: { translation: en },
    fr: { translation: fr },
  },
  keySeparator: false,
  interpolation: { escapeValue: false },
});

export default i18n;
