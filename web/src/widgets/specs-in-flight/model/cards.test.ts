// Owner test for the `specs-in-flight` card model (sif-cards R1.3-R1.6, R3.1).
//
// One `it` per sentence the acceptance makes, and every one of them goes through
// the same payload shape `sif-block` publishes (`design.md`, «Форма блока»):
//
//   * four stages, three states - and `missing` is words, not a gap or a tick;
//   * the bar's four segments and the sentence naming the stage the spec stands
//     on (owner order 01.12.2026: a bar, not a row of ticks);
//   * the mark's six facts on hover or focus - task number, task title, state,
//     worker role and model, minutes, last gate verdict - with "not recorded"
//     printed where the block has no answer instead of a dropped field;
//   * the board grouped by project, in the order the block sorted it;
//   * `gaps` prints the gate's own verdict, and the converge stage prints the
//     count it was given ("converge found 3");
//   * the worker line, its `others` counter, and the idle line it falls back to;
//   * `stuck` as a second, independent answer - a card says both "no run" and
//     "stuck 1" at once;
//   * every number through the project formatter: the grouped string the
//     formatter returns, not a raw interpolation, and its dash for a miss;
//   * an empty block is an empty board with a zero count, not an error.
//
// The expected strings are built from the catalogue and from `exactNum`, never
// typed as literals with a space in them: a fixture that hard-codes "1 200" would
// freeze whichever separator the author's keyboard had, and the owner rule
// (30.11.2026) is that the formatter decides.

import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages, setLanguage } from "@/shared/i18n";
import { exactNum } from "@/shared/lib";

import en from "../i18n/en.json";
import ru from "../i18n/ru.json";
import { boardOf, cardOf, cardsOf, closedRowsOf } from "./cards";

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

/** One card in the block's shape, with the fields a caller wants to move. */
function card(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    repo: "harness-dashboard",
    spec: "sif-cards",
    mode: "stabilize",
    done: 0,
    total: 1,
    open: 1,
    optional: 0,
    openRequired: 1,
    openOptional: 0,
    inProgress: 0,
    wave: { id: 0, numbers: ["1"] },
    stages: stages(),
    verdicts: { gate: null, converge: null },
    worker: null,
    stuck: null,
    idle: { minutes: 41, idle: true },
    lastEventAt: "2026-11-30T09:12:00Z",
    ...overrides,
  };
}

describe("the stepper: four stages, three states", () => {
  it("prints every stage and says «not recorded» where there is no evidence", () => {
    const view = cardOf(card())!;

    // Four stages, always, in the contract's order - the stepper is a sequence,
    // so a card that dropped one would read as a shorter, completed one.
    expect(view.stages.map((item) => item.id)).toEqual(["written", "gate", "waves", "converge"]);
    expect(view.stages.map((item) => item.state)).toEqual([
      "proven",
      "missing",
      "proven",
      "missing",
    ]);
    // `missing` is words: not the next stage, not an empty tick, not "in progress".
    expect(view.stages[1].text).toBe("not recorded");
    expect(view.stages[3].text).toBe("not recorded");
    expect(view.stages[0].text).toBe("passed");
  });

  it("prints the gate's own verdict and the converge count it was given", () => {
    const view = cardOf(
      card({
        stages: stages(["proven", "gaps", "proven", "gaps"], 3),
        verdicts: { gate: "CHANGES REQUESTED", converge: "GAPS 3" },
      }),
    )!;

    // A record exists and it does not approve: the words are the gate's, not a
    // second vocabulary this widget invented.
    expect(view.stages[1].state).toBe("gaps");
    expect(view.stages[1].text).toBe("CHANGES REQUESTED");
    expect(view.stages[1].title).toBe("CHANGES REQUESTED");
    // The converge stage prefers its count, and the count goes through the
    // formatter like every other number here.
    expect(view.stages[3].text).toBe(`converge found ${exactNum(3)}`);
  });

  it("prints a short payload's missing stages as «not recorded» instead of dropping them", () => {
    const view = cardOf(card({ stages: [stage("written", "proven")] }))!;

    expect(view.stages).toHaveLength(4);
    expect(view.stages.slice(1).map((item) => item.state)).toEqual(["missing", "missing", "missing"]);
    expect(view.stages[1].text).toBe("not recorded");
  });

  it("prints the wave it was given, and says so when the graph could not place it", () => {
    expect(cardOf(card())!.wave).toBe(`wave ${exactNum(0)}`);
    expect(cardOf(card({ wave: null }))!.wave).toBe("wave undetermined");
  });
});

