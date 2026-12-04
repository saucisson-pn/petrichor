// i18n completeness gate: every message code of the default locale (en)
// must exist in every other locale, and vice versa. Fails CI on any gap.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const i18nDir = join(here, "..", "src", "i18n");

function flatten(object, prefix, out) {
  for (const [key, value] of Object.entries(object)) {
    const code = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "object" && value !== null) {
      flatten(value, code, out);
    } else {
      out.add(code);
    }
  }
  return out;
}

const locales = ["en", "fr"];
const keysByLocale = new Map();
for (const locale of locales) {
  const messages = JSON.parse(readFileSync(join(i18nDir, `${locale}.json`), "utf8"));
  keysByLocale.set(locale, flatten(messages, "", new Set()));
}

const reference = keysByLocale.get("en");
let failed = false;
for (const locale of locales) {
  const keys = keysByLocale.get(locale);
  for (const code of reference) {
    if (!keys.has(code)) {
      console.error(`i18n: locale ${locale} is missing message code ${code}`);
      failed = true;
    }
  }
  for (const code of keys) {
    if (!reference.has(code)) {
      console.error(`i18n: locale ${locale} has extra message code ${code} absent from en`);
      failed = true;
    }
  }
}
if (failed) {
  process.exit(1);
}
console.log(`i18n: ${locales.length} locales complete (${reference.size} message codes)`);
