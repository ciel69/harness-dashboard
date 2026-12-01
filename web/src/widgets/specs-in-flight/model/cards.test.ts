// Owner test for the `specs-in-flight` model (owner rule 01.12.2026).
//
// One `it` per sentence the acceptance makes, and every one of them goes through
// the payload shape the block publishes (`cards[].tasks[]` - one row per task of
// `tasks.md`, with its own state, dispatch and gate verdict):
//
//   * four stages, always four, `missing` as words rather than a silent gap;
//   * a dot per task, in the file's order, each answering `#3 — «Название»`,
//     its state, the worker's role and model, the minutes and its own verdict;
//   * the deep link into the ledger, with the key's slash encoded;
//   * a blocked dot that says what is stuck, and only a blocked dot;
//   * the figures beside the bar through the project formatter;
//   * the board read one project at a time, capped at five, active only;
//   * an empty block that is an empty board, not an error.
//
// The expected strings for numbers are built from `exactNum`, never typed as
// literals with a separator in them: a fixture that hard-codes "1 200" would
// freeze whichever space the author's keyboard had, and the owner rule
// (30.11.2026) is that the formatter decides.

import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages, setLanguage } from "@/shared/i18n";
import { exactNum } from "@/shared/lib";

import en from "../i18n/en.json";
import ru from "../i18n/ru.json";
import { boardOf, cardOf, cardsOf, closedRowsOf, GROUP_CAP, specsInFlightOf } from "./cards";

registerMessages("en", en);
registerMessages("ru", ru);

beforeEach(() => {
  setLanguage("en");
});

/** One stage record in the block's shape. */
function stage(id: string, state: string, gaps: number | null = null): Record<string, unknown> {
  return { id, state, gaps };
}

/** The four stages the block publishes, in registry order. */
function stages(
  states: [string, string, string, string] = ["proven", "missing", "proven", "missing"],
  convergeGaps: number | null = null,
): Record<string, unknown>[] {
  const ids = ["written", "gate", "waves", "converge"];
  return ids.map((id, index) =>
    stage(id, states[index], id === "converge" ? convergeGaps : null),
  );
}

/** One task row, as `views/specs.task_marks` writes it. */
function task(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    num: "1",
    title: "First task",
    state: "open",
    worker: null,
    gateVerdict: null,
    key: "harness-dashboard/1",
    ...overrides,
  };
}

/** One card in the block's shape, with the fields a caller wants to move. */
function card(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    repo: "harness-dashboard",
    spec: "sif-cards",
    done: 0,
    total: 1,
    open: 1,
    openRequired: 1,
    openOptional: 0,
    inProgress: 0,
    wave: { id: 0, numbers: ["1"] },
    stages: stages(),
    verdicts: { gate: null, converge: null },
    stuck: null,
    tasks: [task()],
    ...overrides,
  };
}

describe("the stages above the bar", () => {
  it("prints every stage and says «not recorded» where there is no evidence", () => {
    const view = cardOf(card())!;

    expect(view.stages.map((item) => item.id)).toEqual(["written", "gate", "waves", "converge"]);
    expect(view.stages.map((item) => item.state)).toEqual([
      "proven",
      "missing",
      "proven",
      "missing",
    ]);
    // `missing` is words: not the next stage, not an empty tick, not "in progress".
    expect(view.stages[1].text).toBe("not recorded");
    expect(view.stages[0].text).toBe("passed");
    // Each marker carries the same sentence as its tooltip and accessible name.
    expect(view.stages[1].caption).toBe("gate: not recorded");
  });

  it("prints the gate's own verdict and the converge count it was given", () => {
    const view = cardOf(
      card({
        stages: stages(["proven", "gaps", "proven", "gaps"], 3),
        verdicts: { gate: "CHANGES REQUESTED", converge: "GAPS 3" },
      }),
    )!;

    expect(view.stages[1].state).toBe("gaps");
    expect(view.stages[1].text).toBe("CHANGES REQUESTED");
    expect(view.stages[3].text).toBe(`converge found ${exactNum(3)}`);
    // The facts line repeats the gate's words: the bar cannot say them.
    expect(view.gate).toBe("gate: CHANGES REQUESTED");
  });

  it("prints a short payload's missing stages instead of dropping them", () => {
    const view = cardOf(card({ stages: [stage("written", "proven")] }))!;

    expect(view.stages).toHaveLength(4);
    expect(view.stages.slice(1).map((item) => item.state)).toEqual(["missing", "missing", "missing"]);
  });

  it("prints the wave it was given, and says so when the graph could not place it", () => {
    expect(cardOf(card())!.wave).toBe(`wave ${exactNum(0)}`);
    expect(cardOf(card({ wave: null }))!.wave).toBe("wave undetermined");
  });
});

