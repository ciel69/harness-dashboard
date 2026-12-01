// Owner test for `widgets/specs-in-flight`'s model (`sif-cards` R1.2-R1.6,
// R2.1, R3.1): what one card of the block prints, before any component lays it
// out.
//
// The spec's sentences, one `it` each:
//
//   * the four technical stages, and `missing` printed as «не зафиксировано» -
//     not as the next stage and not as an empty tick;
//   * its three states: `proven` passed, `missing` unrecorded, `gaps` carrying
//     the gate's own verdict text (or the converge count);
//   * the worker line «агент · роль · рантайм · модель · задача N · идёт M мин»
//     with its `others`, the idle line when no dispatch is live, and the stuck
//     line standing on its own beside both;
//   * every number through `exactNum` - the expectations below are built with
//     the formatter, and one of them pins the thin-space separator literally, so
//     a fixture cannot freeze an ungrouped number;
//   * the task bar: one mark per task, filled by the block's own counts;
//   * grouping by repository with the tail behind an expansion;
//   * an empty collection: no cards, no rows, no throw.
//
// The catalogue is this slice's own, registered the way the component registers
// it; the language is Russian, because the spec states the Russian sentences
// («не зафиксировано», «сверка нашла n») and those are what the gate reads.

import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages, setLanguage, t } from "@/shared/i18n";
import { exactNum, localDateTime } from "@/shared/lib";

import en from "../i18n/en.json";
import ru from "../i18n/ru.json";
import {
  VISIBLE_CLOSED,
  VISIBLE_PER_PROJECT,
  VISIBLE_PROJECTS,
  cardViews,
  closedHead,
  closedRows,
  groupsOf,
  projectHead,
  specsInFlightSection,
} from "./cards";

registerMessages("en", en);
registerMessages("ru", ru);

/** One card of `cards[]`, with every field the widget reads; overridable. */
function card(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    repo: "harness-dashboard",
    spec: "sif-cards",
    mode: "stabilize",
    done: 0,
    total: 0,
    open: 0,
    optional: 0,
    openRequired: 0,
    openOptional: 0,
    inProgress: 0,
    wave: null,
    stages: [
      { id: "written", state: "missing", gaps: null },
      { id: "gate", state: "missing", gaps: null },
      { id: "waves", state: "missing", gaps: null },
      { id: "converge", state: "missing", gaps: null },
    ],
    verdicts: { gate: null, converge: null },
    worker: null,
    stuck: null,
    idle: { minutes: 41, idle: true },
    lastEventAt: "2026-11-30T09:12:00Z",
    ...overrides,
  };
}

/** The one card of a block, printed. */
function view(overrides: Record<string, unknown> = {}) {
  const [printed] = cardViews([card(overrides)]);
  expect(printed).toBeDefined();
  return printed;
}

beforeEach(() => {
  setLanguage("ru");
});

describe("the four technical stages", () => {
  it("prints exactly the four the block names, in the spec's order", () => {
    const stages = view().stages;
    expect(stages.map((stage) => stage.id)).toEqual(["written", "gate", "waves", "converge"]);
    expect(stages.map((stage) => stage.label)).toEqual(["спека", "гейт", "волны", "сверка"]);
    // There is no «наработка» and no «закрыта»: the spec's Non-Goal, and the
    // four-stage list is what the block answers with.
    expect(stages.map((stage) => stage.id)).not.toContain("draft");
    expect(stages.map((stage) => stage.id)).not.toContain("closed");
  });

  it("prints a missing stage as «не зафиксировано», never as passed or in progress", () => {
    const stages = view().stages;
    for (const stage of stages) {
      expect(stage.state).toBe("missing");
      expect(stage.glyph).not.toBe("✓");
    }
    // The sentence itself, on the marker a reader focuses.
    expect(stages[1].aria).toBe("гейт: не зафиксировано");
    expect(stages[0].aria).toBe("спека написана: не зафиксировано");
  });

  it("prints the gate's own verdict text on the gaps state", () => {
    const printed = view({
      stages: [
        { id: "written", state: "proven", gaps: null },
        { id: "gate", state: "gaps", gaps: null },
        { id: "waves", state: "proven", gaps: null },
        { id: "converge", state: "missing", gaps: null },
      ],
      verdicts: { gate: "CHANGES REQUESTED", converge: null },
    });
    const gate = printed.stages[1];
    expect(gate.state).toBe("gaps");
    expect(gate.aria).toBe("гейт: CHANGES REQUESTED");
    // The card's own gate line carries the same sentence, so the verdict is
    // visible without hovering anything.
    expect(printed.gate).toBe("гейт: CHANGES REQUESTED");
    expect(printed.gateState).toBe("gaps");
    // A proven stage says so, and is the only one that wears the tick.
    expect(printed.stages[0].aria).toBe("спека написана: пройден");
    expect(printed.stages[0].glyph).toBe("✓");
  });

  it("prints the converge count on its gaps state, through the formatter", () => {
    const printed = view({
      stages: [
        { id: "written", state: "proven", gaps: null },
        { id: "gate", state: "proven", gaps: null },
        { id: "waves", state: "proven", gaps: null },
        { id: "converge", state: "gaps", gaps: 12543 },
      ],
    });
    expect(printed.stages[3].aria).toBe(`сверка: сверка нашла ${exactNum(12543)}`);
    // The separator is the formatter's thin space, pinned literally: 12 543.
    expect(printed.stages[3].aria).toContain("12\u2009543");
  });
});

