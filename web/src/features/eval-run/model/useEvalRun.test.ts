// Owner test for item 16's `useEvalRun.ts`: starting a run, the `job` frames,
// the polling fallback and the cancel (Requirement 9.5).
//
// `shared/api` is the junction this feature is allowed to reach - `requestJson`
// and `subscribeJobs` - so it is the module the test replaces. Frames are
// played through the captured subscriber, the way `openEventStream` would call
// it from `GET /api/events`; every request is a mocked promise, and fake timers
// make "10 seconds" a number rather than a wait.
//
// Each negative the item names has its own case:
//
//   * `allowRun: false` -> `canRun` false and `start()` sends no request;
//   * a terminal frame in time -> no poll at all;
//   * a lost frame -> exactly one poll, exactly `JOB_FRAME_GRACE_MS` later;
//   * a 403 to `POST` -> an error in state, never a stuck `running`;
//   * `cancel()` after a terminal state -> sends nothing.

import { effectScope } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { requestJson, subscribeJobs } from "../../../shared/api";

import { JOB_FRAME_GRACE_MS, readJobFrame, useEvalRun } from "./useEvalRun";

vi.mock("../../../shared/api", () => ({
  requestJson: vi.fn(),
  subscribeJobs: vi.fn(),
}));

type Subscriber = (payload: unknown) => void;

/** The `job` callback this feature registered; `null` before it did. */
let subscriber: Subscriber | null = null;
const unsubscribe = vi.fn();

const posted = vi.mocked(requestJson);

/** Plays one `job` frame into the feature's subscription. */
function feed(payload: unknown): void {
  if (subscriber === null) throw new Error("useEvalRun registered no job subscriber");
  subscriber(payload);
}

/** A POST answer for the run the case is about. */
function startedAs(id: string): { jobId: string } {
  return { jobId: id };
}