describe("one dot per task, and the dot is the task", () => {
  it("draws a dot for every row of tasks.md, in the file's order", () => {
    const view = cardOf(
      card({
        done: 2,
        total: 4,
        tasks: [
          task({ num: "1", title: "First done", state: "done", key: "harness-dashboard/1" }),
          task({ num: "2", title: "Second done", state: "done", key: "harness-dashboard/2" }),
          task({ num: "3", title: "Running", state: "progress", key: "harness-dashboard/3" }),
          task({ num: "4", title: "Quiet", state: "open", key: "harness-dashboard/4" }),
        ],
      }),
    )!;

    expect(view.marks.map((mark) => mark.state)).toEqual(["done", "done", "active", "open"]);
    expect(view.marks.map((mark) => mark.heading)).toEqual([
      "#1 — “First done”",
      "#2 — “Second done”",
      "#3 — “Running”",
      "#4 — “Quiet”",
    ]);
    // The bar as one sentence, every count formatted, zeros included.
    expect(view.marksLabel).toBe(
      `tasks: ${exactNum(2)} of ${exactNum(4)} done, ${exactNum(1)} in progress, ${exactNum(0)} blocked, ${exactNum(1)} not started`,
    );
  });

  it("carries the state, the worker's role and model, the minutes and the task's own verdict", () => {
    const view = cardOf(
      card({
        inProgress: 1,
        tasks: [
          task({
            num: "3",
            title: "Live one",
            state: "progress",
            worker: { role: "backend", model: "deepseek-v4.1-flash", minutes: 12 },
            gateVerdict: "APPROVED",
            key: "harness-dashboard/3",
          }),
        ],
      }),
    )!;
    const mark = view.marks[0];

    expect(mark.stateLine).toBe("in progress \u00b7 backend \u00b7 deepseek-v4.1-flash");
    expect(mark.factsLine).toBe(`12 min on the task \u00b7 gate: APPROVED`);
    // The dot's accessible name is the whole tooltip, link aside.
    expect(mark.label).toBe(
      "#3 — “Live one” \u00b7 in progress \u00b7 backend \u00b7 deepseek-v4.1-flash \u00b7 12 min on the task \u00b7 gate: APPROVED",
    );
  });

  it("says what is not recorded instead of dropping the field", () => {
    const mark = cardOf(card({ tasks: [task({ worker: null, gateVerdict: null })] }))!.marks[0];

    expect(mark.stateLine).toBe("not started");
    expect(mark.factsLine).toBe("minutes not recorded \u00b7 gate: not recorded");
  });

  it("links into the ledger with the key's slash encoded, and says so when there is no key", () => {
    const linked = cardOf(card({ tasks: [task({ key: "demo-showcase/1.1" })] }))!.marks[0];
    // `#/tasks/<key>` is the page's own deep link; a key carries a slash and the
    // router matches one segment, so it travels percent-encoded.
    expect(linked.href).toBe(`#/tasks/${encodeURIComponent("demo-showcase/1.1")}`);

    const bare = cardOf(card({ tasks: [task({ key: null })] }))!.marks[0];
    expect(bare.href).toBeNull();
  });

  it("marks a stuck dispatch blocked, and only a blocked dot prints the hang", () => {
    const view = cardOf(
      card({
        inProgress: 2,
        stuck: { count: 1, oldestMinutes: 9 },
        tasks: [
          task({ num: "1", title: "Hung", state: "blocked", key: "harness-dashboard/1" }),
          task({ num: "2", title: "Moving", state: "progress", key: "harness-dashboard/2" }),
        ],
      }),
    )!;

    expect(view.marks[0].stuck).toBe(`stuck ${exactNum(1)}, oldest ${exactNum(9)} min`);
    expect(view.marks[1].stuck).toBeNull();
    // The hang is part of the blocked dot's sentence, not a second vocabulary.
    expect(view.marks[0].label).toContain("stuck 1, oldest 9 min");
  });

  it("falls back to the counters when a payload published no rows at all", () => {
    // An older block: counters only. The dots say their number and title were
    // not recorded rather than inventing them.
    const view = cardOf(
      card({ done: 1, total: 3, inProgress: 1, tasks: undefined, stuck: { count: 1, oldestMinutes: 4 } }),
    )!;

    expect(view.marks).toHaveLength(3);
    expect(view.marks.map((mark) => mark.state)).toEqual(["done", "active", "blocked"]);
    expect(view.marks[0].heading).toBe("a task with no number and no title");
    expect(view.marks[0].href).toBeNull();
  });

  it("draws no dot at all when the payload published neither rows nor a count", () => {
    const view = cardOf(card({ total: null, tasks: undefined }))!;

    expect(view.marks).toEqual([]);
    expect(view.marks[0]).toBeUndefined();
    expect(view.marksLabel).toBe("tasks: the spec did not record a task count");
  });
});

describe("every number goes through the formatter", () => {
  it("groups the progress figures the way the formatter does, and keeps its dash", () => {
    const big = cardOf(card({ done: 1200, total: 3400 }))!;
    expect(big.progress).toBe(`${exactNum(1200)} / ${exactNum(3400)}`);
    expect(big.progress).toContain("\u2009");

    const missing = cardOf(card({ done: null, total: 3 }))!;
    expect(missing.progress).toBe(`${exactNum(null)} / ${exactNum(3)}`);
  });

  it("prints the in-flight count and the closed count through the formatter", () => {
    const board = boardOf({ cards: [card()], closedLast24h: [] });

    expect(board.count).toBe(`${exactNum(1)} in flight`);
    expect(board.closedCount).toBe(exactNum(0));
  });
});