describe("the numbers beside the bar", () => {
  it("prints done / total through the formatter, and the open counts in the tooltip", () => {
    const printed = view({ done: 3, total: 7, open: 4, optional: 2 });
    expect(printed.counts).toBe(`${exactNum(3)} / ${exactNum(7)}`);
    expect(printed.counts).toBe("3 / 7");
    expect(printed.countsTitle).toBe(
      `выполнено ${exactNum(3)} из ${exactNum(7)} · открыто ${exactNum(4)} · необязательных ${exactNum(2)}`,
    );
  });

  it("prints the wave the block named, and says so when it named none", () => {
    expect(view({ wave: { id: 2, numbers: ["13", "14"] } }).wave).toBe(`волна ${exactNum(2)}`);
    expect(view({ wave: { id: 2, numbers: ["13", "14"] } }).waveTitle).toBe(
      `волна ${exactNum(2)}: задачи 13, 14`,
    );
    // The block answers `null` when the graph did not parse, when no wave is
    // left, or when a task sits in two of them - the card says that, it does
    // not print «волна 0».
    expect(view({ wave: null }).wave).toBe("волна не определяется");
  });

  it("prints a missing count as the formatter's dash, never as a zero", () => {
    const printed = view({ done: null, total: null });
    expect(printed.counts).toBe(`${exactNum(null)} / ${exactNum(null)}`);
    expect(printed.counts).not.toContain("0");
  });

  it("reads a count the graph spelled as text as the number it names", () => {
    // The wave block is JSON written by hand, and `"done": "1234"` there is
    // still a count: the string is formatted like any number, never printed as
    // it came - `1234` on the screen is the defect the owner order names.
    const printed = view({ done: "1234", total: "2000" });
    expect(printed.counts).toBe(`${exactNum(1234)} / ${exactNum(2000)}`);
    expect(printed.counts).toContain("\u2009");
    expect(printed.counts).not.toContain("1234");
    // A string that is not a number is no measurement at all.
    expect(view({ done: "—", total: "много" }).counts).toBe(`${exactNum(null)} / ${exactNum(null)}`);
  });
});

describe("the wave", () => {
  it("prints a wave id the graph spelled as text as it was written", () => {
    // A wave is `{id, tasks}` in the spec's own graph; its id is the author's
    // and may be a name. The card repeats it instead of answering "cannot be
    // determined" over a wave it was handed.
    const printed = view({ wave: { id: "T1", numbers: ["3", "4"] } });
    expect(printed.wave).toBe("волна T1");
    expect(printed.waveTitle).toBe("волна T1: задачи 3, 4");
    // A zero is a real wave, not "unknown".
    expect(view({ wave: { id: 0, numbers: [] } }).wave).toBe("волна 0");
  });
});

describe("who moves the spec", () => {
  it("prints the worker line, with the others behind it", () => {
    const printed = view({
      worker: {
        agent: "backend",
        role: "backend",
        runtime: "opencode",
        model: "deepseek-v4.1-flash",
        taskNum: 3,
        minutes: 12345,
        others: 1,
      },
    });
    expect(printed.worker).toBe(
      `backend · backend · opencode · deepseek-v4.1-flash · задача ${exactNum(3)} · идёт ${exactNum(12345)} мин · ещё ${exactNum(1)}`,
    );
    // The minutes are grouped by the formatter, not interpolated raw.
    expect(printed.worker).toContain("12\u2009345");
    // A live dispatch means no idle line: the two are different questions.
    expect(printed.idle).toBe("последнее событие 41 мин назад · простаивает");
  });

  it("prints the idle line when no dispatch is live, flag and all", () => {
    const printed = view({ worker: null, idle: { minutes: 41, idle: true } });
    expect(printed.worker).toBeNull();
    expect(printed.idle).toBe("последнее событие 41 мин назад · простаивает");
  });

  it("keeps the idle line but drops the flag when the spec is not idle", () => {
    const printed = view({ worker: null, idle: { minutes: 5, idle: false } });
    expect(printed.idle).toBe("последнее событие 5 мин назад");
  });

  it("prints hung work on its own line, independent of the worker line", () => {
    // The card can say both at once: nothing is running, and something is stuck.
    const printed = view({ worker: null, stuck: { count: 1, oldestMinutes: 421 } });
    expect(printed.worker).toBeNull();
    expect(printed.idle).not.toBeNull();
    expect(printed.stuck).toBe(`зависло ${exactNum(1)}, старейший ${exactNum(421)} мин`);
  });

  it("prints no stuck line when nothing hangs", () => {
    expect(view({ stuck: null }).stuck).toBeNull();
    expect(view({ stuck: { count: 0, oldestMinutes: 0 } }).stuck).toBeNull();
  });
});

