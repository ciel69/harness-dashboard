// Owner test for item 22's «Правила» half on `/api/live` (live-dashboard task
// 12): the page is assembled from three blocks - `rules.list`,
// `overview.violations` and `review.list` - so its data is fed as block frames,
// never as a snapshot (requirement 7.2). The cases:
//
//   * the golden registry, fed as the three blocks, renders the same rows, the
//     same verdicts and the same head line the `frontend-vue` page rendered;
//   * a missing `review.list` leaves the decisions at their empty state (dashes,
//     "no review yet") and the page stays up (requirement 7.6);
//   * a missing `overview.violations` drops the ledger count and nothing else;
//   * an empty `rules.list` shows the empty registry sentence and no table;
//   * before/after still comes from the newest review, and a reverted row still
//     carries the revoke command the owner runs.
//
// The dictionary is registered the way the app's single loader registers it:
// the legacy tables read from disk (a page test may not import `app/`, the
// layer above it) folded with this slice's own catalogues, so every sentence
// the page renders here is the one the runtime shows.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { useAppState } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";
import type { LiveFrame } from "@/shared/api";

import golden from "@golden/state.json";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";
import RulesPage from "./RulesPage.vue";

/** The legacy dictionary, read as data: `app/` sits above a page and may not be imported. */
function legacyTable(locale: "en" | "ru"): Record<string, string> {
  const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
  return JSON.parse(fs.readFileSync(path.join(webSrc, "shared", "i18n", `legacy.${locale}.json`), "utf8"));
}

registerMessages("en", { ...legacyTable("en"), ...pageEn });
registerMessages("ru", { ...legacyTable("ru"), ...pageRu });

/** A block payload as a record. */
type Board = Record<string, unknown>;
/** One `block` frame, as the socket delivers it. */
type Frame = Extract<LiveFrame, { type: "block" }>;

/** The golden board, parsed once: 200 KB of JSON is data here, not a literal type. */
const goldenBoard = golden as unknown as Board;
const goldenSummary = (goldenBoard["summary"] ?? {}) as Board;

const AT = "2026-11-20T12:00:00Z";

/** The three block payloads the registry's table cuts out of the golden board. */
const RULES: Board = { rules: goldenBoard["rules"] };
const VIOLATIONS: Board = { summary: { violations: goldenSummary["violations"] } };
const REVIEWS: Board = { reviews: goldenBoard["reviews"] };

/** One live block frame. */
function frame(block: string, data: Board): Frame {
  return { type: "block", block, revision: 1, at: AT, data };
}

/** The mounted wrappers `afterEach` unmounts, so no timer outlives a test. */
const mounted: VueWrapper[] = [];

