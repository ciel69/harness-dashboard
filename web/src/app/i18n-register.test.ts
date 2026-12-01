// Owner test for the one registration point (`app/i18n-register.ts`, R12).
//
// Two behaviours, one `it` each:
//
// 1. **The walk finds the dictionary.** A registration that silently matched no
//    file would paint every sentence as its own key, and every assertion about
//    a sentence would pass on an empty union - the worst kind of green.
// 2. **A slice refines the ported table.** `registerMessages` gives the later
//    table precedence, so the loader must register `shared/i18n/legacy.*.json`
//    first and every slice catalogue after it. Sorting by path alone put
//    `shared/` after `pages/` and `widgets/`, and the legacy table overrode the
//    slice instead: measured 01.12.2026, the Tasks page's own
//    `col.claim: "Заявка"` rendered as the legacy «В работе» while the slice's
//    new `col.claimTitle` tooltip was already live - one column, two answers.

import { describe, expect, it } from "vitest";

import { setLanguage, t } from "@/shared/i18n";

import { registerCatalogues } from "./i18n-register";

describe("registerCatalogues", () => {
  it("finds the legacy dictionary and the slice catalogues", () => {
    const files = registerCatalogues();
    expect(files).toContain("../shared/i18n/legacy.ru.json");
    expect(files).toContain("../pages/tasks/i18n/ru.json");
  });

  it("lets a slice refine a legacy sentence, in both languages", () => {
    registerCatalogues();

    setLanguage("ru");
    // The slice's sentence wins over the ported one ...
    expect(t("col.claim")).toBe("Заявка");
    // ... and the keys only the slice carries are there at all.
    expect(t("col.claimTitle")).toContain("метка задачи в tasks.md");

    setLanguage("en");
    expect(t("col.claim")).toBe("Claim");
  });
});
