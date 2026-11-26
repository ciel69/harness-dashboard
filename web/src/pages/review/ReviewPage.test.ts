// Owner test for item 22's «Ревью» half: the newest report on the golden
// board, and the negatives - no review file yet (the command, the reviews
// directory), a report whose markdown names no next actions (the derived list
// over `rules` / `summary.evals` / `summary.workP90` / `summary.fixShare`),
// and a board with neither `rules` nor `summary` at all (Requirement 9.7:
// absent blocks never take the page down).
//
// The dictionary is registered the way the app's single loader registers it:
// the legacy tables read from disk (a page test may not import `app/`, the
// layer above it) folded with this slice's own catalogues, so every sentence
// the page renders here is the one the runtime shows.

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

/** Mounts the page over one board; the store is set directly, no transport. */
function mountReview(payload: StatePayload): VueWrapper {
  const pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  board.data = payload;
  const wrapper = mount(ReviewPage, { global: { plugins: [pinia] } });
  mounted.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  setLanguage("en");
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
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
      "Work p90 is 45.2 min against a 30 min limit: split the next task before dispatch instead of extending the box.",
      "Fix-round share is 12.0% against a 10% limit: the brief or the contract is incomplete, not the worker.",
    ]);
    // Two review files: the caption names the count and the newest date.
    expect(text).toContain("2 review files present; this is the newest (2026-11-18).");
  });

  it("renders a report over a board with neither rules nor summary, taking the actions from the markdown", () => {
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
    const wrapper = mountReview(payload);
    const text = wrapper.text();
    expect(text).toContain("Read the fixture numbers by hand.");
    expect(text).toContain("from the review markdown");
    // Every bucket holds its "nothing" sentence rather than throwing.
    expect(text).toContain("Nothing uncovered");
    expect(text).toContain("No decisions in this review.");
    expect(text).toContain("Nothing to revert.");
    expect(text).toContain("No eval regressions recorded.");
  });
});
