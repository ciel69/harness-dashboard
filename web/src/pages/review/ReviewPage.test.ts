// Owner test for item 22's «Ревью» half on `/api/live` (live-dashboard task
// 13): the newest report drawn from the page's block frames, and the
// negatives - no review file yet (the command, the reviews directory), a
// report whose markdown names no next actions (the derived list over
// `rules` / `summary.evals` / `summary.workP90` / `summary.fixShare`), a board
// with neither `rules` nor `summary` (requirement 7.6: absent blocks never take
// the page down), and `evals.runs` absent (the evals branch keeps its quiet
// empty state instead of inventing a live count).
//
// The store is seeded the way the shell seeds it: block frames through
// `applyBoot` - a migrated page's data is block data
// (requirement 7.2). The dictionary is registered the way the app's single
// loader registers it: the legacy tables read from disk (a page test may not
// import `app/`, the layer above it) folded with this slice's own catalogues,
// so every sentence the page renders here is the one the runtime shows.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAppState, type StatePayload } from "@/entities/app-state";
import type { Boot } from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";

import goldenRaw from "@golden/state.json?raw";
import { REVIEW_BLOCKS, route } from "./index";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";
import ReviewPage from "./ReviewPage.vue";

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

/** The stamp every seeded frame carries. */
const AT = "2026-11-20T12:00:00Z";

/** One block as the boot block carries it. */
function frame(revision: number, data: Record<string, unknown>): Boot["blocks"][string] {
  return { revision, at: AT, stale: false, data };
}

/**
 * Seeds the page's blocks from one legacy-shaped payload, the way the shell
 * seeds the store: each block carries exactly the paths its `carries` names
 * (design.md's registry table), so `summary.evals` arrives on `evals.runs` and
 * the two KPI chips on `overview.kpi`. `skip` drops a block - the negative
 * case a test wants to render without.
 */
function seed(payload: StatePayload, skip: readonly string[] = []): void {
  const summary = (payload["summary"] ?? {}) as Record<string, unknown>;
  const blocks: Boot["blocks"] = {
    "meta.shell": frame(1, { sources: payload["sources"] ?? {} }),
    "review.list": frame(2, { reviews: payload["reviews"] ?? [] }),
    "rules.list": frame(3, { rules: payload["rules"] ?? [] }),
    "evals.runs": frame(4, { summary: { evals: summary["evals"] } }),
    "overview.kpi": frame(5, {
      summary: { workP90: summary["workP90"], fixShare: summary["fixShare"] },
    }),
  };
  for (const id of skip) delete blocks[id];
  useAppState().applyBoot({ v: 1, builtAt: AT, stale: false, blocks });
}

/** Mounts the page over freshly seeded block frames; no transport is opened. */
function mountReview(payload: StatePayload, skip: readonly string[] = []): VueWrapper {
  const pinia = createPinia();
  setActivePinia(pinia);
  seed(payload, skip);
  const wrapper = mount(ReviewPage, { global: { plugins: [pinia] } });
  mounted.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  setLanguage("en");
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  vi.useRealTimers();
});

describe("the golden report", () => {
  it("renders the newest review: stats, buckets, and the actions from the markdown", () => {
    const wrapper = mountReview(golden);
    const text = wrapper.text();
    expect(text).toContain("Latest review — 2026-11-18");
    expect(text).toContain("harness-review-2026-11-18.json + harness-review-2026-11-18.md");

    // The golden's history block carries none of the four stat numbers:
    // every stat reads as a dash, never a zero.
    expect(wrapper.findAll(".stat").map((stat) => stat.find(".v").text())).toEqual([
      "—",
      "— min",
      "—%",
      "—",
    ]);

    expect(text).toContain("Review history: 4 tasks, 1 over 30 minutes, 1 continue-after-gate");
    expect(text).toContain("Evals at review time: 1 run(s), 0 row(s). Live now: 1 run(s), 1 row(s).");

    // Propose: the fixture's one proposal, with the count chip.
    expect(wrapper.findAll(".bucket")[0].find(".chip-neutral").text()).toBe("1");
    expect(wrapper.findAll(".bucket")[0].text()).toContain("first-gate");

    // Decide: the one decision with its reason.
    const decision = wrapper.find('[data-decision="work-limit"]');
    expect(decision.text()).toContain("keep");
    expect(decision.text()).toContain("fixture decision");

    expect(text).toContain("Nothing to revert.");
    expect(text).toContain("No eval regressions recorded.");

    // Actions come from the review markdown, and the chip says so.
    expect(text).toContain("Re-check the first-gate threshold against the fixture numbers.");
    expect(text).toContain("Keep the 30-minute work limit.");
    expect(text).toContain("from the review markdown");
    // One review file: the "more files" caption stays silent.
    expect(text).not.toContain("review files present");
  });
});

