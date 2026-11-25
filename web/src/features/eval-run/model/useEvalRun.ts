// `useEvalRun` - starting one eval run and following it to its end.
//
// A run is a background job on the server (`harness/app/handlers/eval_runs.py`,
// `harness/app/jobs.py`): `POST /api/eval-run` only starts it and answers
// `{ jobId, ... }` with 202, so the outcome arrives on another road. This file
// owns both halves of that road and the seam between them (Requirement 9.5):
//
//   * progress arrives as a `job` frame. The realtime feature and this feature
//     must not import each other, so the frame reaches this one through
//     `subscribeJobs` in `shared/api` - the junction - and never through
//     `features/realtime`.
//   * a terminal frame normally ends the wait. A frame is a notice, not a
//     promise: a dropped connection, a tab that subscribed late, or a bus that
//     refused an oversized tail leaves the panel waiting forever on a run that
//     has already ended. So a terminal frame that does not arrive within
//     `JOB_FRAME_GRACE_MS` (10000) hands the wait to `GET /api/eval-job/<id>`,
//     which is the record the run writes before it announces anything - the
//     poll and the frame can therefore never disagree.
//   * `cancel()` posts `/api/eval-job/<id>/cancel`. After the run has settled
//     there is nothing to stop: the server would treat it as a stop request
//     for a finished job, and the panel would show a cancel it did not cause.
//
// `allowRun` is the server's `--no-run`: when runs are closed the button must
// not exist and `start()` must not touch the network at all (`canRun` false),
// not "send a request and show its 403" - a click that reaches the server on a
// read-only dashboard is already a bug.
//
// Transport: `requestJson` from `shared/api/http.ts` and nothing else. A raw
// `fetch` here would be a second way to spell a request, which
// `scripts/check-fsd.mjs` (FETCH-HOME) refuses by design.
//
// Cleanup: a Vue scope disposes the subscription and the grace timer; a caller
// with no scope (a test, a plain module) simply never receives frames again.

import { computed, getCurrentScope, isRef, onScopeDispose, ref } from "vue";
import type { ComputedRef, Ref } from "vue";

import { requestJson, subscribeJobs } from "../../../shared/api";

/** How long a terminal `job` frame may take before polling takes over. */
export const JOB_FRAME_GRACE_MS = 10000;

const RUN_PATH = "/api/eval-run";
const JOB_PREFIX = "/api/eval-job/";

/** The three states a `job` frame reports (`harness/app/realtime/protocol.py`). */
export type EvalJobState = "started" | "finished" | "cancelled";

/** One `job` frame payload, narrowed from the protocol's `unknown`. */
export interface JobFramePayload {
  id: string;
  state: EvalJobState;
  exitCode: number | null;
  ok: boolean | null;
  /** Absent on `started`; the run's tail on a terminal frame. */
  output: string;
}

/** The slice of a `GET /api/eval-job/<id>` record this feature reads. */
export interface EvalJobRecord {
  id: string;
  /** `running` until the process ends, then `done` - the terminal state. */
  state: string;
  ok?: boolean | null;
  code?: number | null;
  cancelled?: boolean;
  output?: string;
}

/** How a run ended: what the panel draws, from either road. */
export interface EvalRunResult {
  jobId: string;
  ok: boolean;
  code: number | null;
  cancelled: boolean;
  output: string;
}

export interface UseEvalRunOptions {
  /** The server's `allow_run`; `false` means "no button, no request". */
  allowRun: boolean | Ref<boolean>;
}

export interface UseEvalRun {
  /** False when runs are closed; `start()` then sends nothing. */
  canRun: ComputedRef<boolean>;
  /** True from `start()` until the run settles (or a request fails). */
  running: Ref<boolean>;
  /** The failure to show; cleared by the next `start()`. */
  error: Ref<string | null>;
  /** The run's outcome, once it has one. */
  result: Ref<EvalRunResult | null>;
  /** Starts a run; a no-op when runs are closed or one is already running. */
  start(body?: Record<string, unknown>): Promise<void>;
  /** Asks the server to stop the current run; nothing after it settled. */
  cancel(): void;
}

