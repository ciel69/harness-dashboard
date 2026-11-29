// Owner test for `widgets/otel-session-list` (redesign-observability R12.5).
//
// One `it` per state the section must distinguish, because they are the
// acceptance: a list that renders the same sentence for "no sessions in this
// window", "the stack is down" and "the catalogue never measured a session_id"
// tells the reader nothing about which of the three happened.
//
// The rows are checked as a link contract: every row with an id is an
// `<a href="#/session/<id>">`, a row without one is text - `#/session/` is not a
// route, so a link there would be a door painted on a wall.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { seriesMap, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";

import OtelSessionList, { SESSION_LIST_LIMIT, sessionRowsOf } from "./OtelSessionList.vue";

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

const RANGE: Range = { start: 1000, end: 4600, step: 60 };
const WINDOW = "6 ч";

/** The measured catalog with `session_id` on the session counter, as it is. */
const LISTABLE: SeriesMap = seriesMap;

/** The same catalog with the counter stripped of the label and of its state. */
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

  it("empty: names the window instead of printing a zero", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(matrix());
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("empty");
    expect(wrapper.text()).toContain("Нет сессий за окно 6 ч");
    // The sentence is about the window, not about the catalogue.
    expect(wrapper.text()).not.toContain("нет метки");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("empty: a list of sessions that all moved zero is not a table of zeros", async () => {
    // Measured 2026-11-29 on the live stack: 67 sessions, every `increase()`
    // over the window zero. The old table printed 67 rows with `0` in the
    // events column, which reads as a measurement nobody made.
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix(
        { metric: { session_id: "ses_a" }, values: [[1000, "0"], [1060, "0"]] },
        { metric: { session_id: "ses_b" }, values: [[1000, "0"]] },
      ),
    );
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("empty");
    expect(wrapper.text()).toContain("Нет сессий за окно 6 ч");
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("ses_a");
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
    // and the negative would still "pass" on the guard. This way the call is
    // counted and, if it ever happens, fails loudly instead of leaving the test.
    const spy = vi
      .spyOn(api, "otelQueryRange")
      .mockRejectedValue(new api.OtelUnavailableError("no label should ever ask", 0));
    const wrapper = mountList(LABELLESS);
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("noLabel");
    expect(wrapper.text()).toContain("В каталоге метрик нет метки session_id");
    expect(spy).not.toHaveBeenCalled();
  });

  it("ok: one row per session id, each a link to #/session/<id>", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix(
        { metric: { session_id: "ses_a" }, values: [[1000, "2"], [1060, "3"]] },
        { metric: { session_id: "ses_b" }, values: [[1000, "1"]] },
      ),
    );
    const wrapper = mountList();
    await settle();

    expect(wrapper.attributes("data-session-state")).toBe("ok");
    const links = wrapper.findAll("a.session-row");
    expect(links).toHaveLength(2);
    // Ordered by events over the window: ses_a carries 5, ses_b carries 1.
    expect(links[0]!.text()).toBe("ses_a");
    expect(links[0]!.attributes("href")).toBe("#/session/ses_a");
    expect(links[1]!.attributes("href")).toBe("#/session/ses_b");
    expect(wrapper.text()).toContain("Событий");
  });

  it("an empty session_id is a line of text, never a link", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(
      matrix(
        { metric: { session_id: "ses_a" }, values: [[1000, "4"]] },
        { metric: { session_id: "" }, values: [[1000, "2"]] },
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

  it("leaves a session that moved zero out of the table", () => {
    // A row is a measurement of events in the window; a total of zero is the
    // window saying nothing happened, not a session with an empty column.
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "quiet" }, values: [[1, "0"], [2, "0"]] },
        { metric: { session_id: "loud" }, values: [[1, "3"]] },
      ],
      unlabeled,
    );
    expect(rows.map((row) => row.id)).toEqual(["loud"]);
  });

  it("orders by events and then by id, so two reads of one window agree", () => {
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "b" }, values: [[1, "2"]] },
        { metric: { session_id: "a" }, values: [[1, "2"]] },
        { metric: { session_id: "c" }, values: [[1, "9"]] },
      ],
      unlabeled,
    );
    expect(rows.map((row) => row.id)).toEqual(["c", "a", "b"]);
  });

  it("caps the list at SESSION_LIST_LIMIT rows", () => {
    const many = Array.from({ length: SESSION_LIST_LIMIT + 1 }, (_, index) => ({
      metric: { session_id: `ses_${String(index).padStart(3, "0")}` },
      values: [[1, "1"]] as Array<[number, string]>,
    }));
    const rows = sessionRowsOf(many, unlabeled);
    expect(rows).toHaveLength(SESSION_LIST_LIMIT);
  });

  it("encodes an id that carries a slash, so the route still receives one segment", () => {
    const rows = sessionRowsOf([{ metric: { session_id: "a/b" }, values: [[1, "1"]] }], unlabeled);
    expect(rows[0]!.href).toBe("#/session/a%2Fb");
  });

  it("skips a series with no finite point rather than printing a zero", () => {
    const rows = sessionRowsOf(
      [
        { metric: { session_id: "ses_a" }, values: [[1, "abc"]] },
        { metric: { session_id: "ses_b" }, values: [[1, "3"]] },
      ],
      unlabeled,
    );
    expect(rows.map((row) => row.id)).toEqual(["ses_b"]);
  });
});