describe("the worker, the idle line and the stuck line are three answers", () => {
  it("prints the live run with its task, its minutes and the others behind it", () => {
    const view = cardOf(
      card({
        worker: {
          agent: "backend",
          role: "backend",
          runtime: "opencode",
          model: "deepseek-v4.1-flash",
          taskNum: 1,
          minutes: 7,
          others: 1,
        },
        idle: { minutes: 2, idle: false },
      }),
    )!;

    expect(view.worker).toBe(
      `backend \u00b7 backend \u00b7 opencode \u00b7 deepseek-v4.1-flash \u00b7 task ${exactNum(1)} \u00b7 running ${exactNum(7)} min`,
    );
    expect(view.others).toBe(`${exactNum(1)} more running`);
    // A live run has no "last event": the two lines are alternative answers.
    expect(view.idle).toBe("");
    expect(view.idleTag).toBe("");
  });

  it("falls back to «last event» and the idle tag when no run is live", () => {
    const view = cardOf(card({ worker: null, idle: { minutes: 41, idle: true } }))!;

    expect(view.worker).toBeNull();
    expect(view.others).toBe("");
    expect(view.idle).toBe(`last event ${exactNum(41)} min ago`);
    expect(view.idleTag).toBe("idle");
  });

  it("keeps the stuck line independent of the worker line", () => {
    const view = cardOf(
      card({ worker: null, idle: { minutes: 41, idle: true }, stuck: { count: 1, oldestMinutes: 421 } }),
    )!;

    // The card the acceptance describes: nothing running, and one hang - both
    // true at once, neither derived from the other.
    expect(view.worker).toBeNull();
    expect(view.idle).toBe(`last event ${exactNum(41)} min ago`);
    expect(view.stuck).toBe(`stuck ${exactNum(1)}, oldest ${exactNum(421)} min`);

    const live = cardOf(
      card({
        worker: { agent: "ui-polisher", taskNum: 2, minutes: 3, others: 0 },
        stuck: { count: 2, oldestMinutes: 9 },
      }),
    )!;
    expect(live.worker).not.toBeNull();
    expect(live.others).toBe("");
    expect(live.stuck).toBe(`stuck ${exactNum(2)}, oldest ${exactNum(9)} min`);
  });
});

describe("every number goes through the formatter", () => {
  it("groups the progress figures the way the formatter does, and keeps its dash", () => {
    const big = cardOf(card({ done: 1200, total: 3400 }))!;
    // Built from `exactNum`, so the assertion is about "the formatter decided",
    // never about which separator the author typed.
    expect(big.progress).toBe(`${exactNum(1200)} / ${exactNum(3400)}`);
    expect(big.progress).toContain("\u2009");

    const missing = cardOf(card({ done: null, total: 3 }))!;
    expect(missing.progress).toBe(`${exactNum(null)} / ${exactNum(3)}`);
    expect(missing.progress.startsWith(exactNum(null))).toBe(true);
  });

  it("prints a closed-spec count as a formatted number, a zero included", () => {
    expect(boardOf({ cards: [], closedLast24h: [] }).closedCount).toBe(exactNum(0));

    const one = boardOf({
      cards: [],
      closedLast24h: [{ repo: "harness-dashboard", spec: "sif-block", closedAt: null, converged: true }],
    });
    expect(one.closedCount).toBe(exactNum(1));
  });
});

describe("the closed rows and the empty board", () => {
  it("tells «converged» from «not converged», and names repo, spec and date", () => {
    const rows = closedRowsOf({
      closedLast24h: [
        { repo: "harness-dashboard", spec: "sif-block", closedAt: "2026-11-30T04:58:00Z", converged: true },
        { repo: "harness-dashboard", spec: "sif-writer", closedAt: "2026-11-30T02:10:00Z", converged: false },
      ],
    });

    expect(rows).toHaveLength(2);
    expect(rows[0].state).toBe("converged");
    expect(rows[0].converged).toBe(true);
    expect(rows[1].state).toBe("not converged");
    expect(rows[1].converged).toBe(false);
    // The date is the reader's own zone, so the prefix is what a test can pin.
    expect(rows[0].text.startsWith("harness-dashboard \u00b7 sif-block \u00b7 ")).toBe(true);
  });

  it("answers an empty block with an empty board, not an error", () => {
    const empty = boardOf({ cards: [], closedLast24h: [] });

    expect(empty.empty).toBe(true);
    expect(empty.cards).toEqual([]);
    expect(empty.count).toBe(`${exactNum(0)} in flight`);
    // A block that never arrived reads as no board at all, not as a throw.
    expect(boardOf(undefined).empty).toBe(true);
    expect(cardsOf(undefined)).toEqual([]);
    // An element of the wrong shape is skipped; the readable ones still print.
    expect(cardsOf({ cards: ["<volatile>", null, card()] })).toHaveLength(1);
    expect(cardOf("<volatile>")).toBeNull();
  });

  it("keeps the values the table filters by, not the raw spec path", () => {
    const view = cardOf(card({ repo: "harness-dashboard", spec: "sif-cards" }))!;

    expect(view.specKey).toBe("sif-cards");
    expect(view.repoKey).toBe("harness-dashboard");
    expect(view.title).toContain("sif-cards");
  });
});