/** A string field, or `""` - never `undefined` leaking into the result. */
function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** A number field, or `null` when the record has no usable one. */
function numberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** An error's message, for a state the panel prints as text. */
function messageOf(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * Narrows a `job` payload to what this feature reads.
 *
 * The frame is `unknown` by contract (`EventFrame`), so every field is checked:
 * a frame from a newer server, or from another tab's job with a shape this
 * client does not know, is ignored rather than trusted into an exception. The
 * `started` state carries no `output_tail` key at all, so `output` is `""`
 * there - absent, not an empty outcome.
 */
export function readJobFrame(payload: unknown): JobFramePayload | null {
  if (!payload || typeof payload !== "object") return null;
  const raw = payload as Record<string, unknown>;
  const id = raw.id;
  const state = raw.state;
  if (typeof id !== "string" || id === "") return null;
  if (state !== "started" && state !== "finished" && state !== "cancelled") return null;
  return {
    id,
    state,
    exitCode: numberOrNull(raw.exitCode),
    ok: typeof raw.ok === "boolean" ? raw.ok : null,
    output: text(raw.output_tail),
  };
}

/** The outcome a terminal frame carries. */
function resultOfFrame(frame: JobFramePayload): EvalRunResult {
  return {
    jobId: frame.id,
    ok: frame.ok === true,
    code: frame.exitCode,
    cancelled: frame.state === "cancelled",
    output: frame.output,
  };
}

/** The outcome a finished polled record carries. */
function resultOfRecord(record: EvalJobRecord): EvalRunResult {
  return {
    jobId: record.id,
    ok: record.ok === true,
    code: numberOrNull(record.code),
    cancelled: record.cancelled === true,
    output: text(record.output),
  };
}

/** How many terminal frames of other tabs' jobs may be remembered. */
const EARLY_LIMIT = 20;

export function useEvalRun(options: UseEvalRunOptions): UseEvalRun {
  const running = ref(false);
  const error = ref<string | null>(null);
  const result = ref<EvalRunResult | null>(null);

  const canRun = computed<boolean>(() =>
    (isRef(options.allowRun) ? options.allowRun.value : options.allowRun) === true,
  );

  /** The run this composable waits for, once the POST has answered with one. */
  let jobId: string | null = null;
  /** True from the moment the run ended or failed: no poll, no second result. */
  let settled = false;
  let disposed = false;
  let timer: ReturnType<typeof setTimeout> | null = null;

  // A frame can beat the POST answer (the server publishes `started` after the
  // record exists, and the response travels a slower road than the socket), so
  // a terminal frame for an id nobody waits for yet is kept until `start()`
  // learns that id. The oldest entries age out: they belong to other tabs.
  const early = new Map<string, JobFramePayload>();

  const clearTimer = (): void => {
    if (timer === null) return;
    clearTimeout(timer);
    timer = null;
  };

  /** Ends the wait with an outcome. The first one wins; a late one is noise. */
  const settle = (next: EvalRunResult): void => {
    if (settled) return;
    settled = true;
    clearTimer();
    result.value = next;
    running.value = false;
  };

  /** Ends the wait with a failure: no result, an error to show, not "running". */
  const fail = (cause: unknown): void => {
    if (settled) return;
    settled = true;
    clearTimer();
    error.value = messageOf(cause);
    running.value = false;
  };

  /** One goodbye read of the job; still running means the next grace period. */
  const poll = async (): Promise<void> => {
    if (disposed || settled || jobId === null) return;
    const id = jobId;
    try {
      const record = await requestJson<EvalJobRecord>(`${JOB_PREFIX}${id}`, { cache: "no-store" });
      // Cancelled, replaced by a newer run, or already settled while in flight.
      if (disposed || settled || jobId !== id) return;
      if (record.state === "done") {
        settle(resultOfRecord(record));
        return;
      }
      armGrace();
    } catch (cause) {
      if (disposed || settled || jobId !== id) return;
      fail(cause);
    }
  };

  /**
   * (Re)arms the poll deadline. `started` frames call it too: the run is alive,
   * so the grace is measured from the last sign of life rather than from the
   * POST - a long run that keeps announcing itself is never polled.
   */
  const armGrace = (): void => {
    clearTimer();
    if (disposed || settled || jobId === null) return;
    timer = setTimeout(() => {
      timer = null;
      void poll();
    }, JOB_FRAME_GRACE_MS);
  };

  /** The `subscribeJobs` callback: this feature's half of the junction. */
  const onJob = (payload: unknown): void => {
    if (disposed) return;
    const frame = readJobFrame(payload);
    if (frame === null) return;
    if (jobId === null || frame.id !== jobId) {
      // `started` is a sign the POST already knows about; only an outcome for
      // an id still in flight is worth remembering.
      if (frame.state === "started") return;
      early.set(frame.id, frame);
      while (early.size > EARLY_LIMIT) {
        const oldest = early.keys().next().value;
        if (oldest === undefined) break;
        early.delete(oldest);
      }
      return;
    }
    if (settled) return;
    if (frame.state === "started") {
      armGrace();
      return;
    }
    settle(resultOfFrame(frame));
  };

  let unsubscribe: (() => void) | null = subscribeJobs(onJob);

  const start = async (body: Record<string, unknown> = {}): Promise<void> => {
    // A closed dashboard, or a second click while one run is in flight: no
    // request either way. `canRun` is what the button is disabled by.
    if (!canRun.value || running.value) return;
    error.value = null;
    result.value = null;
    jobId = null;
    settled = false;
    running.value = true;
    try {
      const answer = await requestJson<{ jobId?: unknown }>(RUN_PATH, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (disposed) return;
      const id = answer && typeof answer.jobId === "string" ? answer.jobId : "";
      if (id === "") throw new Error(`${RUN_PATH} answered without a job id`);
      jobId = id;
      const pending = early.get(id);
      early.delete(id);
      if (pending !== undefined) {
        if (pending.state === "started") armGrace();
        else settle(resultOfFrame(pending));
        return;
      }
      armGrace();
    } catch (cause) {
      // A 403 ("runs are disabled") lands here as `RequestFailed`: an error to
      // show, not a state to branch on, and never a stuck "running".
      fail(cause);
    }
  };

  const cancel = (): void => {
    // After a terminal state there is nothing left to stop, and the POST would
    // be a cancel the panel never caused.
    if (jobId === null || settled) return;
    void requestJson<unknown>(`${JOB_PREFIX}${jobId}/cancel`, { method: "POST" }).catch((cause) => {
      if (!settled) error.value = messageOf(cause);
    });
  };

  const dispose = (): void => {
    disposed = true;
    clearTimer();
    if (unsubscribe !== null) {
      unsubscribe();
      unsubscribe = null;
    }
  };

  if (getCurrentScope()) onScopeDispose(dispose);

  return { canRun, running, error, result, start, cancel };
}