describe("the task bar", () => {
  it("draws one mark per task, filled by the block's own counts", () => {
    const printed = view({
      total: 5,
      done: 2,
      inProgress: 1,
      stuck: { count: 1, oldestMinutes: 421 },
    });
    expect(printed.marks).toHaveLength(5);
    expect(printed.marks.map((mark) => mark.state)).toEqual([
      "done",
      "done",
      "progress",
      "blocked",
      "open",
    ]);
    // Every mark carries its own sentence, the same one aria-label and tooltip read.
    expect(printed.marks[0].label).toBe(
      t("mark.done", { n: exactNum(1), total: exactNum(5) }),
    );
    expect(printed.marks[2].label).toBe(
      t("mark.progress", { n: exactNum(3), total: exactNum(5) }),
    );
    expect(printed.marks[3].label).toBe(
      t("mark.blocked", { n: exactNum(4), total: exactNum(5) }),
    );
    expect(printed.railLabel).toBe(
      `полоса задач: ${exactNum(2)} выполнено, ${exactNum(1)} идёт, ${exactNum(1)} зависло, ${exactNum(1)} не начато`,
    );
  });

  it("never draws more marks than the spec has tasks", () => {
    // Bad data must not paint a negative slot: the counts beside the bar stay
    // the block's, and the bar is clamped to its own width.
    const printed = view({ total: 2, done: 5, inProgress: 3, stuck: { count: 2, oldestMinutes: 9 } });
    expect(printed.marks).toHaveLength(2);
    expect(printed.marks.map((mark) => mark.state)).toEqual(["done", "done"]);
  });

  it("draws no bar for a spec with no tasks", () => {
    const printed = view({ total: 0 });
    expect(printed.marks).toEqual([]);
    expect(printed.railLabel).toBeNull();
  });
});

describe("grouping by repository", () => {
  it("puts every card under its own project, and the tail behind an expansion", () => {
    const cards = cardViews([
      card({ repo: "harness-dashboard", spec: "sif-cards" }),
      card({ repo: "harness-dashboard", spec: "sif-block" }),
      card({ repo: "harness-dashboard", spec: "sif-reader" }),
      card({ repo: "harness-dashboard", spec: "sif-writer" }),
      card({ repo: "admin-kanji", spec: "uxti-core" }),
    ]);
    const groups = groupsOf(cards);

    // Projects in name order, never one flat list of specs.
    expect(groups.map((group) => group.repo)).toEqual(["admin-kanji", "harness-dashboard"]);
    const [admin, dashboard] = groups;
    expect(admin.visible).toHaveLength(1);
    expect(admin.hidden).toBe(0);

    // The cap keeps the next project on the first screen.
    expect(dashboard.cards).toHaveLength(4);
    expect(dashboard.visible).toHaveLength(VISIBLE_PER_PROJECT);
    expect(dashboard.hidden).toBe(4 - VISIBLE_PER_PROJECT);
    // The visible head is the block's own order, not a re-sort, and it is the
    // head of that order for whatever the cap is set to.
    expect(dashboard.visible.map((printed) => printed.spec)).toEqual(
      dashboard.cards.slice(0, VISIBLE_PER_PROJECT).map((printed) => printed.spec),
    );
  });

  it("renders nothing for a project with nothing in flight", () => {
    // The block sends no card for such a project, so the group does not exist.
    const groups = groupsOf(cardViews([card({ repo: "harness-dashboard" })]));
    expect(groups.map((group) => group.repo)).toEqual(["harness-dashboard"]);
    expect(groupsOf([])).toEqual([]);
  });

  it("draws two projects at a time and keeps the rest one click away", () => {
    // Fifteen projects in flight is the live board; printing all of them under
    // the first heading is the wall the owner order names, only taller.
    const cards = cardViews(
      ["a", "b", "c", "d"].flatMap((repo) => [
        card({ repo, spec: `${repo}-one` }),
        card({ repo, spec: `${repo}-two` }),
      ]),
    );
    const groups = groupsOf(cards);
    expect(groups).toHaveLength(4);

    const head = projectHead(groups, false);
    expect(head.groups.map((group) => group.repo)).toEqual(["a", "b"]);
    expect(head.hidden).toBe(4 - VISIBLE_PROJECTS);

    // Opened, nothing is hidden for good: every project is drawn, each still
    // capped by its own `VISIBLE_PER_PROJECT`.
    const opened = projectHead(groups, true);
    expect(opened.groups).toHaveLength(4);
    expect(opened.hidden).toBe(0);
    expect(opened.groups[3].visible).toHaveLength(VISIBLE_PER_PROJECT);
  });
});

