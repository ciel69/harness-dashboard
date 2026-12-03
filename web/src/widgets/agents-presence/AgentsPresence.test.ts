// Owner test for `widgets/agents-presence` (`agents-page` R2.1-R2.3, R4.4), and
// for the 2026-11-30 follow-up that made the list a table with its own scroll.
//
// One `it` per sentence the section is accepted on:
//
//   * the section is its own scroll port and the panel head - title, threshold
//     and the four column labels - is sticky inside it, so the vocabulary never
//     scrolls away;
//   * the columns are named состояние / агент / проект / возраст in both
//     catalogues, which is the vocabulary the list used to make a reader guess;
//   * the state word and the age are two cells: the age goes through the
//     formatter, so the 1 440-minute row proves the thousands separator is the
//     catalogue's own `\u00a0`, and an unknown age prints the formatter's dash -
//     the row stays, because a vanished row reads as "the agent is gone";
//   * past 50 rows only the visible window is mounted and every drawn row
//     carries its place in the **full** list (`aria-setsize`/`aria-posinset`);
//     at 50 and below nothing is windowed and no spacer exists;
//   * focus has one home - the scroll box - and never a row that the window can
//     unmount;
//   * a cap the block reports prints one note with its numbers through `int`;
//   * a subagent is marked and names its parent, `(catalog)` is printed as it
//     arrived, `liveness` is a separate note beside the label, and the empty,
//     loading and failed states are three different sentences;
//   * the presence snapshot's own three states (`harness-in-vm` R4.3/R4.6):
//     `confirmed: false` is the badge «не подтверждено» with nothing on the row
//     painted alive, `dispatchKnown: false` is no dispatch link at all, a block
//     with no snapshot and no journal answer is «присутствие не настроено», and
//     `ageSeconds: 3600` is «60 мин» through the shared formatter.
//
// `active` and `confirmed` come from the block; the widget only prints them. The
// fixture therefore sets them explicitly - a test that recomputed the TTL or the
// ten-minute rule here would be a second copy of it.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { nextTick } from "vue";
import { mount, type VueWrapper } from "@vue/test-utils";

import { setLanguage } from "@/shared/i18n";
import { DASH, int, num } from "@/shared/lib";

import AgentsPresence from "./AgentsPresence.vue";

/** The block as `views/presence.py` writes it, three sessions of three kinds. */
const PRESENCE = {
  thresholdMinutes: 10,
  rows: [
    {
      agent: "ui-polisher",
      role: "ui",
      runtime: "opencode",
      models: ["opencode-go/deepseek-v4.1-flash"],
      repo: "harness-dashboard",
      spec: "agents-page",
      taskKey: "1",
      ageMinutes: 3,
      active: true,
      liveness: "alive",
      subagent: false,
      parentSessionId: null,
    },
    {
      agent: "reviewer",
      role: null,
      runtime: "kiro",
      models: [],
      repo: "(catalog)",
      spec: null,
      taskKey: null,
      ageMinutes: 1440,
      active: false,
      liveness: "idle",
      subagent: true,
      parentSessionId: "ses_parent",
    },
    {
      agent: null,
      role: "backend",
      runtime: null,
      models: [],
      repo: "cinderhold",
      spec: null,
      taskKey: "dd-1-1",
      ageMinutes: null,
      active: false,
      liveness: null,
      subagent: false,
      parentSessionId: null,
    },
  ],
  matrix: [],
};

/** `count` sessions of the same shape, so a window test has something to cut. */
function rowsOf(count: number): Array<Record<string, unknown>> {
  return Array.from({ length: count }, (_, at) => ({
    agent: `agent-${at + 1}`,
    role: "backend",
    runtime: "opencode",
    models: [],
    repo: "harness-dashboard",
    spec: null,
    taskKey: null,
    ageMinutes: at,
    active: at === 0,
    liveness: null,
    subagent: false,
    parentSessionId: null,
  }));
}

/** One mounted wrapper per test; unmounted in `afterEach`. */
let wrapper: VueWrapper | null = null;

function mountPresence(props: Record<string, unknown> = {}): VueWrapper {
  wrapper = mount(AgentsPresence, {
    props: { presence: PRESENCE, state: "loaded", errorCode: null, ...props },
  });
  return wrapper;
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = null;
  document.body.innerHTML = "";
});

