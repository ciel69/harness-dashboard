// Owner test for the «Evals» page on `/api/live` (live-dashboard task 14): the
// page draws from the two blocks it declares (`evals.runs`, `evals.setup`) and
// from `meta.shell`, which the shell subscribes on every route. The cases:
//
//   * the golden board, fed as block frames, renders the same page the
//     `frontend-vue` slice rendered - one run, one pass, no run button, no
//     picker - and `allowRun`/`sources.evals` come from `meta.shell`;
//   * the run button exists only once a `meta.shell` frame says `allowRun`
//     (requirement 5.9: the page does not wait for a board, it reads frames);
//   * the golden's `<volatile>` `orcaSpaces`/`evalTasks` read as an empty list
//     (Requirement 9.5's negative), while a spaces block that is neither an
//     array nor the sentinel keeps the legacy "restart serve.py" sentence;
//   * `evals = []` draws the empty state with the command, not a broken
//     matrix, and a page with no blocks at all stays upright;
//   * the run block rides `useEvalRun`: the one button POSTs the legacy body,
//     progress shows, cancel posts, a terminal frame ends the wait, and the
//     settled panel carries the output plus the Orca note read off the frames
//     the socket delivered - no snapshot read happens for this route;
//   * the matrix counts a regression only as a pass followed by a fail;
//   * Judge & write and Close space go through the same run, and the close
//     note follows the `evals.setup` frame that moved the space.
//
// The store is seeded the way the shell seeds it: `applyBoot`/`applyBlock` -
// a migrated page's data is block data (requirement 7.2). No `fetch` is
// stubbed: a board read here would fail the case, which is exactly the
// contract.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { nextTick } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { requestJson, subscribeJobs } from "@/shared/api";
import { useAppState, type StatePayload } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";

import goldenRaw from "@golden/state.json?raw";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";
import EvalsPage from "./EvalsPage.vue";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  requestJson: vi.fn(),
  subscribeJobs: vi.fn(),
}));

/**
 * `num` wrapped, so the pass-rate case can prove the header reaches the
 * template through the formatter. A rate is a percentage bounded to 0-100, so
 * the formatted string cannot differ from the raw one; the call is the evidence
 * that the raw interpolation is gone.
 */
const numSpy = vi.hoisted(() => vi.fn());

vi.mock("@/shared/lib", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/lib")>();
  numSpy.mockImplementation(actual.num);
  return { ...actual, num: numSpy };
});

/** The golden board, parsed once: 200 KB of JSON is data here, not a literal type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** The golden board as a record, which is how its blocks are cut up. */
type Board = Record<string, unknown>;

/** The legacy dictionary, read as data: `app/` sits above a page and may not be imported. */
function legacyTable(locale: "en" | "ru"): Record<string, string> {
  const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
  return JSON.parse(fs.readFileSync(path.join(webSrc, "shared", "i18n", `legacy.${locale}.json`), "utf8"));
}

registerMessages("en", { ...legacyTable("en"), ...pageEn });
registerMessages("ru", { ...legacyTable("ru"), ...pageRu });

type Subscriber = (payload: unknown) => void;

/** The `job` callback the run feature registered; `null` before it did. */
let subscriber: Subscriber | null = null;
const unsubscribe = vi.fn();
const posted = vi.mocked(requestJson);

/** One embedded block: what the boot payload and a live frame both carry. */
interface BlockChain {
  revision: number;
  at: string;
  data: Board;
  stale: boolean;
}

/** The instant every seeded block is stamped with. */
const AT = "2026-11-20T12:00:00Z";

/**
 * The three blocks the page reads, each carrying the paths the design's
 * registry table gives it: `meta.shell` has `allowRun` and `sources`,
 * `evals.runs` the run rows and `summary.evals`, `evals.setup` the picker and
 * the Orca spaces.
 */
function blocksOf(board: Board): Record<string, BlockChain> {
  const sources = (board["sources"] as Board | undefined) ?? {};
  const summary = (board["summary"] as Board | undefined) ?? {};
  return {
    "meta.shell": {
      revision: 1,
      at: AT,
      stale: false,
      data: { allowRun: board["allowRun"], sources },
    },
    "evals.runs": {
      revision: 2,
      at: AT,
      stale: false,
      data: { evals: board["evals"] ?? [], summary: { evals: summary["evals"] } },
    },
    "evals.setup": {
      revision: 3,
      at: AT,
      stale: false,
      data: { evalTasks: board["evalTasks"], orcaSpaces: board["orcaSpaces"] },
    },
  };
}