describe("the negatives", () => {
  it("shows the empty state with the command and the reviews directory", () => {
    const wrapper = mountReview({
      reviews: [],
      sources: {
        reviews: "C:/state/reviews",
        ledger: "C:\\opencode\\state\\harness-ledger.jsonl",
      },
    });
    const text = wrapper.text();
    expect(text).toContain("No review file yet");
    // The script is located the legacy way: two segments up, then scripts/.
    expect(text).toContain("powershell -File C:\\opencode\\scripts\\harness-review.ps1");
    expect(text).toContain("The file lands in C:/state/reviews as JSON plus markdown.");
  });

  it("derives the actions when the markdown names none, and says where they came from", () => {
    const payload: StatePayload = {
      rules: [{ status: "legacy" }, { status: "proposed" }],
      summary: {
        evals: { runs: 0 },
        workP90: { status: "red", value: 45.2 },
        fixShare: { status: "red", value: 12 },
      },
      reviews: [
        { date: "2026-11-01", file: "old.json" },
        {
          date: "2026-11-18",
          file: "new.json",
          history: { merged: 9, workP90: 25, fixShare: 4, violations: 2 },
          parsed: {},
        },
      ],
    };
    const wrapper = mountReview(payload);
    const text = wrapper.text();

    // The report's own history numbers, printed as the legacy cards did.
    expect(wrapper.findAll(".stat").map((stat) => stat.find(".v").text())).toEqual([
      "9",
      "25 min",
      "4%",
      "2",
    ]);

    expect(text).toContain("derived from the registry and the ledger");
    const items = wrapper.findAll(".bucket ol li");
    expect(items.map((item) => item.text())).toEqual([
      "1 legacy rule(s) are in force without a probe: set watch_from and evidence, or demote them to memory.",
      "1 proposed rule(s) await a lab probe and an adoption date.",
      "No rule is active yet. One rule per cycle: fix its thresholds in the registry before the probe.",
      "No eval baseline. Record one lab run with -Live -Record, then prove the check with -Control.",
      "Work p90 is 45,2 min against a 30 min limit: split the next task before dispatch instead of extending the box.",
      "Fix-round share is 12,0% against a 10% limit: the brief or the contract is incomplete, not the worker.",
    ]);
    // Two review files: the caption names the count and the newest date.
    expect(text).toContain("2 review files present; this is the newest (2026-11-18).");
  });

  it("renders a report with neither rules nor summary, taking the actions from the markdown", () => {
    const payload: StatePayload = {
      reviews: [
        {
          date: "2026-11-18",
          file: "r.json",
          parsed: { nextActions: ["Read the fixture numbers by hand."] },
          history: {},
          propose: [],
          decide: [],
          revert: [],
          regressions: [],
        },
      ],
    };
    const wrapper = mountReview(payload, ["rules.list", "evals.runs", "overview.kpi"]);
    const text = wrapper.text();
    expect(text).toContain("Read the fixture numbers by hand.");
    expect(text).toContain("from the review markdown");
    // Every bucket holds its "nothing" sentence rather than throwing.
    expect(text).toContain("Nothing uncovered");
    expect(text).toContain("No decisions in this review.");
    expect(text).toContain("Nothing to revert.");
    expect(text).toContain("No eval regressions recorded.");
  });

  it("keeps the evals branch empty when `evals.runs` never arrived", () => {
    // The review's own counters still print; the live half reads zero rather
    // than a number no block delivered (requirement 5.9).
    const wrapper = mountReview(golden, ["evals.runs"]);
    expect(wrapper.text()).toContain(
      "Evals at review time: 1 run(s), 0 row(s). Live now: 0 run(s), 0 row(s).",
    );
  });
});

describe("the route declaration", () => {
  it("declares the four blocks the page reads and nothing else", () => {
    expect(route.blocks).toEqual(["review.list", "rules.list", "evals.runs", "overview.kpi"]);
    expect(route.blocks).toEqual([...REVIEW_BLOCKS]);
  });
});

describe("the report's age (R13.4)", () => {
  /** The report the age test draws; `date` omitted means the undated file. */
  function reportOf(date?: string): StatePayload {
    return { reviews: [{ ...(date === undefined ? {} : { date }), file: "r.json" }] };
  }

  it("marks a report older than a week, in whole UTC days", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T00:00:00Z"));
    const wrapper = mountReview(reportOf("2026-11-18"));

    const mark = wrapper.find("[data-review-age]");
    expect(mark.exists()).toBe(true);
    expect(mark.text()).toBe("11 d ago");
    // The date line itself stays byte-for-byte what it was.
    expect(wrapper.text()).toContain("Latest review — 2026-11-18");
  });

  it("says nothing at seven days and marks the eighth", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T00:00:00Z"));

    const week = mountReview(reportOf("2026-11-22"));
    expect(week.find("[data-review-age]").exists()).toBe(false);

    const eighth = mountReview(reportOf("2026-11-21"));
    expect(eighth.find("[data-review-age]").text()).toBe("8 d ago");
  });

  it("gives an undated report no age at all", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T00:00:00Z"));
    const wrapper = mountReview(reportOf(undefined));

    expect(wrapper.find("[data-review-age]").exists()).toBe(false);
    expect(wrapper.text()).toContain("undated");
  });
});