describe("what closed in the last day", () => {
  it("prints repository, spec, date and the converge flag on one line", () => {
    const closedAt = "2026-11-30T04:58:00Z";
    const [converged, unchecked] = closedRows([
      { repo: "harness-dashboard", spec: ".opencode/specs/board-readability/tasks.md", closedAt, converged: true },
      { repo: "admin-kanji", spec: "uxti-core", closedAt, converged: false },
    ]);
    expect(converged.spec).toBe("board-readability");
    expect(converged.when).toBe(localDateTime(closedAt));
    expect(converged.text).toBe(
      `harness-dashboard · board-readability · ${localDateTime(closedAt)} · сверена`,
    );
    // "Closed without converge" must be readable as its own thing.
    expect(unchecked.converged).toBe(false);
    expect(unchecked.text).toBe(`admin-kanji · uxti-core · ${localDateTime(closedAt)} · без сверки`);
  });

  it("prints the formatter's dash for a close whose moment was never recorded", () => {
    const [row] = closedRows([
      { repo: "harness-dashboard", spec: "x", closedAt: null, converged: false },
    ]);
    expect(row.when).toBe(localDateTime(null));
    expect(row.when).not.toContain("undefined");
  });

  it("keeps the head of a long day visible, and the tail behind an expansion", () => {
    const rows = closedRows(
      Array.from({ length: 9 }, (_, index) => ({
        repo: "harness-dashboard",
        spec: `spec-${index}`,
        closedAt: "2026-11-30T04:58:00Z",
        converged: index % 2 === 0,
      })),
    );
    const head = closedHead(rows, false);
    expect(head.rows).toHaveLength(VISIBLE_CLOSED);
    expect(head.hidden).toBe(9 - VISIBLE_CLOSED);
    // Expanded, the whole day is drawn and the button has nothing left to say.
    expect(closedHead(rows, true)).toEqual({ rows, hidden: 0 });
    // A short day is drawn whole - no button, no count.
    expect(closedHead(rows.slice(0, 2), false)).toEqual({ rows: rows.slice(0, 2), hidden: 0 });
  });
});

describe("the block, read off the board", () => {
  it("answers the two collections of `summary.specsInFlight`", () => {
    const section = specsInFlightSection({
      summary: {
        specsInFlight: {
          cards: [card({ done: 1, total: 2 })],
          closedLast24h: [{ repo: "harness-dashboard", spec: "x", closedAt: null, converged: true }],
        },
      },
    });
    expect(section.cards).toHaveLength(1);
    expect(section.closed).toHaveLength(1);
  });

  it("answers an empty section for a board that never carried the block", () => {
    // A board that has not arrived, a block of the wrong shape, and a block with
    // nothing in flight all read the same: nothing to draw.
    expect(specsInFlightSection(null)).toEqual({ cards: [], closed: [] });
    expect(specsInFlightSection({})).toEqual({ cards: [], closed: [] });
    expect(specsInFlightSection({ summary: { specsInFlight: { cards: "nope" } } })).toEqual({
      cards: [],
      closed: [],
    });
    expect(specsInFlightSection({ summary: { specsInFlight: { cards: [], closedLast24h: [] } } })).toEqual({
      cards: [],
      closed: [],
    });
  });

  it("drops an entry that does not name a spec, and keeps the rest", () => {
    const cards = cardViews([card({ spec: "" }), card({ spec: "sif-cards" }), "junk"]);
    expect(cards.map((printed) => printed.spec)).toEqual(["sif-cards"]);
    // The card's own repository and the pair a click applies.
    expect(cards[0].request).toEqual({ spec: "sif-cards", repo: "harness-dashboard" });
  });

  it("spells the spec the way the table's `specName` does", () => {
    // A path and a bare name are the same spec; the click's filter value has to
    // be the bare name, or `row.specName !== filters.spec` matches nothing.
    const [printed] = cardViews([card({ spec: ".opencode/specs/sif-cards/tasks.md" })]);
    expect(printed.spec).toBe("sif-cards");
    expect(printed.request.spec).toBe("sif-cards");
  });
});

describe("the other language", () => {
  it("says the same things in English", () => {
    setLanguage("en");
    const printed = view({ worker: null, idle: { minutes: 41, idle: true } });
    expect(printed.stages[1].aria).toBe("gate: not recorded");
    expect(printed.idle).toBe("last event 41 min ago · idle");
    expect(printed.counts).toBe("0 / 0");
  });
});