/** Plays one `job` frame into the feature's subscription, the way the stream would. */
function feed(payload: unknown): void {
  if (subscriber === null) throw new Error("useEvalRun registered no job subscriber");
  subscriber(payload);
}

/** The mounted wrappers `afterEach` unmounts, so no watcher outlives a test. */
const mounted: VueWrapper[] = [];

/** Mounts the page over one board, seeded as block data; `skip` drops a block. */
function mountEvals(payload: Board | null, skip: readonly string[] = []): VueWrapper {
  const pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  if (payload !== null) {
    const blocks = blocksOf(payload);
    for (const id of skip) delete blocks[id];
    board.applyBoot({ v: 1, builtAt: AT, stale: false, blocks });
  }
  const wrapper = mount(EvalsPage, { global: { plugins: [pinia] } });
  mounted.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  setLanguage("en");
  subscriber = null;
  unsubscribe.mockReset();
  posted.mockReset();
  vi.mocked(subscribeJobs).mockReset();
  vi.mocked(subscribeJobs).mockImplementation((callback: Subscriber) => {
    subscriber = callback;
    return unsubscribe;
  });
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the golden board, from block frames", () => {
  it("renders one run with no run button (allowRun false), and the volatile spaces read as an empty list", () => {
    const wrapper = mountEvals(golden as Board);
    const text = wrapper.text();

    // The run panel: one recorded run, runs closed, nothing to pick.
    expect(text).toContain("1 run(s) recorded");
    expect(wrapper.find(".run-main").exists()).toBe(false);
    expect(text).toContain("Runs are disabled");
    expect(wrapper.findAll("select.run-task option").length).toBe(0);

    // The matrix: the golden's single pass, spelled as the legacy page did.
    expect(text).toContain("1 runs · 1 rows · 1 tasks · no regressions");
    expect(wrapper.find("th.run").text()).toContain("run_demo");
    expect(wrapper.find("th.run .run-date").text()).toContain("100% pass");
    const cell = wrapper.find('[data-task="1.1"] td.cell-pass');
    expect(cell.text()).toContain("pass");
    expect(cell.find(".mins").text()).toBe("12,5m");
    expect(cell.attributes("title")).toBe("1.1 @ run_demo: pass, 12,5 min");

    // `<volatile>` spaces: the page renders, the list is empty, no rows.
    expect(text).toContain("No Orca space for the fixture: nothing to clean up.");
    expect(wrapper.find(".spaces-table").exists()).toBe(false);

    // `sources.evals` comes from `meta.shell`: the empty state names the
    // fixture file when there is nothing to draw.
    const none = mountEvals({ evals: [], orcaSpaces: [], evalTasks: [], allowRun: false, sources: golden["sources"] });
    expect(none.text()).toContain("No eval runs recorded");

    // The Advanced commands keep the legacy argv spellings.
    expect(text).toContain("powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1 -Control");
  });

  it("takes the run switch from the meta.shell frame, not from the page's own block", async () => {
    // No `meta.shell` yet: the dashboard has said nothing, so no button exists.
    const wrapper = mountEvals(
      { evals: [], orcaSpaces: [], evalTasks: ["1.1"], allowRun: true },
      ["meta.shell"],
    );
    expect(wrapper.find(".run-main").exists()).toBe(false);
    expect(wrapper.text()).toContain("Runs are disabled");

    // The shell's frame lands with `allowRun: true`: the button appears.
    useAppState().applyBlock({
      type: "block",
      block: "meta.shell",
      revision: 11,
      at: "2026-11-20T12:01:00Z",
      data: { allowRun: true, sources: {} },
    });
    await flushPromises();
    expect(wrapper.find(".run-main").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("Runs are disabled");
    expect(wrapper.text()).toContain("One click: dispatch a worker");
  });
});

