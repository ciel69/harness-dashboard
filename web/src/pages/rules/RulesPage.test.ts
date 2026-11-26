// Owner test for item 22's «Правила» half: the registry on the golden board,
// the verdict the newest review handed down, and the negatives - an empty
// registry, and a board with no `summary` at all (Requirement 9.7: absent
// blocks never take the page down).
//
// The dictionary is registered the way the app's single loader registers it:
// the legacy tables read from disk (a page test may not import `app/`, the
// layer above it) folded with this slice's own catalogues, so every sentence
// the page renders here is the one the runtime shows.
//
// `rules[]` is a frozen-shape payload slice, and the page reads it only
// through the store, so no transport is doubled: the board is set on the
// store directly, the way a `loadAll()` answer would have left it.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { useAppState, type StatePayload } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";

import goldenRaw from "@golden/state.json?raw";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";
import RulesPage from "./RulesPage.vue";

/** The golden board, parsed once: 200 KB of JSON is data here, not a literal type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** The legacy dictionary, read as data: `app/` sits above a page and may not be imported. */
function legacyTable(locale: "en" | "ru"): Record<string, string> {
  const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
  return JSON.parse(fs.readFileSync(path.join(webSrc, "shared", "i18n", `legacy.${locale}.json`), "utf8"));
}

registerMessages("en", { ...legacyTable("en"), ...pageEn });
registerMessages("ru", { ...legacyTable("ru"), ...pageRu });

/** The mounted wrappers `afterEach` unmounts, so no timer outlives a test. */
const mounted: VueWrapper[] = [];

/** Mounts the page over one board; the store is set directly, no transport. */
function mountRules(payload: StatePayload): VueWrapper {
  const pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  board.data = payload;
  const wrapper = mount(RulesPage, { global: { plugins: [pinia] } });
  mounted.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  setLanguage("en");
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
});

describe("the golden registry", () => {
  it("renders three rules with ledger counts, verdicts from the last review, and the head line", () => {
    const wrapper = mountRules(golden);
    expect(wrapper.find("h2").text()).toBe("Rule registry");
    expect(wrapper.find(".rules-count").text()).toBe(
      "3 rules · 2 active · 1 legacy · decisions from 2026-11-18",
    );

    const rows = wrapper.findAll("tbody tr");
    expect(rows.map((row) => row.attributes("data-rule"))).toEqual([
      "work-limit",
      "first-gate",
      "no-continue",
    ]);

    // The chips, in column order (status, then verdict): the last review
    // decided `keep` for work-limit; the others read off their own status.
    expect(wrapper.find('[data-rule="work-limit"]').findAll(".chip").map((c) => c.text())).toEqual([
      "active",
      "keep",
    ]);
    expect(wrapper.find('[data-rule="first-gate"]').findAll(".chip").map((c) => c.text())).toEqual([
      "active",
      "gathering",
    ]);
    expect(wrapper.find('[data-rule="no-continue"]').findAll(".chip").map((c) => c.text())).toEqual([
      "legacy",
      "unmeasured",
    ]);

    // The ledger's count behind each metric, in the legacy wording.
    expect(wrapper.find('[data-rule="work-limit"]').text()).toContain("1 in ledger");
    expect(wrapper.find('[data-rule="first-gate"]').text()).toContain("0 in ledger");
    expect(wrapper.find('[data-rule="no-continue"]').text()).toContain("1 in ledger");

    // The golden's costs are null: a bare dash, never a zero with a unit.
    expect(wrapper.text()).not.toContain("₽");

    expect(wrapper.text()).toContain("Before → after comes from the latest review.");
    expect(wrapper.text()).toContain("A revert deletes the marked block in AGENTS.md");
  });
});

describe("the negatives", () => {
  it("renders the empty registry sentence and no table, over a board with no summary", () => {
    const wrapper = mountRules({ rules: [] });
    expect(wrapper.text()).toContain("The rule registry is empty.");
    expect(wrapper.find(".rules-count").text()).toContain("no review yet");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("takes before/after from the newest review and shows the revoke command on a reverted row", () => {
    const payload: StatePayload = {
      rules: [{ id: "probe", status: "reverted", metric: "violations:probe", costPerTaskMin: 0.5 }],
      reviews: [
        {
          date: "2026-11-01",
          decide: [{ id: "probe", verdict: "keep", before: 7, after: 3, tasks_after: 9 }],
        },
        {
          date: "2026-11-18",
          decide: [
            { id: "probe", verdict: "revert", before: 7, after: 0, tasks_after: 0, reason: "the probe failed" },
          ],
        },
      ],
    };
    const wrapper = mountRules(payload);
    const row = wrapper.find('[data-rule="probe"]');
    expect(row.classes()).toContain("row-revert");
    expect(row.findAll(".chip").map((c) => c.text())).toEqual(["reverted", "revert"]);
    expect(row.text()).toContain("7 → 0");
    expect(row.text()).toContain("n=0");
    expect(row.text()).toContain("the probe failed");
    expect(row.text()).toContain("0.50 ₽");
    expect(row.text()).toContain("harness-review.ps1 -Revoke probe -Apply");
  });
});
