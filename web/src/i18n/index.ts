import en from "./en.json";
import fr from "./fr.json";

// English is the default locale; French is the second locale. Every new
// UI string lands here through the i18n gate with a stable English message
// code, and scripts/check-i18n.mjs fails CI when a locale misses a key.
export type Locale = "en" | "fr";

const MESSAGES: Record<Locale, Record<string, unknown>> = { en, fr };

function lookup(messages: Record<string, unknown>, code: string): string {
  let current: unknown = messages;
  for (const part of code.split(".")) {
    if (typeof current !== "object" || current === null) {
      return code;
    }
    current = (current as Record<string, unknown>)[part];
  }
  return typeof current === "string" ? current : code;
}

export function useTranslation(locale: Locale = "en") {
  return {
    t: (code: string): string => lookup(MESSAGES[locale], code),
  };
}