describe("the negatives", () => {
  it("shows the empty state when no run is recorded, over a board with no summary", () => {
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: [], allowRun: false });
    const text = wrapper.text();
    expect(text).toContain("0 run(s) recorded");
    expect(text).toContain("no runs");
    expect(text).toContain("No eval runs recorded");
    expect(text).toContain("Until evals.jsonl holds two runs of the same task");
    expect(text).toContain("powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1 -Live -Record");
    expect(wrapper.find(".matrix").exists()).toBe(false);
  });

  it("keeps the legacy stale sentence for a spaces block that is neither an array nor the sentinel", () => {
    const wrapper = mountEvals({ evals: [], orcaSpaces: "not-an-array", evalTasks: [], allowRun: false });
    expect(wrapper.text()).toContain("This page is newer than the running server");
    expect(wrapper.find(".spaces-table").exists()).toBe(false);
  });

  it("stays upright with no block at all and draws the empty states", () => {
    const wrapper = mountEvals(null);
    expect(wrapper.text()).toContain("No eval runs recorded");
    expect(wrapper.find(".matrix").exists()).toBe(false);
    expect(wrapper.find(".run-main").exists()).toBe(false);
  });
});

describe("the matrix", () => {
  it("counts a regression only as a pass followed by a fail on the same task", () => {
    const payload: Board = {
      allowRun: false,
      evalTasks: ["1.1"],
      orcaSpaces: [],
      evals: [
        {
          run: "run_a",
          task: "1.1",
          result: "pass",
          minutes: 12.5,
          credits: null,
          atParsed: "2026-11-01T10:00:00+00:00",
        },
        {
          run: "run_b",
          task: "1.1",
          result: "fail",
          minutes: 30,
          credits: 0.5,
          atParsed: "2026-11-02T10:00:00+00:00",
        },
      ],
    };
    const wrapper = mountEvals(payload);
    const text = wrapper.text();
    expect(text).toContain("2 runs · 2 rows · 1 tasks · 1 regression(s)");

    // The run_b cell is the regression: the pill, the minutes, the tooltip.
    const cell = wrapper.find('[data-task="1.1"] td.cell-regression');
    expect(cell.text()).toContain("▼ fail");
    expect(cell.find(".mins").text()).toBe("30,0m");
    expect(cell.attributes("title")).toBe(
      "1.1 @ run_b: fail, 30,0 min, 0,500\u00a0\u20bd — regression (pass then fail)",
    );

    // The pass cell before it stays a plain pass.
    expect(wrapper.find('[data-task="1.1"] td.cell-pass').text()).toContain("pass");

    // The regressions table names the task, the run and the cost.
    expect(wrapper.findAll("tbody")[1].text()).toContain("1.1");
    expect(wrapper.findAll("tbody")[1].text()).toContain("run_b");
    expect(wrapper.findAll("tbody")[1].text()).toContain("0,500");
  });

  it("prints a pass rate that is not 100 through the number formatter", () => {
    // Seven passes and three fails in one run: 70%. A percentage groups nothing,
    // so the header string is the same either way - what the case pins is that
    // the rate reaches the sentence as `num(rate, 0)`, not as a raw number.
    const payload: Board = {
      allowRun: false,
      evalTasks: [],
      orcaSpaces: [],
      evals: Array.from({ length: 10 }, (_, index) => ({
        run: "run_a",
        task: `t${index}`,
        result: index < 7 ? "pass" : "fail",
        minutes: 1,
        credits: null,
        atParsed: "2026-11-01T10:00:00+00:00",
      })),
    };
    numSpy.mockClear();
    const wrapper = mountEvals(payload);

    expect(wrapper.find("th.run .run-date").text()).toContain("70% pass");
    expect(numSpy).toHaveBeenCalledWith(70, 0);
  });
});