describe("the board is read one project at a time", () => {
  it("groups the cards by repository, keeping the order the block sorted them in", () => {
    const board = boardOf({
      cards: [
        card({ repo: "harness-dashboard", spec: "sif-cards" }),
        card({ repo: "demo-showcase", spec: "demo-green" }),
        card({ repo: "harness-dashboard", spec: "sif-block" }),
      ],
      closedLast24h: [],
    });

    expect(board.groups.map((group) => group.repoKey)).toEqual([
      "harness-dashboard",
      "demo-showcase",
    ]);
    expect(board.groups[0].cards.map((item) => item.spec)).toEqual(["sif-cards", "sif-block"]);
    expect(board.groups[0].count).toBe(exactNum(2));
    expect(board.groups[0].title).toBe(`harness-dashboard: ${exactNum(2)} specs in flight`);
    expect(board.cards).toHaveLength(3);
  });

  it("keeps only the active specs, and draws no heading for a project without them", () => {
    const board = boardOf({
      cards: [
        card({ repo: "harness-dashboard", spec: "sif-cards" }),
        // Both counters zero: this spec is finished, and history belongs to the
        // day's closures, not to a project heading.
        card({ repo: "done-app", spec: "done-spec", open: 0, openRequired: 0, openOptional: 0, inProgress: 0 }),
      ],
      closedLast24h: [],
    });

    expect(board.groups.map((group) => group.repoKey)).toEqual(["harness-dashboard"]);
    expect(board.count).toBe(`${exactNum(1)} in flight`);
    expect(board.cards).toHaveLength(2);
  });

  it("caps a project at five specs and offers the rest in place", () => {
    const cards = ["a", "b", "c", "d", "e", "f", "g"].map((spec) => card({ spec }));
    const board = boardOf({ cards, closedLast24h: [] });
    const group = board.groups[0];

    expect(GROUP_CAP).toBe(5);
    expect(group.shown.map((item) => item.spec)).toEqual(["a", "b", "c", "d", "e"]);
    expect(group.cards).toHaveLength(7);
    expect(group.count).toBe(exactNum(7));
    expect(group.more).toBe(`${exactNum(2)} more`);

    const small = boardOf({ cards: [card({ spec: "a" })], closedLast24h: [] });
    expect(small.groups[0].shown).toHaveLength(1);
    expect(small.groups[0].more).toBe("");
  });

  it("answers an empty block with an empty board, not an error", () => {
    const empty = boardOf({ cards: [], closedLast24h: [] });

    expect(empty.empty).toBe(true);
    expect(empty.groups).toEqual([]);
    expect(empty.count).toBe(`${exactNum(0)} in flight`);
    expect(boardOf(undefined).empty).toBe(true);
    expect(cardsOf(undefined)).toEqual([]);
    expect(cardOf("<volatile>")).toBeNull();
    expect(cardsOf({ cards: ["<volatile>", null, card()] })).toHaveLength(1);
  });

  it("reads the payload out of the data object the shell wrote", () => {
    const payload = { cards: [card()], closedLast24h: [] };
    expect(specsInFlightOf({ summary: { specsInFlight: payload } })).toBe(payload);
    expect(specsInFlightOf({ summary: null })).toBeUndefined();
    expect(specsInFlightOf(undefined)).toBeUndefined();
  });
});

describe("the closed rows", () => {
  it("tells «converged» from «not converged», and names repo, spec and date", () => {
    const rows = closedRowsOf({
      closedLast24h: [
        { repo: "harness-dashboard", spec: "sif-block", closedAt: "2026-11-30T04:58:00Z", converged: true },
        { repo: "harness-dashboard", spec: "sif-writer", closedAt: "2026-11-30T02:10:00Z", converged: false },
      ],
    });

    expect(rows).toHaveLength(2);
    expect(rows[0].state).toBe("converged");
    expect(rows[1].state).toBe("not converged");
    expect(rows[0].text.startsWith("harness-dashboard \u00b7 sif-block \u00b7 ")).toBe(true);
  });
});

describe("the catalogue the board prints", () => {
  it("says the same sentences in Russian", () => {
    setLanguage("ru");
    const view = cardOf(
      card({
        tasks: [task({ num: "3", title: "Живая", state: "progress", gateVerdict: "APPROVED" })],
      }),
    )!;

    expect(view.stages[1].text).toBe("не зафиксировано");
    expect(view.gate).toBe("гейт: не зафиксировано");
    expect(view.wave).toBe("волна 0");
    expect(view.marks[0].heading).toBe("#3 — «Живая»");
    expect(view.marks[0].stateLine).toBe("в работе");
    expect(view.marks[0].factsLine).toBe("минуты не записаны \u00b7 гейт: APPROVED");
    expect(boardOf(undefined).count).toBe("0 в работе");
  });
});
