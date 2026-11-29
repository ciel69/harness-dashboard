// The shapes the API clients agree on.
//
// They live in one module so that a live frame and an OTel answer are not
// re-declared by each client: `live-client`, `otel-client` and everything above
// them import the type from here (through the segment's `index.ts`).

/** One time series of a Prometheus answer. */
export interface PromSeries {
  metric: Record<string, string>;
  value?: [number, string];
  values?: [number, string][];
}

/** The Prometheus answer shape both `/api/otel/query` forms return. */
export interface OtelQueryResult {
  status: "success" | "error";
  data?: { resultType: "vector" | "matrix"; result: PromSeries[] };
  error?: string;
  /** The stack's own `errorType`/`warnings`, kept when present. */
  errorType?: string;
  warnings?: string[];
}

/** The `GET /api/otel/config` answer: one address, the dashboard's. */
export interface OtelConfig {
  grafanaBase: string;
}

/**
 * A refused query: the answer carried an error instead of a series.
 *
 * A refusal is a **4xx** - the one class where the query is the thing to fix.
 * Two producers refuse, and both are normal where a human types the
 * expression: the proxy validates before it calls upstream and answers `400
 * {"error": …, "kind": "otel"}`, and Prometheus refuses a bad PromQL with `400
 * {"status": "error", "errorType": "bad_data", "error": …}`. The `message` is
 * that producer's own sentence, never a rewrite - a parser's
 * `parse error at char 5` is the one text that tells the reader where the
 * mistake is.
 *
 * A **5xx** never arrives here. The proxy forwards the upstream's status
 * verbatim, so a Prometheus 500/503 and the proxy's own 502/504 are both the
 * stack failing to answer; they are `OtelUnavailableError`, and the panel says
 * so in its own sentence instead of blaming the expression.
 */
export interface OtelRefusal {
  /** The HTTP status: a 4xx - `400` from either producer today. */
  status: number;
  /** The producer's own words, or `""` when the body carried none. */
  message: string;
}

/**
 * What one console query produced: something to draw, or the reason there is
 * nothing. Everything else - any 5xx (502/504 from the proxy, a producer's own
 * 500/503 passed through) and a dead transport - is `OtelUnavailableError`,
 * because "the stack is not there" is not a refusal.
 */
export type OtelQueryOutcome =
  | { readonly kind: "answer"; readonly result: OtelQueryResult }
  | { readonly kind: "refused"; readonly refusal: OtelRefusal };

/** A window of time and a resolution, in seconds (the range views' `Range`). */
export interface Range {
  start: number;
  end: number;
  step: number;
}

/**
 * One block frame from `GET /api/live` (protocol v2).
 *
 * `block`, `revision` and `data` are the owner's contract
 * (`harness/app/realtime/live_protocol.py`), `type`, `at` and `warnings` are the
 * envelope's additions. `revision` is a 53-bit integer - a hash of the masked
 * data, not a counter - so it is safe as a JS number and comparable across a
 * restart. The key names the block by its `id` alone: v2 has no subscription
 * parameters.
 */
export interface BlockFrame {
  type: "block";
  block: string;
  revision: number;
  at: string;
  data: Record<string, unknown>;
  warnings?: string[];
}

/** A refusal for one subscription entry; other entries of the message stand. */
export interface BlockError {
  type: "error";
  block?: string;
  code: string;
  message: string;
}

/**
 * The boot block inlined into `index.html` (`<script id="harness-boot">`).
 *
 * `blocks` holds the latest built versions of the inline blocks, so the first
 * paint needs no request; the socket then replaces them with live frames.
 * `stale` is mandatory at both levels: a boot block older than 300 s, and a
 * document built before the first build, both say so.
 */
export interface Boot {
  v: 1;
  builtAt: string;
  stale: boolean;
  blocks: Record<
    string,
    {
      revision: number;
      at: string;
      data: Record<string, unknown>;
      stale: boolean;
      warnings?: string[];
    }
  >;
}

/** Everything `/api/live` sends: a block frame, a block error, or a job. */
export type LiveFrame =
  | BlockFrame
  | BlockError
  | { type: "hello"; v: number; boot: string; blocks: string[]; limits?: Record<string, unknown> }
  | { type: "ping"; at: string }
  | { type: "job"; payload: unknown };
