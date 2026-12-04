import { test } from "node:test";
import assert from "node:assert/strict";
import { useTranslation } from "./index.ts";

test("t resolves a known message code in English", () => {
  assert.equal(useTranslation("en").t("app.title"), "Petrichor");
});

test("t resolves a known message code in French", () => {
  assert.equal(useTranslation("fr").t("app.title"), "Petrichor");
});