describe("the run block", () => {
  it("posts only on the second click, then cancel, and the frame ends the wait with output and the Orca note", async () => {
    posted.mockResolvedValueOnce({ jobId: "job-9" });
    // The cancel call gets its own answer, the way the endpoint answers it.
    posted.mockResolvedValueOnce({});
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: ["1.1"], allowRun: true });

    const button = wrapper.find(".run-main");
    expect(button.exists()).toBe(true);
    expect(button.attributes("data-step")).toBe("idle");

    // R14.2: the first click asks, it does not spend.
    await button.trigger("click");
    expect(posted).not.toHaveBeenCalled();
    expect(wrapper.find(".run-main").attributes("data-step")).toBe("confirm");
    expect(wrapper.text()).toContain("Confirm: this spends money");
    expect(wrapper.text()).toContain("The amount appears in the matrix after the run");

    // The second click is the order.
    await wrapper.find(".run-main").trigger("click");
    expect(posted).toHaveBeenCalledWith("/api/eval-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "run", task: "1.1", record: true }),
    });

    // The POST answer lands (the job id the cancel needs), progress shows.
    await flushPromises();
    expect(wrapper.text()).toContain("running…");
    await wrapper.find(".run-live .btn").trigger("click");
    expect(posted).toHaveBeenCalledWith("/api/eval-job/job-9/cancel", { method: "POST" });

    feed({ id: "job-9", state: "finished", exitCode: 0, ok: true, output_tail: "all good" });
    await flushPromises();
    await flushPromises();

    const panel = wrapper.find(".run-result");
    expect(panel.attributes("data-state")).toBe("ok");
    expect(panel.text()).toContain("exit 0");
    expect(panel.text()).toContain("all good");
    // The Orca note, read off the frames the socket delivered.
    expect(panel.text()).toContain("no space appeared for 1.1");
    // The wait is over: no progress line, no stop button.
    expect(wrapper.find(".run-progress").exists()).toBe(false);
    expect(wrapper.find(".run-live").exists()).toBe(false);
  });

  it("judges a dispatched cell through the same run and explains a worktree that is gone", async () => {
    posted.mockResolvedValueOnce({ jobId: "job-j" });
    const wrapper = mountEvals({
      evals: [
        {
          run: "run_a",
          task: "2.1",
          result: "pass",
          minutes: 10,
          credits: null,
          atParsed: "2026-11-01T10:00:00+00:00",
        },
      ],
      orcaSpaces: [{ task: "2.1", key: "demo/2.1", status: "dispatched", exists: true, path: "C:/wt/demo-2-1" }],
      evalTasks: ["2.1"],
      allowRun: true,
    });

    // The dispatched column: the chip and the judge button on an existing worktree.
    const dispatchCell = wrapper.find('[data-task="2.1"] .dispatch-cell');
    expect(dispatchCell.find(".chip-blue").text()).toBe("running");
    expect(dispatchCell.find(".judge-btn").exists()).toBe(true);

    await dispatchCell.find(".judge-btn").trigger("click");
    expect(posted).toHaveBeenCalledWith("/api/eval-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "check", task: "2.1", record: true }),
    });

    // A judge on a lost worktree fails: the panel says what to do instead.
    feed({ id: "job-j", state: "finished", exitCode: 2, ok: false, output_tail: "the worker worktree is gone" });
    await flushPromises();
    await flushPromises();
    const panel = wrapper.find(".run-result");
    expect(panel.attributes("data-state")).toBe("fail");
    expect(panel.text()).toContain("the worker worktree is gone");
    expect(panel.text()).toContain("so there is nothing to judge");
  });

  it("closes an open space and follows the evals.setup frame that moved it", async () => {
    posted.mockResolvedValueOnce({ jobId: "job-c" });
    const wrapper = mountEvals({
      evals: [
        {
          run: "run_a",
          task: "3.1",
          result: "pass",
          minutes: 10,
          credits: null,
          atParsed: "2026-11-01T10:00:00+00:00",
        },
      ],
      orcaSpaces: [{ task: "3.1", key: "demo/3.1", status: "dispatched", exists: true, path: "C:/wt/demo-3-1" }],
      evalTasks: ["3.1"],
      allowRun: true,
    });

    await wrapper.find(".space-close").trigger("click");
    expect(posted).toHaveBeenCalledWith("/api/eval-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "close", task: "3.1", record: false }),
    });

    feed({ id: "job-c", state: "finished", exitCode: 0, ok: true, output_tail: "closed" });
    await flushPromises();
    await flushPromises();

    // The settle reads the spaces it holds: still open, so the note says so.
    let panel = wrapper.find(".run-result");
    expect(panel.text()).toContain("the space for 3.1 is still open");

    // The `evals.setup` frame the close caused lands: the note and the table follow.
    useAppState().applyBlock({
      type: "block",
      block: "evals.setup",
      revision: 12,
      at: "2026-11-20T12:02:00Z",
      data: {
        evalTasks: ["3.1"],
        orcaSpaces: [{ task: "3.1", key: "demo/3.1", status: "closed", exists: false, path: "C:/wt/demo-3-1" }],
      },
    });
    await flushPromises();

    panel = wrapper.find(".run-result");
    expect(panel.text()).toContain("the space for 3.1 is closed");
    // The refreshed spaces hold nothing open: the section says so, not a table.
    expect(wrapper.text()).toContain("No Orca space for the fixture: nothing to clean up.");
  });
});