describe("the regressions bucket (R13.2)", () => {
  it("points at the Evals page instead of repeating the table", () => {
    const wrapper = mountReview({
      reviews: [
        {
          date: "2026-11-18",
          file: "r.json",
          history: {},
          propose: [],
          decide: [],
          revert: [],
          regressions: [{ task: "1.1", run: "run_b", minutes: 30, credits: 0.5 }],
        },
      ],
    });

    const bucket = wrapper.findAll(".bucket")[3];
    expect(bucket.find("table").exists()).toBe(false);
    const link = bucket.find('a[href="#/evals"]');
    expect(link.exists()).toBe(true);
    expect(link.text()).toBe("Evals");
    expect(bucket.text()).toContain("→");
    // The count stays in the heading; the table left the page for good.
    expect(bucket.find(".chip").text()).toBe("1");
    expect(wrapper.findAll("table")).toHaveLength(0);
  });
});

describe("the empty bucket (R13.3)", () => {
  it("is one 44 px row with its zero chip, not a panel", () => {
    const wrapper = mountReview({
      reviews: [
        { date: "2026-11-18", file: "r.json", propose: [], decide: [], revert: [], regressions: [] },
      ],
    });

    const buckets = wrapper.findAll(".bucket");
    expect(buckets).toHaveLength(5);
    for (const index of [0, 1, 2, 3]) {
      expect(buckets[index].classes()).toContain("bucket--empty");
      expect(buckets[index].find("ul").exists()).toBe(false);
      expect(buckets[index].find("table").exists()).toBe(false);
      expect(buckets[index].find(".chip").text()).toBe("0");
    }
    expect(buckets[0].text()).toContain("Nothing uncovered");
    expect(buckets[1].text()).toContain("No decisions in this review.");
    expect(buckets[2].text()).toContain("Nothing to revert.");
    expect(buckets[3].text()).toContain("No eval regressions recorded.");
    // The actions bucket is never a row: it always carries its list.
    expect(buckets[4].classes()).not.toContain("bucket--empty");
  });

  it("keeps the panel when the bucket has something in it", () => {
    const wrapper = mountReview({
      reviews: [
        {
          date: "2026-11-18",
          file: "r.json",
          propose: [{ rule: "first-gate", count: 2 }],
          decide: [],
          revert: [],
          regressions: [],
        },
      ],
    });
    const buckets = wrapper.findAll(".bucket");
    expect(buckets[0].classes()).not.toContain("bucket--empty");
    expect(buckets[0].find("ul").exists()).toBe(true);
    expect(buckets[1].classes()).toContain("bucket--empty");
  });
});

// The failure frame (R17.3, foundation): a block that answered with an `error`
// frame is named where its data would be, and the page keeps whatever the last
// good value was. `data-block-error` is the contract; the code is the sentence.
describe("the error frame (R17.3)", () => {
  it("names `review.list` in the report and in all four buckets", async () => {
    const wrapper = mountReview(golden);
    useAppState().applyError({
      type: "error",
      block: "review.list",
      code: "collector_failed",
      message: "boom",
    });
    await flushPromises();

    const code = '[data-block-error="collector_failed"]';
    // The report's own panel: the four stat cards stay, the code joins them.
    const report = wrapper.findAll('[data-section="data"] > .panel')[0];
    expect(report.find(code).exists()).toBe(true);
    expect(report.findAll(".stat")).toHaveLength(4);
    // Each bucket prints the code beside its phrase, and keeps the phrase.
    const buckets = wrapper.findAll(".bucket").slice(0, 4);
    expect(buckets).toHaveLength(4);
    for (const bucket of buckets) {
      expect(bucket.find(code).exists()).toBe(true);
    }
    expect(wrapper.text()).toContain("Nothing to revert.");
    expect(wrapper.text()).toContain("No eval regressions recorded.");
  });

  it("prints the code under the command when no report arrived", async () => {
    const wrapper = mountReview({ sources: { reviews: "C:/state/reviews" } }, ["review.list"]);
    expect(wrapper.find(".empty-state").exists()).toBe(true);

    useAppState().applyError({
      type: "error",
      block: "review.list",
      code: "collector_failed",
      message: "boom",
    });
    await flushPromises();

    const empty = wrapper.find(".empty-state");
    // The empty state itself is untouched; the code sits under the command.
    expect(empty.find(".code-block").exists()).toBe(true);
    expect(empty.find('[data-block-error="collector_failed"]').exists()).toBe(true);
  });

  it("drops the derived actions when a block they read failed", async () => {
    const wrapper = mountReview({
      rules: [{ status: "legacy" }],
      reviews: [
        {
          date: "2026-11-18",
          file: "r.json",
          parsed: {},
          history: {},
          propose: [],
          decide: [],
          revert: [],
          regressions: [],
        },
      ],
    });
    expect(wrapper.text()).toContain("1 legacy rule(s) are in force");

    useAppState().applyError({
      type: "error",
      block: "rules.list",
      code: "collector_failed",
      message: "boom",
    });
    await flushPromises();

    const actions = wrapper.findAll(".bucket")[4];
    expect(actions.find("ol li").exists()).toBe(false);
    expect(actions.find('[data-block-error="collector_failed"]').exists()).toBe(true);
  });
});