describe("AgentsPresence: the scroll port and the sticky head", () => {
  it("scrolls inside its own box, with the panel head pinned in it", () => {
    const section = mountPresence();
    const box = section.find("[data-presence-scroll]");
    expect(box.exists()).toBe(true);
    // The head lives inside the port, not beside it: that is what makes it
    // sticky over the rows instead of scrolling away with the page.
    const head = box.find("[data-presence-head]");
    expect(head.exists()).toBe(true);
    expect(head.classes()).toContain("agents-presence__head--sticky");
    // The port exists in every state - the head is inside it even while the
    // block is still being read.
    expect(
      mountPresence({ presence: undefined, state: "loading" }).find("[data-presence-scroll]").exists(),
    ).toBe(true);
  });

  it("names the four columns in the Russian catalogue", () => {
    const labels = mountPresence()
      .findAll(".agents-presence__columns > span")
      .map((node) => node.text());
    expect(labels).toEqual(["Состояние", "Агент", "Проект", "Возраст"]);
  });

  it("names them in the English catalogue too", async () => {
    mountPresence();
    setLanguage("en");
    await nextTick();
    const labels = wrapper!.findAll(".agents-presence__columns > span").map((node) => node.text());
    expect(labels).toEqual(["State", "Agent", "Project", "Age"]);
  });

  it("draws no column line when there is nothing to head", () => {
    const empty = mountPresence({ presence: { thresholdMinutes: 10, rows: [], matrix: [] } });
    expect(empty.find(".agents-presence__columns").exists()).toBe(false);
  });
});

describe("AgentsPresence: the table cells", () => {
  it("prints «работает» for an active session and its age beside it", () => {
    const rows = mountPresence().findAll("[data-presence-rows] li");
    expect(rows).toHaveLength(3);
    expect(rows[0]!.attributes("data-active")).toBe("true");
    expect(rows[0]!.find("[data-presence-state-cell]").text()).toBe("работает");
    expect(rows[0]!.find("[data-presence-age]").text()).toBe(`3 мин`);
    // The agent, the model, the project and the work are all on the row.
    expect(rows[0]!.text()).toContain("ui-polisher");
    expect(rows[0]!.text()).toContain("opencode-go/deepseek-v4.1-flash");
    expect(rows[0]!.text()).toContain("harness-dashboard");
    expect(rows[0]!.text()).toContain("agents-page / 1");
  });

  it("prints the age through the formatter, so a large one is grouped", () => {
    const row = mountPresence().findAll("[data-presence-rows] li")[1]!;
    expect(row.attributes("data-active")).toBe("false");
    expect(row.find("[data-presence-state-cell]").text()).toBe("простаивает");
    // 1440 minutes is `1 440` with the catalogue's no-break space.
    expect(row.find("[data-presence-age]").text()).toBe(`1\u00a0440 мин`);
    expect(num(1440, 0)).toBe("1\u00a0440");
    // An idle row stays visible with its age (R2.3).
    expect(row.text()).toContain("reviewer");
  });

  it("keeps a session with an unknown age and prints the formatter's dash", () => {
    const row = mountPresence().findAll("[data-presence-rows] li")[2]!;
    expect(row.attributes("data-active")).toBe("false");
    // The words still say what the block said (idle); only the number it does
    // not have becomes the dash, and it is `num`'s own dash.
    expect(row.find("[data-presence-state-cell]").text()).toBe("простаивает");
    expect(row.find("[data-presence-age]").text()).toBe(`${DASH} мин`);
    expect(num(null, 0)).toBe(DASH);
    expect(row.text()).not.toContain("простаивает 0");
    expect(row.text()).not.toContain("возраст неизвестен");
  });

  it("prints the dash for an active session whose age is unknown", () => {
    const [row] = mountPresence({
      presence: {
        thresholdMinutes: 10,
        rows: [
          {
            agent: "ui-polisher",
            role: null,
            runtime: null,
            models: [],
            repo: "harness-dashboard",
            spec: null,
            taskKey: null,
            ageMinutes: null,
            active: true,
            liveness: null,
            subagent: false,
            parentSessionId: null,
          },
        ],
        matrix: [],
      },
    }).findAll("[data-presence-rows] li");
    expect(row!.attributes("data-active")).toBe("true");
    expect(row!.find("[data-presence-state-cell]").text()).toBe("работает");
    expect(row!.find("[data-presence-age]").text()).toBe(`${DASH} мин`);
  });
});

