// RB-03 runtime resolution check: pins that t("app.title") actually resolves
// in every locale (flat dot-path keys require keySeparator: false).
import i18n from "i18next";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const LOCALES_DIR = new URL("../src/locales", import.meta.url).pathname;
const catalogs = {};
for (const locale of ["en", "fr"]) {
  catalogs[locale] = JSON.parse(readFileSync(join(LOCALES_DIR, `${locale}.json`), "utf8"));
}

let failures = 0;
for (const [locale, messages] of Object.entries(catalogs)) {
  const instance = i18n.createInstance();
  await instance.init({
    lng: locale,
    fallbackLng: "en",
    keySeparator: false,
    resources: { [locale]: { translation: messages } },
  });
  for (const [code, expected] of Object.entries(messages)) {
    const resolved = instance.t(code);
    if (resolved !== expected) {
      console.error(`${locale}: t(${JSON.stringify(code)}) resolved to ${JSON.stringify(resolved)}, expected ${JSON.stringify(expected)}`);
      failures += 1;
    }
  }
}
if (failures > 0) process.exit(1);
console.log("i18n resolve check passed for en, fr");
