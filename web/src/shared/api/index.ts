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
  ApiAnswer,
  BlockError,
  BlockFrame,
  Boot,
  EventFrame,
  LiveFrame,
  OtelConfig,
  OtelQueryResult,
  PromSeries,
  Range,
} from "./contracts";
export { FRAME_TYPES } from "./contracts";

// `/api/state`, with the per-key ETag cache.
export { fetchState, forgetTags, tagFor } from "./state-client";
export type { StateAnswer } from "./state-client";

// `/api/events`, dispatched by the type in the body.
export { openEventStream, parseFrame } from "./events";
export type { StreamFactory, StreamSource } from "./events";

// `/api/live` - one socket per tab, block frames, `have` on re-subscribe.
// `subscribeJobs` is exported from here (not from `events.ts`): it is the one
// junction a `job` frame reaches on either transport.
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
  otelQueryRange,
  UNAVAILABLE_STATUSES,
} from "./otel-client";