describe("the bar: four stages filled to the one reached, counts beside it", () => {
  it("names the stage the spec is standing on, and its own words", () => {
    const view = cardOf(card())!;

    // The first stage without evidence is the answer to "how far along"; the
    // words are the stage's own, not a second vocabulary this widget invented.
    expect(view.standing.state).toBe("missing");
    expect(view.standing.text).toBe("gate: not recorded");

    const stalled = cardOf(
      card({ stages: stages(["proven", "gaps", "proven", "missing"]), verdicts: { gate: "CHANGES REQUESTED", converge: null } }),
    )!;
    expect(stalled.standing.state).toBe("gaps");
    expect(stalled.standing.text).toBe("gate: CHANGES REQUESTED");

    // Nothing left in front of the spec is a sentence of its own, not an empty
    // string: the plate still says where the spec stands.
    const done = cardOf(
      card({ stages: stages(["proven", "proven", "proven", "proven"]) }),
    )!;
    expect(done.standing.state).toBe("done");
    expect(done.standing.text).toBe("all stages passed");
  });

  it("gives the bar one sentence with every stage in it, for a reader who cannot see it", () => {
    const view = cardOf(card())!;

    // One focusable graphic, four segments: its label carries all four stages,
    // so the fill is never the only signal.
    expect(view.barLabel).toBe(
      "stages: spec written: passed \u00b7 gate: not recorded \u00b7 waves: passed \u00b7 converge: not recorded",
    );
    // The counts beside it are the block's own figures, through the formatter.
    expect(view.progress).toBe(`${exactNum(0)} / ${exactNum(1)}`);
  });
});