describe("AgentsPresence: the row's facts", () => {
  it("marks a subagent and shows the parent it came from", () => {
    const rows = mountPresence().findAll("[data-presence-rows] li");
    expect(rows[1]!.attributes("data-subagent")).toBe("true");
    expect(rows[1]!.find("[data-presence-subagent]").text()).toBe("субагент → ses_parent");
    // The first row is not a subagent.
    expect(rows[0]!.find("[data-presence-subagent]").exists()).toBe(false);
  });

  it("prints «(catalog)» as it arrived, as a named cell rather than a gap", () => {
    const row = mountPresence().findAll("[data-presence-rows] li")[1]!;
    expect(row.find(".agents-presence__repo").text()).toBe("(catalog)");
  });

  it("keeps the journal's liveness apart from the activity label", () => {
    const rows = mountPresence().findAll("[data-presence-rows] li");
    expect(rows[0]!.find("[data-presence-liveness]").text()).toBe("журнал: alive");
    // The label is the threshold's verdict, not a restatement of liveness.
    expect(rows[0]!.text()).not.toContain("alive · ");
    expect(rows[1]!.find("[data-presence-liveness]").text()).toBe("журнал: idle");
    // A row without liveness prints no note at all.
    expect(rows[2]!.find("[data-presence-liveness]").exists()).toBe(false);
  });

  it("keeps the block's order: the widget sorts nothing", () => {
    const agents = mountPresence()
      .findAll("[data-presence-agent]")
      .map((node) => node.text());
    expect(agents).toEqual(["ui-polisher", "reviewer", DASH]);
  });

  it("names the threshold from the payload with the formatter", () => {
    const caption = mountPresence().find("[data-presence-threshold]");
    expect(caption.text()).toBe(`активен, если событие не старше ${int(10)} мин`);
  });
});

describe("AgentsPresence: the window", () => {
  it("draws every row at the threshold, with the list's own size on each", () => {
    const w = mountPresence({ presence: { thresholdMinutes: 10, rows: rowsOf(50), matrix: [] } });
    expect(w.findAll(".agents-presence__row")).toHaveLength(50);
    expect(w.findAll(".agents-presence__spacer")).toHaveLength(0);
    // The whole list is mounted, and it still says how big it is.
    expect(w.find(".agents-presence__row").attributes("aria-setsize")).toBe("50");
    expect(w.find(".agents-presence__row").attributes("aria-posinset")).toBe("1");
    expect(w.find("[data-presence-scroll]").attributes("tabindex")).toBeUndefined();
  });

  it("mounts only the visible window above the threshold, with full-list aria", () => {
    const total = 300;
    const w = mountPresence({ presence: { thresholdMinutes: 10, rows: rowsOf(total), matrix: [] } });
    const drawn = w.findAll(".agents-presence__row");
    expect(drawn.length).toBeGreaterThan(0);
    expect(drawn.length).toBeLessThan(total);
    // Every drawn row states its place in the block's whole list, not in the
    // window: the first row of the page is row 1 of 300.
    expect(drawn[0]!.attributes("aria-setsize")).toBe(String(total));
    expect(drawn[0]!.attributes("aria-posinset")).toBe("1");
    expect(drawn[drawn.length - 1]!.attributes("aria-posinset")).toBe(String(drawn.length));
    expect(drawn[0]!.find("[data-presence-agent]").text()).toBe("agent-1");
    // The rows that were not mounted keep their height in the scroll: one
    // spacer, at the tail, since the window starts at the top.
    const spacers = w.findAll(".agents-presence__spacer");
    expect(spacers).toHaveLength(1);
    expect(spacers[0]!.attributes("style")).toContain("px");
  });

  it("keeps focus on the scroll box, never on a row the window can unmount", () => {
    const w = mountPresence({ presence: { thresholdMinutes: 10, rows: rowsOf(300), matrix: [] } });
    // The box is the one focusable thing in the list's subtree.
    expect(w.find("[data-presence-scroll]").attributes("tabindex")).toBe("0");
    expect(
      w.findAll(".agents-presence__row a, .agents-presence__row button, .agents-presence__row [tabindex]"),
    ).toHaveLength(0);
    expect(w.findAll(".agents-presence__spacer [tabindex]")).toHaveLength(0);
  });
});

