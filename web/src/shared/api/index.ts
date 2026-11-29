// `shared/api` - the only segment that touches the network.
//
// Everything here is re-exported through this file because a layer above
// reaches a shared segment only by its `index.ts`
// (`scripts/check-fsd.mjs`, DEEP-IMPORT); the segment's own files import each
// other directly.

// Transport: one `fetch`, one way to spell a URL, one "not ok" error.
export { apiUrl, query, readJson, request, requestJson, RequestFailed } from "./http";

// The shapes the clients agree on.
export type {
  BlockError,
  BlockFrame,
  Boot,
  LiveFrame,
  OtelConfig,
  OtelQueryOutcome,
  OtelQueryResult,
  OtelRefusal,
  PromSeries,
  Range,
} from "./contracts";

// `/api/live` - one socket per tab, block frames, `have` on re-subscribe, and
// the one `job` junction a `job` frame reaches.
export {
  createLiveClient,
  DEFAULT_BACKOFF,
  LIVE_PATH,
  retryDelayMs,
  SILENCE_MS,
  subscribeJobs,
} from "./live-client";
export type { LiveClient, LiveClientOptions } from "./live-client";

// `/api/otel/*`, and the one error that means "unavailable".
export {
  isOtelUnavailable,
  OtelUnavailableError,
  otelConfig,
  otelQuery,
  otelQueryOutcome,
  otelQueryRange,
  UNAVAILABLE_STATUSES,
} from "./otel-client";
