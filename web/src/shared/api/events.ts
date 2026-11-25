// `GET /api/events` - the live stream, parsed by the type in the body.
//
// The server sends no `event:` line (`harness/app/realtime/protocol.py`): a
// notice is one `data:` line whose JSON carries `{v, type, revision, at,
// payload}`. A client that registered `addEventListener("invalidate", …)`
// would therefore wait forever - the failure is silent, the page just never
// refreshes - so this module does the opposite of the obvious thing and
// dispatches on `frame.type` from one `onmessage`.
//
// `job` is special: the eval-run feature and the realtime feature must not
// import each other, so the frame is also delivered to every `subscribeJobs`
// subscriber. `hello` and `ping` reach neither an `onFrame` consumer nor a job
// subscriber - they are liveness, not news.
//
// `openEventStream` returns `close`, and closing twice is not an error: a Vue
// component unmounting and a `visibilitychange` handler both close.

import type { EventFrame } from "./contracts";

import { FRAME_TYPES } from "./contracts";

const EVENTS_PATH = "/api/events";

type JobSubscriber = (payload: unknown) => void;

const jobSubscribers = new Set<JobSubscriber>();

/** Subscribes to `job` frames; returns the unsubscribe. */
export function subscribeJobs(cb: JobSubscriber): () => void {
  jobSubscribers.add(cb);
  return () => {
    jobSubscribers.delete(cb);
  };
}

/**
 * Parses one SSE `data:` line. Returns `null` for anything that is not a
 * well-formed notice: a truncated frame, a `type` this client does not know, or
 * a body that is not JSON. A malformed line must not throw inside a message
 * handler - the stream keeps running and the next frame is fine.
 */
export function parseFrame(raw: string): EventFrame | null {
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!value || typeof value !== "object") return null;
  const type = (value as { type?: unknown }).type;
  if (typeof type !== "string" || !(FRAME_TYPES as readonly string[]).includes(type)) return null;
  const frame = value as EventFrame;
  if (frame.type === "job" && !("payload" in frame)) return null;
  return frame;
}

/** The name of the browser's stream object, so a test can supply a double. */
export interface StreamSource {
  onmessage: ((event: { data: string }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  close(): void;
}

/** How a stream is opened; the default is the browser's, a test may replace it. */
export type StreamFactory = (url: string) => StreamSource;

const browserFactory: StreamFactory = (url) => {
  // The browser's `EventSource` satisfies `StreamSource` structurally: its
  // handlers take a `MessageEvent`, which is a supertype of `{data: string}`,
  // and an event handler is contravariant in its parameter under the standard
  // method bivariance - but `strictFunctionTypes` reads a *property* handler
  // strictly, so the assignment is spelled out rather than cast away.
  const source = new EventSource(url);
  return {
    get onmessage() {
      return source.onmessage as StreamSource["onmessage"];
    },
    set onmessage(handler) {
      source.onmessage = handler as typeof source.onmessage;
    },
    get onerror() {
      return source.onerror as StreamSource["onerror"];
    },
    set onerror(handler) {
      source.onerror = handler as typeof source.onerror;
    },
    close: () => source.close(),
  };
};

/**
 * Opens `GET /api/events` and dispatches every frame to `onFrame`.
 *
 * Returns `close`, which closes the connection and detaches the handlers. A
 * caller that passes `onError` is told about a broken connection (`onerror`);
 * the browser reconnects on its own, so nothing here is retried by hand.
 */
export function openEventStream(
  onFrame: (frame: EventFrame) => void,
  options: { onError?: (event: unknown) => void; factory?: StreamFactory } = {},
): () => void {
  const factory = options.factory ?? browserFactory;
  const source = factory(EVENTS_PATH);
  let closed = false;

  source.onmessage = (event) => {
    if (closed) return;
    const frame = parseFrame(event.data);
    if (!frame) return;
    // `hello` and `ping` are liveness, not news: they stop here. A board that
    // reloaded on every 20 s `ping`, or took `hello` as "something changed",
    // would poll a hidden tab through an open socket - the exact cost the
    // `visibilitychange` pause exists to avoid.
    if (frame.type === "hello" || frame.type === "ping") return;
    if (frame.type === "job") {
      for (const cb of [...jobSubscribers]) cb(frame.payload);
    }
    onFrame(frame);
  };

  source.onerror = (event) => {
    if (!closed && options.onError) options.onError(event);
  };

  return () => {
    if (closed) return;
    closed = true;
    source.onmessage = null;
    source.onerror = null;
    source.close();
  };
}