describe("the data / actions skeleton (R14.1)", () => {
  it("puts the data half first, a divider between the halves, and the paid controls only in actions", () => {
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: ["1.1"], allowRun: true });

    const data = wrapper.find('[data-section="data"]');
    const actions = wrapper.find('[data-section="actions"]');
    expect(data.exists()).toBe(true);
    expect(actions.exists()).toBe(true);
    expect(
      data.element.compareDocumentPosition(actions.element) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    // The two dividers carry the catalogue's own words, in order.
    expect(wrapper.find('[data-divider="data"]').text()).toBe("Data");
    expect(wrapper.find('[data-divider="actions"]').text()).toBe("Actions");
    const divider = wrapper.find('[data-divider="actions"]').element;
    expect(data.element.compareDocumentPosition(divider) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(divider.compareDocumentPosition(actions.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // The button that spends money is not in the data half.
    expect(wrapper.find('[data-section="data"] .run-main').exists()).toBe(false);
    expect(wrapper.find('[data-section="actions"] .run-main').exists()).toBe(true);
  });

  it("keeps the space-closing control out of the data half too", () => {
    const wrapper = mountEvals({
      evals: [],
      orcaSpaces: [{ task: "1.1", key: "demo/1.1", status: "dispatched", exists: true, path: "C:/wt/demo-1-1" }],
      evalTasks: ["1.1"],
      allowRun: true,
    });
    expect(wrapper.find('[data-section="data"] .space-close').exists()).toBe(false);
    expect(wrapper.find('[data-section="actions"] .space-close').exists()).toBe(true);
  });

  it("draws both halves even when no block has arrived", () => {
    const wrapper = mountEvals(null);
    expect(wrapper.find('[data-section="data"]').exists()).toBe(true);
    expect(wrapper.find('[data-section="actions"]').exists()).toBe(true);
    expect(wrapper.find('[data-divider="actions"]').exists()).toBe(true);
  });
});

describe("the regressions panel (R13.2)", () => {
  it("is the one place a regression table lives: four headings and one row", () => {
    const wrapper = mountEvals({
      allowRun: false,
      evalTasks: [],
      orcaSpaces: [],
      evals: [
        { run: "run_a", task: "1.1", result: "pass", minutes: 12.5, credits: null, atParsed: "2026-11-01T10:00:00+00:00" },
        { run: "run_b", task: "1.1", result: "fail", minutes: 30, credits: 1234.56, atParsed: "2026-11-02T10:00:00+00:00" },
      ],
    });
    const panel = wrapper.find('[data-panel="evals-regressions"]');
    expect(panel.exists()).toBe(true);
    expect(panel.findAll("thead th").map((cell) => cell.text())).toEqual(["Task", "Run", "Minutes", "Credits"]);
    expect(panel.findAll("tbody tr")).toHaveLength(1);
    // The amount is the money formatter's digits plus the markup's single unit:
    // the model builds `moneyCell`, never `money`, so a grouped total reads
    // `1 234,56 ₽` once instead of `1 234,56 ₽ ₽` (R2.3).
    const credits = panel.find("tbody td.num:last-child");
    expect(credits.text()).toBe("1\u00a0234,56\u20bd");
    expect(credits.findAll(".unit")).toHaveLength(1);

    // The matrix panel no longer carries a second copy of it.
    const matrixPanel = wrapper.find('[data-panel="evals-matrix"]');
    expect(matrixPanel.findAll("table")).toHaveLength(1);
  });

  it("says there are no regressions in one line and draws no table", () => {
    const wrapper = mountEvals({
      allowRun: false,
      evalTasks: [],
      orcaSpaces: [],
      evals: [{ run: "run_a", task: "1.1", result: "pass", minutes: 12.5, credits: null, atParsed: "2026-11-01T10:00:00+00:00" }],
    });
    const panel = wrapper.find('[data-panel="evals-regressions"]');
    expect(panel.find("table").exists()).toBe(false);
    expect(panel.find(".empty-cell").text()).toBe("no regressions");
  });

  it("is absent until `evals.runs` arrives, and its failure frame lands on the matrix", async () => {
    const wrapper = mountEvals(null);
    expect(wrapper.find('[data-panel="evals-regressions"]').exists()).toBe(false);

    useAppState().applyError({ type: "error", block: "evals.runs", code: "collector-failed", message: "boom" });
    await flushPromises();
    expect(wrapper.find('[data-panel="evals-matrix"] [data-block-error="collector-failed"]').exists()).toBe(true);
  });
});

describe("the Orca spaces panel (R14.3)", () => {
  it("heads its table with three columns and closes a live space", async () => {
    const wrapper = mountEvals({
      evals: [],
      orcaSpaces: [{ task: "4.1", key: "demo/4.1", status: "dispatched", exists: true, path: "C:/wt/demo-4-1" }],
      evalTasks: ["4.1"],
      allowRun: true,
    });
    const panel = wrapper.find('[data-panel="evals-spaces"]');
    const headings = panel.findAll("thead th");
    expect(headings.map((cell) => cell.text())).toEqual(["task", "status", "workspace"]);
    expect(panel.findAll("tbody tr")).toHaveLength(1);
    expect(panel.find(".space-close").exists()).toBe(true);

    posted.mockResolvedValueOnce({ jobId: "job-s" });
    await panel.find(".space-close").trigger("click");
    expect(posted).toHaveBeenCalledWith("/api/eval-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "close", task: "4.1", record: false }),
    });
  });

  it("keeps no close button on a space that is already closed", () => {
    const wrapper = mountEvals({
      evals: [],
      orcaSpaces: [{ task: "4.2", key: "demo/4.2", status: "closed", exists: true, path: "C:/wt/demo-4-2" }],
      evalTasks: ["4.2"],
      allowRun: true,
    });
    const panel = wrapper.find('[data-panel="evals-spaces"]');
    expect(panel.findAll("tbody tr")).toHaveLength(1);
    expect(panel.find(".space-close").exists()).toBe(false);
  });

  it("prints the empty sentence with no table when the fixture has no space", () => {
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: [], allowRun: false });
    const panel = wrapper.find('[data-panel="evals-spaces"]');
    expect(panel.find(".spaces-table").exists()).toBe(false);
    expect(panel.find(".empty-cell").text()).toBe("No Orca space for the fixture: nothing to clean up.");
  });
});

