// The shapes the API clients agree on.
//
// They live in one module so that `promise<ApiAnswer>` and a stream frame are
// not re-declared by each client: `state-client`, `events`, `otel-client` and
// everything above them import the type from here (through the segment's
// `index.ts`).

/** What `/api/state` answers: a status, the tag it carried, and the body. */
export interface ApiAnswer<T> {
  status: number;
  etag: string | null;
  json: T | null;
}

/**
 * One notice from `GET /api/events`.
 *
 * The server sends no `event:` line - the kind is `type` inside the JSON body
 * (`harness/app/realtime/protocol.py`) - so a client dispatches on this field
 * and never registers a named listener that would never fire.
 */
export type EventFrame =
  | { type: "hello" | "ping" }
  | { type: "invalidate"; payload?: { sections?: string[] } }
  | { type: "reload"; payload?: { reason?: string } }
  | { type: "job"; payload: unknown };

/** The frame kinds a stream can carry; the parser refuses anything else. */
export const FRAME_TYPES = ["hello", "ping", "invalidate", "reload", "job"] as const;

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