/** Mounts the page over a store seeded with block frames, as the shell seeds it. */
function mountRules(frames: Frame[]): VueWrapper {
  const pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  for (const one of frames) board.applyBlock(one);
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

describe("the golden registry, from block frames", () => {
  it("renders three rules with ledger counts, verdicts from the last review, and the head line", () => {
    const wrapper = mountRules([
      frame("rules.list", RULES),
      frame("overview.violations", VIOLATIONS),
      frame("review.list", REVIEWS),
    ]);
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

describe("a block that has not arrived", () => {
  it("keeps the page and the rows up without `review.list`, its columns at the empty state", () => {
    const wrapper = mountRules([frame("rules.list", RULES), frame("overview.violations", VIOLATIONS)]);

    expect(wrapper.findAll("tbody tr")).toHaveLength(3);
    expect(wrapper.find(".rules-count").text()).toBe(
      "3 rules · 2 active · 1 legacy · no review yet",
    );
    // No decision is a dash on both sides, never a zero the review never wrote.
    expect(wrapper.find('[data-rule="work-limit"]').text()).toContain("— → —");
    // The verdict falls back to the rule's own status, and the ledger count
    // still answers for itself.
    expect(wrapper.find('[data-rule="work-limit"]').findAll(".chip").map((c) => c.text())).toEqual([
      "active",
      "gathering",
    ]);
    expect(wrapper.find('[data-rule="work-limit"]').text()).toContain("1 in ledger");
    expect(wrapper.find(".chip-red").exists()).toBe(false);
  });

  it("drops only the ledger count without `overview.violations`, the decisions stand", () => {
    const wrapper = mountRules([frame("rules.list", RULES), frame("review.list", REVIEWS)]);

    expect(wrapper.findAll("tbody tr")).toHaveLength(3);
    expect(wrapper.text()).not.toContain("in ledger");
    expect(wrapper.text()).not.toContain("n/a from ledger");
    expect(wrapper.find('[data-rule="work-limit"]').findAll(".chip").map((c) => c.text())).toEqual([
      "active",
      "keep",
    ]);
  });
});

describe("the negatives", () => {
  it("renders the empty registry sentence and no table, over an empty rules.list", () => {
    const wrapper = mountRules([frame("rules.list", { rules: [] })]);
    expect(wrapper.text()).toContain("The rule registry is empty.");
    expect(wrapper.find(".rules-count").text()).toContain("no review yet");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("renders nothing at all until `rules.list` arrives", () => {
    const wrapper = mountRules([frame("review.list", REVIEWS)]);
    expect(wrapper.find("section.panel").exists()).toBe(false);
  });

  it("takes before/after from the newest review and shows the revoke command on a reverted row", () => {
    const wrapper = mountRules([
      frame("rules.list", {
        rules: [{ id: "probe", status: "reverted", metric: "violations:probe", costPerTaskMin: 0.5 }],
      }),
      frame("review.list", {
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
      }),
    ]);
    const row = wrapper.find('[data-rule="probe"]');
    expect(row.classes()).toContain("row-revert");
    expect(row.findAll(".chip").map((c) => c.text())).toEqual(["reverted", "revert"]);
    expect(row.text()).toContain("7 → 0");
    expect(row.text()).toContain("n=0");
    expect(row.text()).toContain("the probe failed");
    // Money keeps the third digit below one and a no-break space before the
    // unit: 0.5 is `0,500 ₽`, never `0,50 ₽` with a space the line can split.
    expect(row.text()).toContain("0,500\u00a0₽");
    expect(row.text()).toContain("harness-review.ps1 -Revoke probe -Apply");
  });
});

describe("the counters go through the shared formatter", () => {
  it("groups a four-digit decision counter", () => {
    // `decide[].before/after/tasks_after` are JSON numbers in the artefact, so a
    // four-digit counter groups from the fourth digit with the formatter's
    // no-break separator: `10 154`, never `10154` (R1.1, D-6).
    const wrapper = mountRules([
      frame("rules.list", {
        rules: [{ id: "probe", status: "active", metric: "violations:probe" }],
      }),
      frame("review.list", {
        reviews: [
          {
            date: "2026-11-18",
            decide: [{ id: "probe", verdict: "keep", before: 10154, after: 3, tasks_after: 52543 }],
          },
        ],
      }),
    ]);
    const row = wrapper.find('[data-rule="probe"]');
    expect(row.text()).toContain("10\u00a0154 → 3");
    expect(row.text()).toContain("n=52\u00a0543");
  });

  it("prints a decision count that is not a number as it came, never as the dash", () => {
    // The error table (design.md): a value without a builder's mark that does
    // not parse must reach the reader unchanged - a `—` would hide the answer
    // the report actually recorded. Only `null`/`undefined`/`NaN` print the dash.
    const wrapper = mountRules([
      frame("rules.list", {
        rules: [{ id: "probe", status: "active", metric: "violations:probe" }],
      }),
      frame("review.list", {
        reviews: [
          {
            date: "2026-11-18",
            decide: [{ id: "probe", verdict: "keep", before: "n/a", after: "n/a", tasks_after: 0, reason: "x" }],
          },
        ],
      }),
    ]);
    const counter = wrapper.find('[data-rule="probe"] td.num');
    expect(counter.text()).toContain("n/a → n/a");
    expect(counter.text()).not.toContain("\u2014");
  });

  it("groups the registry count inside its sentence", () => {
    // The head sentence interpolates the formatter's string, so 1 015 rules read
    // grouped in both places the count appears - the total and the by-status
    // breakdown (D-2: formatted **before** `t()`).
    const rules = Array.from({ length: 1015 }, (_, index) => ({
      id: `r${index}`,
      status: "active",
    }));
    const wrapper = mountRules([frame("rules.list", { rules })]);
    expect(wrapper.find(".rules-count").text()).toContain("1\u00a0015 rules");
    expect(wrapper.find(".rules-count").text()).toContain("1\u00a0015 active");
  });
});

describe("the section frame and its failure codes", () => {
  it("marks the registry root as the page's data half", () => {
    const wrapper = mountRules([frame("rules.list", RULES), frame("overview.violations", VIOLATIONS)]);
    const root = wrapper.find("[data-rules-root]");
    expect(root.exists()).toBe(true);
    expect(root.element.tagName).toBe("SECTION");
    expect(root.attributes("data-section")).toBe("data");
    expect(wrapper.findAll("[data-section]")).toHaveLength(1);
  });

  it("shows the failure line inside the registry when its block arrived and then failed", async () => {
    const wrapper = mountRules([frame("rules.list", RULES)]);
    useAppState().applyError({ type: "error", block: "rules.list", code: "collector-failed", message: "boom" });
    await flushPromises();

    const root = wrapper.find("[data-rules-root]");
    expect(root.exists()).toBe(true);
    expect(root.find("[data-block-error]").attributes("data-block-error")).toBe("collector-failed");
  });

  it("draws neither the root nor an error line while `rules.list` has never arrived", async () => {
    const wrapper = mountRules([]);
    useAppState().applyError({ type: "error", block: "rules.list", code: "collector-failed", message: "boom" });
    await flushPromises();

    expect(wrapper.find("[data-rules-root]").exists()).toBe(false);
    expect(wrapper.find("[data-block-error]").exists()).toBe(false);
  });

  it("stays off the page when `rules.list` failed while other blocks arrived", async () => {
    const wrapper = mountRules([frame("review.list", REVIEWS), frame("overview.violations", VIOLATIONS)]);
    useAppState().applyError({ type: "error", block: "rules.list", code: "collector-failed", message: "boom" });
    await flushPromises();

    expect(wrapper.find("[data-rules-root]").exists()).toBe(false);
    expect(wrapper.text()).toBe("");
  });

  it("prints DASH and hangs the code on the ledger cell when that block failed", async () => {
    const wrapper = mountRules([frame("rules.list", RULES), frame("review.list", REVIEWS)]);
    useAppState().applyError({ type: "error", block: "overview.violations", code: "collector-failed", message: "boom" });
    await flushPromises();

    const cell = wrapper.find('[data-rule="work-limit"] .metric-cell');
    expect(cell.text()).toContain("—");
    expect(cell.attributes("data-block-error")).toBe("collector-failed");
    // The absent block never becomes a zero count.
    expect(wrapper.text()).not.toContain("in ledger");
  });
});

describe("the ledger count inside a sentence groups through the shared formatter", () => {
  /** `summary.violations.byRule`, cut down to the three registered rules. */
  function violationsWith(counts: Record<string, number>): Board {
    return {
      summary: {
        violations: {
          byRule: Object.entries(counts).map(([id, count]) => ({
            id,
            count,
            computable: true,
            metric: `violations:${id}`,
          })),
        },
      },
    };
  }

  it("prints a five-digit count as `10 154`, never `10154`", () => {
    const wrapper = mountRules([
      frame("rules.list", RULES),
      frame("overview.violations", violationsWith({ "work-limit": 10154, "first-gate": 0, "no-continue": 1 })),
    ]);

    // `t()` only runs `String()` on a placeholder, so the count has to arrive as
    // the formatter's string: the sentence reads `10 154 in ledger`.
    expect(wrapper.find('[data-rule="work-limit"] .metric-cell').text()).toContain("10\u00a0154 in ledger");
    // A measured zero is still a zero, not the dash that would claim no answer.
    expect(wrapper.find('[data-rule="first-gate"] .metric-cell').text()).toContain("0 in ledger");
    expect(wrapper.find('[data-rule="no-continue"] .metric-cell').text()).toContain("1 in ledger");
  });
});
