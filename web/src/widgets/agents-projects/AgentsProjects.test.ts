// Owner test for `widgets/agents-projects` (`agents-page` R5.1-R5.2, R4.4).
//
// The acceptance is a grid read off the printed cells:
//
//   * the column order is the block's own, so two builds of unchanged sessions
//     print the same table - the widget pivots and never sorts;
//   * a cell carries the pair's session count and, only when `live > 0`, the
//     live mark with its own number - the mark is a dot **and** a count, never
//     a colour alone;
//   * a pair the block did not name prints the dash, not a zero;
//   * `(catalog)` is a column like any other and stays where it arrived.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mount, type DOMWrapper, type VueWrapper } from "@vue/test-utils";

import { setLanguage } from "@/shared/i18n";
import { DASH, int } from "@/shared/lib";

import AgentsProjects from "./AgentsProjects.vue";

/** `summary.presence.matrix` as `views/presence.py:_matrix` writes it. */
const MATRIX = [
  { agent: "ui-polisher", repo: "harness-dashboard", sessions: 1200, live: 2 },
  { agent: "ui-polisher", repo: "(catalog)", sessions: 3, live: 0 },
  { agent: "backend", repo: "harness-dashboard", sessions: 5, live: 0 },
  { agent: null, repo: "(catalog)", sessions: 1, live: 1 },
];

let wrapper: VueWrapper | null = null;

function mountMatrix(props: Record<string, unknown> = {}): VueWrapper {
  wrapper = mount(AgentsProjects, {
    props: { matrix: MATRIX, state: "loaded", errorCode: null, ...props },
  });
  return wrapper;
}

/** One row's cells, in column order. */
function cellsOf(agent: string): DOMWrapper<HTMLTableCellElement>[] {
  return wrapper!.find(`tbody tr[data-agent="${agent}"]`).findAll("td");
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

describe("AgentsProjects: the grid", () => {
  it("prints one column per project in the block's order, «(catalog)» included", () => {
    mountMatrix();
    const headers = wrapper!.findAll("thead th").map((th) => th.text());
    expect(headers).toEqual(["Агент", "harness-dashboard", "(catalog)"]);
    // Three agents, one row each, in the block's order.
    const agents = wrapper!.findAll("tbody th").map((th) => th.text());
    expect(agents).toEqual(["ui-polisher", "backend", DASH]);
    expect(wrapper!.find("[data-projects-hint]").text()).toBe("в клетке: сессий · живых");
  });

  it("prints the pair's session count through the formatter", () => {
    mountMatrix();
    const cell = cellsOf("ui-polisher")[0]!;
    expect(cell.find(".agents-projects__sessions").text()).toBe(int(1200));
    expect(cell.find(".agents-projects__sessions").text()).toBe("1\u00a0200");
  });

  it("marks a cell with live activity by a dot and its count, not by colour alone", () => {
    mountMatrix();
    const live = cellsOf("ui-polisher")[0]!;
    expect(live.attributes("data-live")).toBe("true");
    expect(live.find(".agents-projects__live-count").text()).toBe(int(2));
    expect(live.find(".agents-projects__live").attributes("title")).toBe("живых сессий: 2");
    expect(live.find(".agents-projects__dot").exists()).toBe(true);
    // A pair with no live session carries no mark at all.
    const quiet = cellsOf("ui-polisher")[1]!;
    expect(quiet.attributes("data-live")).toBe("false");
    expect(quiet.find(".agents-projects__live").exists()).toBe(false);
    expect(quiet.find(".agents-projects__sessions").text()).toBe("3");
  });

  it("prints the dash for a pair the block did not name, never a zero", () => {
    mountMatrix();
    // backend has only `harness-dashboard`; its `(catalog)` cell does not exist.
    const absent = cellsOf("backend")[1]!;
    expect(absent.attributes("data-live")).toBe("false");
    expect(absent.text()).toBe(DASH);
    expect(absent.text()).not.toContain("0");
    // The null-agent row is its own row, printed with the dash, not dropped.
    const noAgent = wrapper!.find('tbody tr[data-agent=""]');
    expect(noAgent.exists()).toBe(true);
    expect(noAgent.find("th").text()).toBe(DASH);
    expect(noAgent.findAll("td")[1]!.text()).toContain("1");
  });
});

describe("AgentsProjects: the states", () => {
  it("says the matrix is empty when the block has no pairs", () => {
    const empty = mountMatrix({ matrix: [] });
    expect(empty.find("[data-projects-empty]").text()).toBe(
      "Матрица пуста: ни одной пары «агент × проект».",
    );
    expect(empty.find("table").exists()).toBe(false);
  });

  it("says it is reading while the presence block has not arrived", () => {
    const loading = mountMatrix({ matrix: undefined, state: "loading" });
    expect(loading.attributes("data-projects-state")).toBe("loading");
    expect(loading.text()).toContain("Читаю карту проектов…");
  });

  it("says the map is unavailable, with the code, when the block failed", () => {
    const failed = mountMatrix({ matrix: undefined, state: "failed", errorCode: "collector_failed" });
    expect(failed.attributes("data-projects-state")).toBe("failed");
    expect(failed.text()).toContain("Карта проектов недоступна.");
    expect(failed.find("[data-block-error]").attributes("data-block-error")).toBe("collector_failed");
    expect(failed.text()).not.toContain("Матрица пуста");
  });
});