describe("the paid run: the guard and the bill (R14.2)", () => {
  it("drops the confirmation without a request, and again when the task changes", async () => {
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: ["1.1", "2.2"], allowRun: true });

    await wrapper.find(".run-main").trigger("click");
    expect(wrapper.find(".run-cancel").exists()).toBe(true);
    await wrapper.find(".run-cancel").trigger("click");
    expect(posted).not.toHaveBeenCalled();
    expect(wrapper.find(".run-main").attributes("data-step")).toBe("idle");
    expect(wrapper.find(".run-confirm").exists()).toBe(false);

    await wrapper.find(".run-main").trigger("click");
    expect(wrapper.find(".run-main").attributes("data-step")).toBe("confirm");
    await wrapper.find("select.run-task").setValue("2.2");
    expect(wrapper.find(".run-main").attributes("data-step")).toBe("idle");
    expect(posted).not.toHaveBeenCalled();
  });

  it("prints the finished run's own amount, matched by jobId, in the matrix's formatter", async () => {
    posted.mockResolvedValueOnce({ jobId: "job-42" });
    const wrapper = mountEvals({
      evals: [
        {
          jobId: "job-42",
          run: "run_z",
          task: "1.1",
          result: "pass",
          minutes: 9,
          credits: 0.5,
          atParsed: "2026-11-03T10:00:00+00:00",
        },
      ],
      orcaSpaces: [],
      evalTasks: ["1.1"],
      allowRun: true,
    });

    await wrapper.find(".run-main").trigger("click");
    await wrapper.find(".run-main").trigger("click");
    await flushPromises();
    feed({ id: "job-42", state: "finished", exitCode: 0, ok: true, output_tail: "ok" });
    await flushPromises();
    await flushPromises();

    const panel = wrapper.find(".run-result");
    expect(panel.find(".run-cost").text()).toContain("0,500");
    expect(panel.find(".run-cost small").text()).toBe("₽");
  });

  it("prints DASH and the hint when the row carries no amount or no jobId", async () => {
    // A row with the id but a null amount.
    posted.mockResolvedValueOnce({ jobId: "job-43" });
    const nullCredits = mountEvals({
      evals: [
        { jobId: "job-43", run: "run_y", task: "1.1", result: "pass", minutes: 9, credits: null, atParsed: "2026-11-03T10:00:00+00:00" },
      ],
      orcaSpaces: [],
      evalTasks: ["1.1"],
      allowRun: true,
    });
    await nullCredits.find(".run-main").trigger("click");
    await nullCredits.find(".run-main").trigger("click");
    await flushPromises();
    feed({ id: "job-43", state: "finished", exitCode: 0, ok: true, output_tail: "ok" });
    await flushPromises();
    await flushPromises();

    let panel = nullCredits.find(".run-result");
    expect(panel.find(".run-cost").text()).toBe("—");
    expect(panel.find(".run-cost small").exists()).toBe(false);
    expect(panel.text()).toContain("The amount appears in the matrix after the run");

    // An older ledger: the row has no `jobId`, so no amount is claimed at all.
    posted.mockResolvedValueOnce({ jobId: "job-44" });
    const noJobId = mountEvals({
      evals: [
        { run: "run_x", task: "1.1", result: "pass", minutes: 9, credits: 0.7, atParsed: "2026-11-03T10:00:00+00:00" },
      ],
      orcaSpaces: [],
      evalTasks: ["1.1"],
      allowRun: true,
    });
    await noJobId.find(".run-main").trigger("click");
    await noJobId.find(".run-main").trigger("click");
    await flushPromises();
    feed({ id: "job-44", state: "finished", exitCode: 0, ok: true, output_tail: "ok" });
    await flushPromises();
    await flushPromises();

    panel = noJobId.find(".run-result");
    expect(panel.find(".run-cost").text()).toBe("—");
    expect(panel.text()).not.toContain("0,700");
    expect(panel.text()).toContain("The amount appears in the matrix after the run");
  });
});

