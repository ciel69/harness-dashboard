// Owner test for `widgets/otel-session-list` (redesign-observability R12.5).
//
// One `it` per state the section must distinguish, because they are the
// acceptance: a list that renders the same sentence for "no session started in
// this window", "the stack is down" and "the catalogue never measured a
// session_id" tells the reader nothing about which of the three happened.
//
// The rows are checked as a link contract: every row with an id is an
// `<a href="#/session/<id>">`, a row without one is text - `#/session/` is not a
// route, so a link there would be a door painted on a wall.
//
// The row rule is the correction of 2026-11-29: a row is a session that
// **started inside the window** - its series' first sample comes after the
// window's first step. `increase` over the session counter answered zero for
// every session (each series is created at `1` and never increments), so the
// old list said "no sessions" over 56 that had started.

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { seriesMap, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";

import OtelSessionList, { SESSION_LIST_LIMIT } from "./OtelSessionList.vue";
import { sessionRowsOf, startedCountOf } from "./model/rows";

/**
 * Three sentences this widget reads from the sessions view's catalogue by key
 * (`obs.sessions.loading`, `obs.sessions.unavailable`, `obs.sessions.unlabeled`):
 * `design.md` names them there and forbids a second spelling here, and the app
 * registers every catalogue in one walk before the first render. A slice test
 * may not import that file (FSD, R2.3), so the values are registered with the
 * words the catalogue carries.
 */
registerMessages("ru", {
  "obs.sessions.loading": "загрузка…",
  "obs.sessions.unavailable": "метрики недоступны",
  "obs.sessions.unlabeled": "без метки",
});
registerMessages("en", {
  "obs.sessions.loading": "loading…",
  "obs.sessions.unavailable": "metrics unavailable",
  "obs.sessions.unlabeled": "unlabeled",
});

/** The window's end: 12:55 UTC, 15:55 in Moscow. */
const END = 1_795_956_900;
const START = END - 3600;
const RANGE: Range = { start: START, end: END, step: 90 };
const WINDOW = "1 ч";

const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  process.env.TZ = "Europe/Moscow";
});

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
});

/** The measured catalog with `session_id` on the session counter, as it is. */
const LISTABLE: SeriesMap = seriesMap;

/** The same catalog with the counter stripped of the label. */
const LABELLESS: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    sessionCount: {
      ...seriesMap.series.sessionCount,
      labels: seriesMap.series.sessionCount.labels.filter((label) => label !== "session_id"),
    },
  },
};

function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

function mountList(catalog: SeriesMap = LISTABLE): VueWrapper {
  return mount(OtelSessionList, {
    props: { range: ref({ ...RANGE }), catalog, windowLabel: WINDOW },
  });
}

async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 4; i += 1) await Promise.resolve();
  await nextTick();
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("OtelSessionList: the five states", () => {
  it("loading: says it is loading while nothing has answered", async () => {
    // A promise that never settles is exactly the client's own behaviour: there
    // is no timeout, and this widget does not invent one.
    vi.spyOn(api, "otelQueryRange").mockImplementation(() => new Promise(() => {}));
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("loading");
    expect(wrapper.text()).toContain("загрузка…");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("empty: names the window when no session started in it", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(matrix());
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("empty");
    expect(wrapper.text()).toContain("Нет сессий за окно 1 ч");
    // The sentence is about the window, not about the catalogue.
    expect(wrapper.text()).not.toContain("нет метки");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("empty: sessions that were already running at the window's start are not rows", async () => {
    // Measured 2026-11-29: the counter is one series per session, present from
    // its start; a series sampled at the window's first step began before it.
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix({ metric: { session_id: "ses_old" }, values: [[START, "1"], [END, "1"]] }),
    );
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("empty");
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("ses_old");
  });

  it("unavailable: says the metrics are unavailable, and never «нет данных»", async () => {
    vi.spyOn(api, "otelQueryRange").mockRejectedValue(
      new api.OtelUnavailableError("/api/otel/query_range answered 502", 502),
    );
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("unavailable");
    expect(wrapper.text()).toContain("метрики недоступны");
    expect(wrapper.text()).not.toContain("Нет сессий");
  });

  it("noLabel: says the catalogue has no session_id, and asks nothing", async () => {
    // `mockRejectedValue`, not a bare spy: a bare `spyOn` calls through to the
    // real client, so a regression that started asking would reach the network
    // and the negative would still "pass" on the guard.
    const spy = vi
      .spyOn(api, "otelQueryRange")
      .mockRejectedValue(new api.OtelUnavailableError("no label should ever ask", 0));
    const wrapper = mountList(LABELLESS);
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("noLabel");
    expect(wrapper.text()).toContain("В каталоге метрик нет метки session_id");
    expect(spy).not.toHaveBeenCalled();
  });

  it("ok: one row per session that started in the window, each a link, newest first", async () => {
    const spy = vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix(
        // Started 20 minutes into the window.
        { metric: { session_id: "ses_old" }, values: [[START, "1"], [END, "1"]] },
        { metric: { session_id: "ses_a" }, values: [[START + 1200, "1"], [END, "1"]] },
        { metric: { session_id: "ses_b" }, values: [[END, "1"]] },
      ),
    );
    const wrapper = mountList();
    await settle();

    // The query is the counter itself, not `increase` over one step.
    expect(spy.mock.calls[0]![0]).toBe("sum by (session_id) (claude_code_session_count_total)");

    expect(wrapper.attributes("data-session-state")).toBe("ok");
    const links = wrapper.findAll("a.session-row");
    expect(links).toHaveLength(2);
    // Newest first: ses_b is sampled at the window's end, ses_a 20 minutes in.
    expect(links[0]!.text()).toBe("ses_b");
    expect(links[0]!.attributes("href")).toBe("#/session/ses_b");
    expect(links[1]!.text()).toBe("ses_a");
    // The start is the reader's own clock, in the zone this file pins.
    const cells = wrapper.findAll("tbody tr td:last-child").map((cell) => cell.text());
    expect(cells).toEqual(["15:55", "15:15"]);
    expect(wrapper.find("[data-sessions-list-caption]").text()).toBe(
      "начались за 1 ч · строк: 2 из 2",
    );
  });

  it("an empty session_id is a line of text, never a link", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix(
        { metric: { session_id: "ses_a" }, values: [[END, "1"]] },
        { metric: { session_id: "" }, values: [[END, "1"]] },
      ),
    );
    const wrapper = mountList();
    await settle();

    const unlabeled = wrapper.find("[data-session-unlabeled]");
    expect(unlabeled.exists()).toBe(true);
    expect(unlabeled.text()).toBe("без метки");
    expect(unlabeled.element.tagName).toBe("SPAN");
    // Exactly one door in the table, and it belongs to the session with an id.
    expect(wrapper.findAll("a.session-row")).toHaveLength(1);
  });
});