describe("AgentsPresence: the block's cap", () => {
  it("says the list is truncated, with both numbers through the formatter", () => {
    const note = mountPresence({
      presence: { thresholdMinutes: 10, rows: rowsOf(2), matrix: [], truncated: true, totalSessions: 4300 },
    }).find("[data-presence-truncated]");
    expect(note.text()).toBe(`Список усечён: показаны последние ${int(2)} из ${int(4300)} сессий.`);
    expect(note.text()).toContain("4\u00a0300");
  });

  it("says it without numbers when the block states no total", () => {
    const note = mountPresence({
      presence: { thresholdMinutes: 10, rows: rowsOf(2), matrix: [], truncated: true },
    }).find("[data-presence-truncated]");
    expect(note.text()).toBe("Список усечён: показаны только последние сессии.");
    expect(note.text()).not.toContain(DASH);
  });

  it("says nothing when the block did not truncate", () => {
    expect(mountPresence().find("[data-presence-truncated]").exists()).toBe(false);
  });
});

describe("AgentsPresence: the states", () => {
  it("draws the empty element, and no table, when the block has no rows", () => {
    const empty = mountPresence({ presence: { thresholdMinutes: 10, rows: [], matrix: [] } });
    expect(empty.find("[data-presence-empty]").exists()).toBe(true);
    expect(empty.find("[data-presence-rows]").exists()).toBe(false);
  });

  it("says it is reading while the block has not arrived", () => {
    const loading = mountPresence({ presence: undefined, state: "loading" });
    expect(loading.attributes("data-presence-state")).toBe("loading");
    expect(loading.text()).toContain("Читаю присутствие…");
    expect(loading.find("[data-presence-rows]").exists()).toBe(false);
  });

  it("says presence is unavailable, with the code, when the block failed", () => {
    const failed = mountPresence({ presence: undefined, state: "failed", errorCode: "collector_failed" });
    expect(failed.attributes("data-presence-state")).toBe("failed");
    expect(failed.text()).toContain("Присутствие недоступно.");
    expect(failed.find("[data-block-error]").attributes("data-block-error")).toBe("collector_failed");
    // A failure is never spelled as "empty".
    expect(failed.find("[data-presence-empty]").exists()).toBe(false);
  });
});

/* ---------- the presence snapshot (`harness-in-vm` R4.3, R4.6) ---------- */

/**
 * One terminal of the presence snapshot, as `terminals.py` reads it.
 *
 * The default is a terminal the block can vouch for: named 120 s ago, inside a
 * 900 s TTL, tied to a dispatch the journal confirms. Each test overrides the
 * one field it is about.
 */
function terminal(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    handle: "orca-term-1",
    title: "ui-polisher · harness-dashboard",
    status: "running",
    source: "watchdog",
    ageSeconds: 120,
    confirmed: true,
    dispatchId: "d-20261203T0900-aa11",
    dispatchKnown: true,
    lastOutputAt: "2026-12-03T16:00:00Z",
    ...over,
  };
}

/** The block with one snapshot of the terminals given. */
function snapshotOf(terminals: Array<Record<string, unknown>>): Record<string, unknown> {
  return { ttlSeconds: 900, terminals };
}

