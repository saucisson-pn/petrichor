import en from "./en.json" with { type: "json" };
import fr from "./fr.json" with { type: "json" };

// English is the default locale; French is the second locale. Every new
// UI string lands here through the i18n gate with a stable English message
// code; the MessageCode type is derived from en.json, so a typo at a t()
// call site fails typecheck, and scripts/check-i18n.mjs fails CI when a
// locale or a source call site diverges.
export type Locale = "en" | "fr";

/** Recursively flatten a JSON message tree into dotted message codes. */
type MessageCodeOf<T> = {
  [K in keyof T & string]: T[K] extends Record<string, unknown>
    ? `${K}.${MessageCodeOf<T[K]>}`
    : K;
}[keyof T & string];

/** Every valid message code, derived from the default locale. */
export type MessageCode = MessageCodeOf<typeof en>;

const MESSAGES: Record<Locale, Record<string, unknown>> = { en, fr };

function lookup({ messages, code }: { messages: Record<string, unknown>; code: MessageCode }): string {
  let current: unknown = messages;
  for (const part of code.split(".")) {
    if (typeof current !== "object" || current === null) {
      return code;
    }
    current = (current as Record<string, unknown>)[part];
  }
  return typeof current === "string" ? current : code;
}

/** Translation hook: t(code) resolves a message code in the active locale. */
export function useTranslation(locale: Locale = "en") {
  return {
    t: (code: MessageCode): string => lookup({ messages: MESSAGES[locale], code }),
  };
}