describe("the bar of work units: one mark per task, never four anonymous ticks", () => {
  it("draws a mark for every task, coloured by that task's own state", () => {
    const view = cardOf(
      card({ done: 2, total: 7, inProgress: 1, stuck: { count: 1, oldestMinutes: 5 } }),
    )!;

    // Seven tasks, seven marks: done, done, in progress, blocked, three open.
    expect(view.marks.map((mark) => mark.state)).toEqual([
      "done",
      "done",
      "active",
      "blocked",
      "open",
      "open",
      "open",
    ]);
    // A mark says what it is and carries the spec's own answers: no fetch, no
    // guess at which numbered task it is.
    expect(view.marks[0].ordinal).toBe(`done ${exactNum(1)} of ${exactNum(2)}`);
    // The six facts the owner's rule names, each answered or said to be absent:
    // the mark's own number and title are not in the payload, nothing is running,
    // and the minutes are the spec's idle span, labelled as the span it is.
    expect(view.marks[0].caption).toContain("task: number and title not recorded");
    expect(view.marks[0].caption).toContain("worker: no run yet");
    expect(view.marks[0].caption).toContain(`minutes: not per task — idle ${exactNum(41)} min`);
    expect(view.marks[0].caption).toContain("gate: not recorded");
    expect(view.marks[3].ordinal).toBe(`blocked ${exactNum(1)} of ${exactNum(1)}`);
    expect(view.marks[3].caption).toContain(`stuck ${exactNum(1)}, oldest ${exactNum(5)} min`);
    // The bar as one sentence, every counter formatted, zeros included.
    expect(view.marksLabel).toBe(
      `tasks: ${exactNum(2)} of ${exactNum(7)} done, ${exactNum(1)} in progress, ${exactNum(1)} blocked, ${exactNum(3)} not started`,
    );
  });

  it("carries the live run on the marks while a dispatch is running", () => {
    const view = cardOf(
      card({
        done: 1,
        total: 2,
        inProgress: 1,
        worker: { agent: "ui-polisher", role: "ui-polisher", model: "deepseek", taskNum: 2, minutes: 4, others: 0 },
      }),
    )!;

    // Role, model, the task the run is on and the run's own minutes - the facts
    // the owner's rule asks a mark to expose, plus the gate verdict below.
    expect(view.marks[1].caption).toContain("worker: ui-polisher");
    expect(view.marks[1].caption).toContain("deepseek");
    expect(view.marks[1].caption).toContain(`on task ${exactNum(2)}`);
    // The run's span is the run's, and the caption labels it as such.
    expect(view.marks[1].caption).toContain(`minutes: not per task — run ${exactNum(4)} min`);
    expect(view.marks[1].caption).toContain("gate: not recorded");
  });

  it("names the gate's own verdict on the mark, and its state beside it", () => {
    const view = cardOf(
      card({
        done: 1,
        total: 3,
        stages: stages(["proven", "gaps", "proven", "missing"]),
        verdicts: { gate: "CHANGES REQUESTED", converge: null },
      }),
    )!;

    // The gate's words reach the mark itself, not a second vocabulary.
    expect(view.marks[0].caption).toContain("gate: CHANGES REQUESTED");
    // The mark's own state is on it, and so is the sentence that says the block
    // publishes no per-task rows (owner rule, 01.12.2026).
    expect(view.marks[0].caption).toContain(`done ${exactNum(1)} of ${exactNum(1)}`);
    expect(view.marks[0].caption).toContain("task: number and title not recorded");
  });

  it("never draws more marks than the spec has tasks, and never hides a live run", () => {
    // A payload that disagrees with itself is clamped, not trusted: `done` past
    // `total` cannot draw a longer bar than the spec has units - and the live
    // work is the last thing that may be dropped, because it is what is happening.
    const view = cardOf(card({ done: 9, total: 3, inProgress: 4, stuck: { count: 2, oldestMinutes: 1 } }))!;

    expect(view.marks).toHaveLength(3);
    expect(view.marks.map((mark) => mark.state)).toEqual(["active", "active", "active"]);
  });

  it("draws no mark at all when the block published no task count", () => {
    const view = cardOf(card({ done: null, total: null }))!;

    // No count is no bar: one hollow slot says "not recorded", never a full bar.
    expect(view.marks).toEqual([]);
    expect(view.marksLabel).toBe("tasks: the spec did not record a task count");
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

    // One run per project, never one flat list across repositories.
    expect(board.groups.map((group) => group.repoKey)).toEqual([
      "harness-dashboard",
      "demo-showcase",
    ]);
    // A project keeps the place of its first card; its later cards join it there.
    expect(board.groups[0].cards.map((item) => item.spec)).toEqual(["sif-cards", "sif-block"]);
    expect(board.groups[1].cards.map((item) => item.spec)).toEqual(["demo-green"]);
    // The heading's figure is the project's, through the formatter.
    expect(board.groups[0].count).toBe(exactNum(2));
    expect(board.groups[1].count).toBe(exactNum(1));
    expect(board.groups[0].title).toBe(`harness-dashboard: ${exactNum(2)} specs in flight`);
    // The flat list is still the block's order - grouping never reorders it.
    expect(board.cards).toHaveLength(3);
  });

  it("draws no group at all for an empty board", () => {
    expect(boardOf({ cards: [], closedLast24h: [] }).groups).toEqual([]);
    expect(boardOf(undefined).groups).toEqual([]);
  });

  it("keeps only the active entries, and no heading for a project without them", () => {
    const board = boardOf({
      cards: [
        card({ repo: "harness-dashboard", spec: "sif-cards" }),
        // Every counter says zero: this spec is finished, and history belongs to
        // the day's closures, not to a project heading.
        card({
          repo: "done-app",
          spec: "done-spec",
          done: 2,
          total: 2,
          open: 0,
          openRequired: 0,
          openOptional: 0,
          inProgress: 0,
        }),
      ],
      closedLast24h: [],
    });

    expect(board.groups.map((group) => group.repoKey)).toEqual(["harness-dashboard"]);
    expect(board.count).toBe(`${exactNum(1)} in flight`);
    // The card itself is not thrown away - it is simply not drawn as work.
    expect(board.cards).toHaveLength(2);
  });

  it("caps a project's visible set and offers the rest in place", () => {
    const cards = ["a", "b", "c", "d", "e"].map((spec) => card({ spec }));
    const board = boardOf({ cards, closedLast24h: [] });
    const group = board.groups[0];

    // Three plates on screen, and the heading still counts all five.
    expect(group.shown.map((item) => item.spec)).toEqual(["a", "b", "c"]);
    expect(group.cards).toHaveLength(5);
    expect(group.count).toBe(exactNum(5));
    expect(group.more).toBe(`show ${exactNum(2)} more`);

    // A project under the cap offers nothing to expand.
    const small = boardOf({ cards: [card({ spec: "a" }), card({ spec: "b" })], closedLast24h: [] });
    expect(small.groups[0].shown).toHaveLength(2);
    expect(small.groups[0].more).toBe("");
  });
});

describe("the catalogue the widget prints", () => {
  it("says the same sentences in Russian", () => {
    setLanguage("ru");
    const view = cardOf(card())!;

    expect(view.stages[1].text).toBe("не зафиксировано");
    expect(view.standing.text).toBe("гейт: не зафиксировано");
    expect(view.wave).toBe("волна 0");
    expect(view.idle).toBe("последнее событие 41 мин назад");
    expect(view.idleTag).toBe("простаивает");
    // The mark's own detail is a sentence of the catalogue too, not a literal.
    expect(view.marks[0].caption).toContain("задача: номер и название не записаны");
    expect(view.marks[0].caption).toContain("исполнитель: прогона ещё нет");
    expect(boardOf(undefined).count).toBe("0 в работе");
  });
});