beforeEach(() => {
  vi.useFakeTimers();
  subscriber = null;
  unsubscribe.mockReset();
  posted.mockReset();
  vi.mocked(subscribeJobs).mockReset();
  vi.mocked(subscribeJobs).mockImplementation((cb: Subscriber) => {
    subscriber = cb;
    return unsubscribe;
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("useEvalRun: closing the door", () => {
  it("allowRun=false closes the button and start sends nothing", async () => {
    const run = useEvalRun({ allowRun: false });
    expect(run.canRun.value).toBe(false);

    await run.start({ mode: "live", task: "demo/1.1" });

    expect(posted).not.toHaveBeenCalled();
    expect(run.running.value).toBe(false);
    expect(run.result.value).toBeNull();
    expect(run.error.value).toBeNull();
  });
});

describe("useEvalRun: starting and the terminal frame", () => {
  it("start POSTs /api/eval-run and a timely frame ends the wait with no poll", async () => {
    posted.mockResolvedValueOnce(startedAs("job-1"));
    const run = useEvalRun({ allowRun: true });
    expect(run.canRun.value).toBe(true);

    const body = { mode: "live", task: "demo/1.1", record: true };
    await run.start(body);
    expect(posted).toHaveBeenCalledTimes(1);
    expect(posted).toHaveBeenCalledWith("/api/eval-run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    expect(run.running.value).toBe(true);

    // A second click while the run is in flight is not a second run.
    await run.start(body);
    expect(posted).toHaveBeenCalledTimes(1);

    feed({ id: "job-1", state: "started", exitCode: null, ok: null });
    feed({ id: "job-1", state: "finished", exitCode: 0, ok: true, output_tail: "all good" });

    expect(run.running.value).toBe(false);
    expect(run.error.value).toBeNull();
    expect(run.result.value).toEqual({
      jobId: "job-1",
      ok: true,
      code: 0,
      cancelled: false,
      output: "all good",
    });

    // The promise of "no polling" is checked past three grace periods.
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 3);
    expect(posted).toHaveBeenCalledTimes(1);
  });

  it("a cancelled frame is a terminal outcome that is never ok", async () => {
    posted.mockResolvedValueOnce(startedAs("job-2"));
    const run = useEvalRun({ allowRun: true });
    await run.start();

    feed({ id: "job-2", state: "cancelled", exitCode: null, ok: false, output_tail: "stopped by hand" });

    expect(run.running.value).toBe(false);
    expect(run.result.value).toEqual({
      jobId: "job-2",
      ok: false,
      code: null,
      cancelled: true,
      output: "stopped by hand",
    });
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 3);
    expect(posted).toHaveBeenCalledTimes(1);
  });

  it("a frame that beats the POST answer is kept, not lost", async () => {
    let answer!: (value: { jobId?: unknown }) => void;
    const pending = new Promise<{ jobId?: unknown }>((resolve) => {
      answer = resolve;
    });
    posted.mockReturnValueOnce(pending);
    const run = useEvalRun({ allowRun: true });

    const start = run.start();
    // The socket is faster than the response: the outcome arrives first.
    feed({ id: "job-3", state: "finished", exitCode: 0, ok: true, output_tail: "early" });
    answer({ jobId: "job-3" });
    await start;

    expect(run.result.value?.output).toBe("early");
    expect(run.running.value).toBe(false);
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 3);
    expect(posted).toHaveBeenCalledTimes(1);
  });

  it("a frame for another tab's job is not this run's outcome", async () => {
    posted.mockResolvedValueOnce(startedAs("job-4"));
    const run = useEvalRun({ allowRun: true });
    await run.start();

    feed({ id: "job-other", state: "finished", exitCode: 0, ok: true, output_tail: "not mine" });

    expect(run.result.value).toBeNull();
    expect(run.running.value).toBe(true);
  });
});

describe("useEvalRun: the polling fallback", () => {
  it("a lost terminal frame costs exactly one GET, exactly ten seconds later", async () => {
    posted.mockResolvedValueOnce(startedAs("job-5"));
    posted.mockResolvedValueOnce({
      id: "job-5",
      state: "done",
      ok: false,
      code: 1,
      cancelled: false,
      output: "boom",
    });
    const run = useEvalRun({ allowRun: true });
    await run.start({ mode: "check" });

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS - 1);
    expect(posted).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(1);
    expect(posted).toHaveBeenCalledTimes(2);
    expect(posted).toHaveBeenLastCalledWith("/api/eval-job/job-5", { cache: "no-store" });

    expect(run.running.value).toBe(false);
    expect(run.result.value).toEqual({
      jobId: "job-5",
      ok: false,
      code: 1,
      cancelled: false,
      output: "boom",
    });

    // Settled means settled: nothing polls after the outcome is known.
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 3);
    expect(posted).toHaveBeenCalledTimes(2);
  });

  it("a poll that finds the run still running waits another grace period", async () => {
    posted.mockResolvedValueOnce(startedAs("job-6"));
    posted.mockResolvedValueOnce({ id: "job-6", state: "running" });
    posted.mockResolvedValueOnce({ id: "job-6", state: "done", ok: true, code: 0 });
    const run = useEvalRun({ allowRun: true });
    await run.start();

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS);
    expect(posted).toHaveBeenCalledTimes(2);
    expect(run.running.value).toBe(true);
    expect(run.result.value).toBeNull();

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS);
    expect(posted).toHaveBeenCalledTimes(3);
    expect(run.result.value).toEqual({
      jobId: "job-6",
      ok: true,
      code: 0,
      cancelled: false,
      output: "",
    });
  });

  it("a started frame restarts the grace: a speaking run is not polled", async () => {
    posted.mockResolvedValueOnce(startedAs("job-7"));
    const run = useEvalRun({ allowRun: true });
    await run.start();

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS - 1000);
    feed({ id: "job-7", state: "started" });

    // One second short of the original deadline: the frame moved it.
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS - 1000);
    expect(posted).toHaveBeenCalledTimes(1);

    feed({ id: "job-7", state: "finished", exitCode: 0, ok: true, output_tail: "ok" });
    expect(run.result.value?.ok).toBe(true);
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 2);
    expect(posted).toHaveBeenCalledTimes(1);
  });

  it("a failed poll is an error, not a run that stays running", async () => {
    posted.mockResolvedValueOnce(startedAs("job-8"));
    posted.mockRejectedValueOnce(new Error("no such job"));
    const run = useEvalRun({ allowRun: true });
    await run.start();

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS);

    expect(run.running.value).toBe(false);
    expect(run.result.value).toBeNull();
    expect(run.error.value).toBe("no such job");
    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 2);
    expect(posted).toHaveBeenCalledTimes(2);
  });
});

