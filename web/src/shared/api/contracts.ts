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
