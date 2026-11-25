// Public API of `features/eval-run` - starting a run and following it to its
// end.
//
// A page calls `useEvalRun({ allowRun })` and gets the button's whole state
// (`canRun`, `running`, `error`, `result`) plus the two actions (`start`,
// `cancel`). `POST /api/eval-run`, the `job` frames from `shared/api`'s
// `subscribeJobs`, the 10 s polling fallback and `/cancel` all live behind this
// entry: a caller never touches the network, and never imports
// `features/realtime` (the junction is `shared/api`).

export { JOB_FRAME_GRACE_MS, readJobFrame, useEvalRun } from "./model/useEvalRun";
export type {
  EvalJobRecord,
  EvalJobState,
  EvalRunResult,
  JobFramePayload,
  UseEvalRun,
  UseEvalRunOptions,
} from "./model/useEvalRun";