describe("the bucket counts group through the shared formatter", () => {
  it("prints a four-digit proposal count as `1 234`, never `1234`", () => {
    const payload = {
      reviews: [
        {
          date: "2026-11-18",
          history: {},
          propose: Array.from({ length: 1234 }, (_, index) => ({ rule: `rule-${index}`, count: 1 })),
          decide: [],
          revert: [],
          regressions: [],
        },
      ],
    } as unknown as StatePayload;
    const wrapper = mountReview(payload);
    expect(wrapper.findAll(".bucket")[0].find(".chip-neutral").text()).toBe("1\u00a0234");
  });

  it("prints the row's own occurrence count grouped, the same as the chip", () => {
    const payload = {
      reviews: [
        {
          date: "2026-11-18",
          history: {},
          propose: [{ rule: "first-gate", count: 1234 }],
          decide: [],
          revert: [],
          regressions: [],
        },
      ],
    } as unknown as StatePayload;
    const wrapper = mountReview(payload);
    // The builder formats the count, so the sentence arrives with the same
    // no-break separator the chip uses - never a raw `1234` beside it.
    expect(wrapper.findAll(".bucket")[0].find("ul li").text()).toBe(
      "first-gate · 1\u00a0234 occurrence(s)",
    );
  });

  it("formats a decision's count through `int` and keeps an unparseable value as it came", () => {
    // A JSON number is a count, so it goes through `int`: `10154` prints
    // `10 154`, grouped with the formatter's no-break separator. A value that
    // is not a number keeps its own text, because replacing it with "—" would
    // hide the answer the report actually recorded.
    const payload = {
      reviews: [
        {
          date: "2026-11-18",
          history: {},
          propose: [],
          decide: [
            {
              id: "counted",
              status: "keep",
              before: 10154,
              after: 3,
              verdict: "keep",
              tasks_after: 1250,
              reason: "x",
            },
            { id: "r1", status: "keep", before: "n/a", after: "n/a", verdict: "keep", tasks_after: 0, reason: "x" },
          ],
          revert: [],
          regressions: [],
        },
      ],
    } as unknown as StatePayload;
    const wrapper = mountReview(payload);
    const counted = wrapper.find('[data-decision="counted"]');
    expect(counted.text()).toContain("10\u00a0154 → 3");
    expect(counted.text()).toContain("1\u00a0250");
    const cell = wrapper.find('[data-decision="r1"]');
    expect(cell.text()).toContain("n/a");
    expect(cell.text()).not.toContain("\u2014");
  });
});

describe("the counters a sentence carries group through the shared formatter", () => {
  it("groups the report's age, the derived action counts and the files caption", () => {
    // 10 154 whole UTC days after the report's own date: the age sentence is the
    // one place the page prints a day count, and `t()` would pass `10154` through.
    vi.useFakeTimers();
    vi.setSystemTime(Date.parse("2026-11-18T00:00:00Z") + 10154 * 86400000);

    const payload = {
      rules: [
        ...Array.from({ length: 1234 }, () => ({ status: "legacy" })),
        ...Array.from({ length: 1234 }, () => ({ status: "proposed" })),
      ],
      reviews: Array.from({ length: 1234 }, (_, index) => ({
        date: "2026-11-18",
        file: `r-${index}.json`,
        parsed: {},
        history: {},
      })),
    } as unknown as StatePayload;

    const wrapper = mountReview(payload);
    expect(wrapper.find("[data-review-age]").text()).toBe("10\u00a0154 d ago");
    // Both derived actions take their count from the registry, formatted before
    // the substitution: the reader sees `1 234`, never `1234`.
    expect(wrapper.text()).toContain("1\u00a0234 legacy rule(s) are in force");
    expect(wrapper.text()).toContain("1\u00a0234 proposed rule(s) await a lab probe");
    // The files caption counts the reviews the same way.
    expect(wrapper.text()).toContain("1\u00a0234 review files present; this is the newest (2026-11-18).");
  });
});
