// i18n extraction and completeness gate: every message code used at a
// t("...") call site in src/ must exist in the default locale (en), every
// locale must cover exactly the en key set, and no key may be unused.
// Fails CI on any gap.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..");
const i18nDir = join(webRoot, "src", "i18n");
const srcDir = join(webRoot, "src");

function flatten({ object, prefix, out }) {
  for (const [key, value] of Object.entries(object)) {
    const code = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "object" && value !== null) {
      flatten({ object: value, prefix: code, out });
    } else {
      out.add(code);
    }
  }
  return out;
}

function collectSourceFiles({ directory, out }) {
  for (const entry of readdirSync(directory)) {
    const full = join(directory, entry);
    if (statSync(full).isDirectory()) {
      collectSourceFiles({ directory: full, out });
    } else if (/\.tsx?$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

const locales = ["en", "fr"];
const keysByLocale = new Map();
for (const locale of locales) {
  const messages = JSON.parse(readFileSync(join(i18nDir, `${locale}.json`), "utf8"));
  keysByLocale.set(locale, flatten({ object: messages, prefix: "", out: new Set() }));
}

const reference = keysByLocale.get("en");
const usedCodes = new Set();
for (const file of collectSourceFiles({ directory: srcDir, out: [] })) {
  const source = readFileSync(file, "utf8");
  for (const match of source.matchAll(/\bt\(\s*"([^"]+)"/g)) {
    usedCodes.add(match[1]);
  }
}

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
for (const code of usedCodes) {
  if (!reference.has(code)) {
    console.error(`i18n: source uses unknown message code ${code}`);
    failed = true;
  }
}
for (const code of reference) {
  if (!usedCodes.has(code)) {
    console.error(`i18n: message code ${code} is defined but never used`);
    failed = true;
  }
}
if (failed) {
  process.exit(1);
}
console.log(
  `i18n: ${locales.length} locales complete, ${reference.size} message codes, ${usedCodes.size} used`,
);
