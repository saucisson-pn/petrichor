// RB-03 i18n completeness gate: every t("code") used in web/src must exist
// in every locale catalog, and every catalog key must be used.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const SRC = new URL("../src", import.meta.url).pathname;
const LOCALES_DIR = join(SRC, "locales");

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (full.endsWith(".ts") || full.endsWith(".tsx")) out.push(full);
  }
  return out;
}

const used = new Set();
const pattern = /\bt\(\s*["'`]([a-z0-9]+(?:\.[a-z0-9]+)+)["'`]/gi;
for (const file of walk(SRC)) {
  const text = readFileSync(file, "utf8");
  for (const match of text.matchAll(pattern)) used.add(match[1]);
}

const catalogs = {};
for (const locale of readdirSync(LOCALES_DIR)) {
  if (!locale.endsWith(".json")) continue;
  catalogs[locale] = new Set(Object.keys(JSON.parse(readFileSync(join(LOCALES_DIR, locale), "utf8"))));
}

let failures = 0;
for (const [locale, keys] of Object.entries(catalogs)) {
  for (const code of used) {
    if (!keys.has(code)) {
      console.error(`missing in ${locale}: ${code}`);
      failures += 1;
    }
  }
  for (const key of keys) {
    if (!used.has(key)) {
      console.error(`unused key in ${locale}: ${key}`);
      failures += 1;
    }
  }
}

if (failures > 0) {
  console.error(`i18n check failed: ${failures} problem(s) in ${relative(process.cwd(), LOCALES_DIR)}`);
  process.exit(1);
}
console.log(`i18n check passed: ${used.size} code(s) complete in ${Object.keys(catalogs).join(", ")}`);