describe("useEvalRun: a refused run", () => {
  it("a 403 to POST is an error in state, never a stuck running", async () => {
    posted.mockRejectedValueOnce(new Error("runs are disabled; start serve.py without --no-run"));
    const run = useEvalRun({ allowRun: true });

    await run.start({ mode: "live", task: "demo/1.1" });

    expect(run.running.value).toBe(false);
    expect(run.result.value).toBeNull();
    expect(run.error.value).toBe("runs are disabled; start serve.py without --no-run");

    await vi.advanceTimersByTimeAsync(JOB_FRAME_GRACE_MS * 2);
    expect(posted).toHaveBeenCalledTimes(1);
  });

  it("an answer without a job id is an error rather than a silent wait", async () => {
    posted.mockResolvedValueOnce({});
    const run = useEvalRun({ allowRun: true });

    await run.start();

    expect(run.running.value).toBe(false);
    expect(run.error.value).toContain("/api/eval-run");
  });
});

describe("useEvalRun: cancel", () => {
  it("cancel posts /cancel while running and nothing once the run ended", async () => {
    posted.mockResolvedValueOnce(startedAs("job-9"));
    posted.mockResolvedValueOnce({ jobId: "job-9", cancelling: true });
    const run = useEvalRun({ allowRun: true });
    await run.start();

    run.cancel();
    expect(posted).toHaveBeenCalledTimes(2);
    expect(posted).toHaveBeenLastCalledWith("/api/eval-job/job-9/cancel", { method: "POST" });

    feed({ id: "job-9", state: "cancelled", exitCode: null, ok: false, output_tail: "stopped by hand" });
    expect(run.result.value?.cancelled).toBe(true);

    run.cancel();
    expect(posted).toHaveBeenCalledTimes(2);
  });
});

describe("useEvalRun: cleanup", () => {
  it("disposing the scope unsubscribes from job frames", () => {
    const scope = effectScope();
    let run!: ReturnType<typeof useEvalRun>;
    scope.run(() => {
      run = useEvalRun({ allowRun: true });
    });
    expect(subscriber).not.toBeNull();
    expect(unsubscribe).not.toHaveBeenCalled();

    scope.stop();
    expect(unsubscribe).toHaveBeenCalledTimes(1);
    // A frame after disposal is still harmless (the server may deliver one).
    expect(() => feed({ id: "job-10", state: "finished", exitCode: 0, ok: true })).not.toThrow();
    expect(run.result.value).toBeNull();
  });
});

describe("readJobFrame", () => {
  it("narrows a well-formed notice and refuses anything else", () => {
    expect(readJobFrame(null)).toBeNull();
    expect(readJobFrame("job")).toBeNull();
    expect(readJobFrame({ id: "j" })).toBeNull();
    expect(readJobFrame({ id: 5, state: "finished" })).toBeNull();
    expect(readJobFrame({ id: "j", state: "done" })).toBeNull();
    expect(readJobFrame({ id: "j", state: "finished" })).toEqual({
      id: "j",
      state: "finished",
      exitCode: null,
      ok: null,
      output: "",
    });
    expect(
      readJobFrame({ id: "j", state: "finished", exitCode: 2, ok: false, output_tail: "tail" }),
    ).toEqual({ id: "j", state: "finished", exitCode: 2, ok: false, output: "tail" });
  });
});