describe("OtelSessionList: the row contract", () => {
  const unlabeled = "без метки";
  const WINDOW_START = 1000;

  it("keeps only the sessions that started after the window's first step", () => {
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "before" }, values: [[WINDOW_START, "1"], [2000, "1"]] },
        { metric: { session_id: "inside" }, values: [[1500, "1"], [2000, "1"]] },
      ],
      WINDOW_START,
      unlabeled,
      SESSION_LIST_LIMIT,
    );
    expect(rows.map((row) => row.id)).toEqual(["inside"]);
  });

  it("orders by start, newest first, and then by id, so two reads of one window agree", () => {
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "b" }, values: [[1500, "1"]] },
        { metric: { session_id: "a" }, values: [[1500, "1"]] },
        { metric: { session_id: "c" }, values: [[1900, "1"]] },
      ],
      WINDOW_START,
      unlabeled,
      SESSION_LIST_LIMIT,
    );
    expect(rows.map((row) => row.id)).toEqual(["c", "a", "b"]);
  });

  it("caps the list at SESSION_LIST_LIMIT rows", () => {
    const many = Array.from({ length: SESSION_LIST_LIMIT + 1 }, (_, index) => ({
      metric: { session_id: `ses_${String(index).padStart(3, "0")}` },
      values: [[1500 + index, "1"]] as Array<[number, string]>,
    }));
    const rows = sessionRowsOf(many, WINDOW_START, unlabeled, SESSION_LIST_LIMIT);
    expect(rows).toHaveLength(SESSION_LIST_LIMIT);
    // The cap keeps the newest, not the first alphabetically.
    expect(rows[0]!.id).toBe(`ses_${String(SESSION_LIST_LIMIT).padStart(3, "0")}`);
    // ...and the panel can still say how many started, which is what the
    // caption prints after the cap.
    expect(startedCountOf(many, WINDOW_START)).toBe(SESSION_LIST_LIMIT + 1);
  });

  it("encodes an id that carries a slash, so the route still receives one segment", () => {
    const rows = sessionRowsOf(
      [{ metric: { session_id: "a/b" }, values: [[1500, "1"]] }],
      WINDOW_START,
      unlabeled,
      SESSION_LIST_LIMIT,
    );
    expect(rows[0]!.href).toBe("#/session/a%2Fb");
  });

  it("skips a series with no readable point rather than printing a start it does not have", () => {
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "ses_a" }, values: [[1500, "abc"]] },
        { metric: { session_id: "ses_b" }, values: [[1500, "1"]] },
      ],
      WINDOW_START,
      unlabeled,
      SESSION_LIST_LIMIT,
    );
    expect(rows.map((row) => row.id)).toEqual(["ses_b"]);
  });
});