describe("AgentsPresence: presence without confirmation is not presence", () => {
  it("marks a terminal the block could not vouch for and paints nothing alive", () => {
    const block = mountPresence({
      presence: snapshotOf([terminal({ confirmed: false, ageSeconds: 840 })]),
    });
    const row = block.findAll("[data-presence-rows] li")[0]!;

    // The block's verdict, on the row and on the one cell that can go green.
    expect(row.attributes("data-confirmed")).toBe("false");
    expect(row.attributes("data-active")).toBe("false");
    const state = row.find("[data-presence-state-cell]");
    expect(state.attributes("data-live")).toBe("false");
    expect(state.find("[data-presence-badge]").text()).toBe("не подтверждено");
    // Green is painted by `data-live` alone, so a snapshot older than the TTL
    // leaves nothing on this row that could read as alive.
    expect(block.findAll('[data-live="true"]')).toHaveLength(0);
    // «подтверждён» is the word for a terminal the block does vouch for, and it
    // is not on this row (`ё` is what keeps the two words distinct).
    expect(row.text()).not.toContain("подтверждён");
    // The age is still the fact; the label says it proves nothing.
    expect(row.find("[data-presence-age]").text()).toBe("нет данных 14 мин");
  });

  it("never links a dispatch the journal did not confirm", () => {
    const block = mountPresence({
      presence: snapshotOf([
        terminal({ dispatchId: "d-known", dispatchKnown: true }),
        terminal({ handle: "orca-term-2", dispatchId: "d-unknown", dispatchKnown: false }),
      ]),
    });
    const [known, unknown] = block.findAll("[data-presence-rows] li");

    // A confirmed dispatch is named on the detail line...
    expect(known!.text()).toContain("диспатч d-known");
    // ...and an unconfirmed one is not a link, not a word, and not an id: the
    // block's `dispatchKnown` is the only permission this code has.
    expect(unknown!.text()).not.toContain("d-unknown");
    expect(unknown!.find("[data-presence-dispatch]").exists()).toBe(false);
    expect(unknown!.findAll("a")).toHaveLength(0);
  });

  it("calls a block with no snapshot and no journal answer «присутствие не настроено»", () => {
    // `terminals: null` is the block saying "the snapshot table could not be
    // read"; there is no `rows` and no threshold either, so nothing was observed.
    const empty = mountPresence({ presence: { terminals: null } });
    const sentence = empty.find("[data-presence-empty]").text();
    expect(sentence).toBe("Присутствие не настроено: снимок терминалов ещё не приходил.");
    expect(sentence).not.toContain("агентов нет");

    // The other two silences are different facts and say so.
    expect(
      mountPresence({ presence: { thresholdMinutes: 10, rows: [], matrix: [] } })
        .find("[data-presence-empty]")
        .text(),
    ).not.toBe(sentence);
    expect(
      mountPresence({ presence: snapshotOf([]) }).find("[data-presence-empty]").text(),
    ).toBe("Снимок присутствия пуст: ни одного терминала.");
  });

  it("prints ageSeconds in whole minutes through the shared formatter", () => {
    const block = mountPresence({
      presence: {
        ttlSeconds: 7_200,
        terminals: [
          terminal({ handle: "h-1", ageSeconds: 3_600 }),
          terminal({ handle: "h-2", ageSeconds: 86_400 }),
        ],
      },
    });
    const ages = block.findAll("[data-presence-age]").map((node) => node.text());

    // 3600 s is one hour: «60 мин», never `3600` and never a raw interpolation.
    expect(ages[0]).toBe("60 мин");
    expect(num(3_600 / 60, 0)).toBe("60");
    // A day is 1 440 minutes, grouped with the catalogue's own no-break space.
    expect(ages[1]).toBe("1\u00a0440 мин");
  });

  it("scrolls more than 25 terminals in the panel's one port, under a sticky head", () => {
    const terminals = Array.from({ length: 30 }, (_, at) =>
      terminal({ handle: `h-${at}`, title: `terminal ${at}` }),
    );
    const block = mountPresence({ presence: snapshotOf(terminals) });

    // One port, and the head lives inside it - that is what makes it sticky
    // over the rows instead of scrolling away with them.
    expect(block.findAll("[data-presence-scroll]")).toHaveLength(1);
    const box = block.find("[data-presence-scroll]");
    expect(box.find("[data-presence-head]").classes()).toContain("agents-presence__head--sticky");
    // 30 is under the window's threshold: every row is drawn, nothing hidden.
    expect(block.findAll("[data-presence-rows] li")).toHaveLength(30);
    expect(block.findAll(".agents-presence__spacer")).toHaveLength(0);
    expect(block.find("[data-presence-rows] li").attributes("aria-setsize")).toBe("30");
  });
});
