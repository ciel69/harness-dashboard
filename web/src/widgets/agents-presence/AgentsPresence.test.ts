// Owner test for `widgets/agents-presence` (`agents-page` R2.1-R2.3, R4.4).
//
// One `it` per sentence the section is accepted on:
//
//   * the active/idle boundary is printed with the formatter's minutes - the
//     1440-minute row proves the thousands separator is the catalogue's own
//     `\u00a0`, not an ordinary space;
//   * a subagent is marked and names its parent, and `(catalog)` is printed as
//     it arrived rather than hidden;
//   * a row whose age is unknown keeps its place and prints the formatter's
//     dash in the minutes' place - it is not dropped, because a vanished row
//     reads as "the agent is gone", and the label never swaps the number for a
//     sentence that claims a fact nobody measured;
//   * `liveness` is a separate note beside the label, never the label itself;
//   * the threshold caption is the payload's number, and the empty, loading
//     and failed states are three different sentences.
//
// `active` comes from the block; the widget only prints it. The fixture
// therefore sets it explicitly - a test that recomputed the ten-minute rule
// here would be a second copy of it.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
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

describe("AgentsPresence: the age boundary", () => {
  it("prints «работает» with the formatter's minutes for an active session", () => {
    const rows = mountPresence().findAll("[data-presence-rows] li");
    expect(rows).toHaveLength(3);
    expect(rows[0]!.attributes("data-active")).toBe("true");
    expect(rows[0]!.text()).toContain("работает");
    expect(rows[0]!.text()).toContain(num(3, 0));
    // The agent, the role, the runtime, the model, the project and the work are
    // all on the dotted line, in the design's order.
    expect(rows[0]!.text()).toContain("ui-polisher");
    expect(rows[0]!.text()).toContain("opencode-go/deepseek-v4.1-flash");
    expect(rows[0]!.text()).toContain("harness-dashboard");
    expect(rows[0]!.text()).toContain("agents-page / 1");
  });

  it("prints «простаивает N мин» through the formatter, so a large age is grouped", () => {
    const row = mountPresence().findAll("[data-presence-rows] li")[1]!;
    expect(row.attributes("data-active")).toBe("false");
    // 1440 minutes is `1 440` with the catalogue's no-break space.
    expect(row.text()).toContain(`простаивает ${num(1440, 0)} мин`);
    expect(num(1440, 0)).toBe("1\u00a0440");
    // An idle row stays visible with its age (R2.3).
    expect(row.text()).toContain("reviewer");
  });

  it("keeps a session with an unknown age and prints the formatter's dash, never a sentence", () => {
    const row = mountPresence().findAll("[data-presence-rows] li")[2]!;
    expect(row.attributes("data-active")).toBe("false");
    // The words still say what the block said (idle); only the number it does
    // not have becomes the dash, and it is `num`'s own dash.
    expect(row.find(".agents-presence__state").text()).toBe(`простаивает ${DASH} мин`);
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
    expect(row!.find(".agents-presence__state").text()).toBe(`работает · ${DASH} мин`);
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

  it("prints «(catalog)» as it arrived, as a named line rather than a gap", () => {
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

describe("AgentsPresence: the states", () => {
  it("says the journal is empty when the block has no rows", () => {
    const empty = mountPresence({ presence: { thresholdMinutes: 10, rows: [], matrix: [] } });
    expect(empty.find("[data-presence-empty]").text()).toBe("Журнал пуст: ни одной сессии.");
    expect(empty.find("[data-presence-rows]").exists()).toBe(false);
  });

  it("says it is reading while the block has not arrived", () => {
    const loading = mountPresence({ presence: undefined, state: "loading" });
    expect(loading.attributes("data-presence-state")).toBe("loading");
    expect(loading.text()).toContain("Читаю журнал…");
    expect(loading.find("[data-presence-rows]").exists()).toBe(false);
  });

  it("says the journal is unavailable, with the code, when the block failed", () => {
    const failed = mountPresence({ presence: undefined, state: "failed", errorCode: "collector_failed" });
    expect(failed.attributes("data-presence-state")).toBe("failed");
    expect(failed.text()).toContain("Журнал недоступен.");
    expect(failed.find("[data-block-error]").attributes("data-block-error")).toBe("collector_failed");
    // A failure is never spelled as "empty".
    expect(failed.text()).not.toContain("Журнал пуст");
  });
});