describe("the spaces count groups through the shared formatter", () => {
  it("prints a thousand spaces as `1 234`, never `1234`", () => {
    const spaces = Array.from({ length: 1234 }, (_, index) => ({
      task: `space-${index}`,
      status: "open",
      path: `/tmp/space-${index}`,
      exists: false,
    }));
    const wrapper = mountEvals({
      evals: [],
      orcaSpaces: spaces,
      evalTasks: [],
      allowRun: false,
      sources: {},
    } as unknown as Board);
    expect(wrapper.find('[data-panel="evals-spaces"] .panel-head .muted').text()).toBe("1\u00a0234");
  });
});

describe("the counters a sentence carries group through the shared formatter", () => {
  it("prints a thousand regressions as `1 234 regression(s)` in the meta line", () => {
    // One regression per task: a pass in the first run, a fail in the second.
    const evals = Array.from({ length: 1234 }, (_, index) => [
      {
        run: "run_pass",
        task: `task-${index}`,
        result: "pass",
        minutes: 1,
        credits: null,
        atParsed: "2026-11-01T10:00:00+00:00",
      },
      {
        run: "run_fail",
        task: `task-${index}`,
        result: "fail",
        minutes: 2,
        credits: null,
        atParsed: "2026-11-02T10:00:00+00:00",
      },
    ]).flat();

    const wrapper = mountEvals({ evals, orcaSpaces: [], evalTasks: [], allowRun: false });
    expect(wrapper.text()).toContain("1\u00a0234 regression(s)");
  });

  it("prints the seconds of a run in flight and of its outcome grouped", async () => {
    // Only the clock and the page's own ticker are faked: `flushPromises` still
    // needs a real `setImmediate`, and the feature's poll deadline stays real.
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-11-20T12:00:00Z"));
    posted.mockResolvedValueOnce({ jobId: "job-slow" });
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: ["1.1"], allowRun: true });

    await wrapper.find(".run-main").trigger("click");
    await wrapper.find(".run-main").trigger("click");
    await flushPromises();
    expect(wrapper.find(".run-progress").text()).toBe("running\u2026");

    // 1 234 s on the clock: the progress line is a sentence too, and its number
    // goes through the formatter before the template interpolates it.
    vi.advanceTimersByTime(1234000);
    await nextTick();
    expect(wrapper.find(".run-progress").text()).toBe("running\u2026 1\u00a0234 s");

    feed({ id: "job-slow", state: "finished", exitCode: 0, ok: true, output_tail: "ok" });
    await flushPromises();
    await flushPromises();
    expect(wrapper.find(".run-result").text()).toContain("finished in 1\u00a0234 s");
  });
});
