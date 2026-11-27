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
//     the socket delivered - no `/api/state` read happens for this route;
//   * the matrix counts a regression only as a pass followed by a fail;
//   * Judge & write and Close space go through the same run, and the close
//     note follows the `evals.setup` frame that moved the space.
//
// The store is seeded the way the shell seeds it: `applyBoot`/`applyBlock`, not
// `fetchState` - a migrated page's data is block data (requirement 7.2). No
// `fetch` is stubbed: a read of `/api/state` here would fail the case, which is
// exactly the contract.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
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
    expect(cell.find(".mins").text()).toBe("12.5m");
    expect(cell.attributes("title")).toBe("1.1 @ run_demo: pass, 12.5 min");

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
    expect(cell.find(".mins").text()).toBe("30.0m");
    expect(cell.attributes("title")).toBe(
      "1.1 @ run_b: fail, 30.0 min, 0.500 ₽ — regression (pass then fail)",
    );

    // The pass cell before it stays a plain pass.
    expect(wrapper.find('[data-task="1.1"] td.cell-pass').text()).toContain("pass");

    // The regressions table names the task, the run and the cost.
    expect(wrapper.findAll("tbody")[1].text()).toContain("1.1");
    expect(wrapper.findAll("tbody")[1].text()).toContain("run_b");
    expect(wrapper.findAll("tbody")[1].text()).toContain("0.500");
  });
});

describe("the run block", () => {
  it("starts the one-button run, posts cancel, and the frame ends the wait with output and the Orca note", async () => {
    posted.mockResolvedValueOnce({ jobId: "job-9" });
    // The cancel call gets its own answer, the way the endpoint answers it.
    posted.mockResolvedValueOnce({});
    const wrapper = mountEvals({ evals: [], orcaSpaces: [], evalTasks: ["1.1"], allowRun: true });

    const button = wrapper.find(".run-main");
    expect(button.exists()).toBe(true);
    await button.trigger("click");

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
