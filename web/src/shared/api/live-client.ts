// `GET /api/live` - the live channel: one WebSocket per tab, blocks, not a board.
//
// The server pushes a block when its masked content changed
// (`harness/app/realtime/live_protocol.py`, protocol v2). The client's job is
// narrower than the legacy SSE client's, and each part of it is a rule:
//
//   * **One socket per tab.** `createLiveClient` opens one connection and keeps
//     it; the page's block list is a set of ids, not a set of connections.
//   * **A subscription is a set, and it is idempotent.** `subscribe(['a','b'])`
//     adds both to the wanted set and asks the server for the ones it did not
//     already want. Asking twice for the same id sends nothing the second time:
//     the server's own subscription is keyed by `id` alone (v2 has no
//     subscription parameters), so a repeat could only be a redundant frame.
//   * **`have` is the revision the client already holds.** Every frame carries
//     a 53-bit revision - a hash of the masked data, not a counter - so the
//     client remembers the last one per block and sends it as `have` on a
//     re-subscribe. A server that agrees sends no frame; one that does not
//     sends exactly one. This is what makes a reconnect cheap.
//   * **A silent socket is a dead socket.** Any frame (a block, a ping, a
//     hello) is proof of life; 45 s of silence means a connection a proxy has
//     dropped without telling us, so it is closed and opened again. Retrying
//     into a socket that is merely quiet would open a second one.
//   * **A hidden tab has no socket.** The server's whole point is "live"; a
//     background tab that keeps a socket open is the tab the browser throttles
//     and eventually kills anyway, so it is closed instead. Coming back reopens
//     and re-sends every subscription **with `have`**, so the frames that were
//     missed arrive as one current value per block rather than a backlog.
//   * **Reconnects back off, 0.5 s doubling to a cap of 8 s** and reset as soon
//     as a connection opens. The sequence is deterministic (0.5 → 1 → 2 → 4 →
//     8 s) rather than randomised: the server holds at most 16 connections and
//     a fleet of tabs that retries in lockstep is answered by its own 1013, so
//     nothing here needs a jitter beyond the doubling - and a test can assert
//     the exact retry rhythm it promises.
//   * **`job` frames are someone else's business.** The eval-run feature must
//     not import this one (or the realtime feature), so a `job` frame's payload
//     is handed to every `subscribeJobs` subscriber - the same junction the SSE
//     channel used, unchanged, so `features/eval-run` sees no difference.
//
// `on(handler)` is the raw stream: every parsed frame of a known type reaches it
// (a `block`, an `error`, a `hello`, a `ping`, a `job`), and the caller decides
// which ones matter. `close()` is final - a closed client never reopens.
//
// The transport never reaches a store: `useLiveBlocks` (features/live) owns the
// id set and feeds the frames into `entities/app-state`.

import type { LiveFrame } from "./contracts";

// The `job` junction, on **any** live transport (requirement 5.8): a subscriber
// registered here is called by this module for a `job` frame on the socket and
// by `events.ts` for one on the SSE stream, which still carries the eval-run
// frames until task 19 removes it. Registering in both sets is what keeps
// `features/eval-run` from noticing which transport is live - it subscribes
// once, through `shared/api`, and hears the frame either way.
import { subscribeJobs as subscribeSseJobs } from "./events";

/** The subscribers this transport fans a `job` frame out to. */
const jobSubscribers = new Set<(payload: unknown) => void>();

/**
 * Subscribes to `job` frame payloads; returns the unsubscribe.
 *
 * The registration also reaches the SSE channel's own fan-out while that
 * channel exists (`events.ts`), so one subscriber hears a job from whichever
 * transport is open. Task 20 drops that second registration when `events.ts`
 * goes: it is the one line in this module the deletion touches.
 */
export function subscribeJobs(cb: (payload: unknown) => void): () => void {
  jobSubscribers.add(cb);
  const offSse = subscribeSseJobs(cb);
  return () => {
    jobSubscribers.delete(cb);
    offSse();
  };
}

/** The protocol's own path; the default URL keeps the page's origin. */
export const LIVE_PATH = "/api/live";

/** No frame for this long means the connection is dead, not quiet. */
export const SILENCE_MS = 45000;

/** The reconnect schedule: 0.5 s doubling to 8 s (seconds). */
export const DEFAULT_BACKOFF: readonly [number, number] = [0.5, 8];

/** The frame types this protocol knows; anything else is dropped unread. */
const FRAME_TYPES = new Set(["block", "error", "hello", "ping", "job"]);

/** One live connection, as a page uses it. */
export interface LiveClient {
  /** Adds ids to the wanted set; a repeat of an id already wanted sends nothing. */
  subscribe(ids: readonly string[]): void;
  /** Drops ids from the wanted set and tells the server about the ones it had. */
  unsubscribe(ids: readonly string[]): void;
  /** Adds a frame handler; the returned function detaches it. */
  on(handler: (frame: LiveFrame) => void): () => void;
  /** Whether a socket is currently open (`readyState === OPEN`). */
  isOpen(): boolean;
  /** Closes the socket and stops reconnecting, for good. */
  close(): void;
}

/** What a caller may replace: the fake sockets in a test, a pinned address. */
export interface LiveClientOptions {
  /** The socket address; the page's own origin plus `/api/live` by default. */
  url?: string;
  /** The socket constructor; the browser's `WebSocket` by default. */
  WebSocketCtor?: typeof WebSocket;
  /** Where the visibility lives; the real `document` by default. */
  document?: Document | null;
  /** The reconnect schedule in seconds: `[first, cap]`. */
  backoff?: readonly [number, number];
}

/** A socket as this module uses it; `WebSocket` satisfies it. */
type SocketLike = Pick<
  WebSocket,
  "send" | "close" | "readyState" | "onopen" | "onmessage" | "onclose" | "onerror"
>;

/** A socket constructor, whatever the environment offers. */
type SocketCtor = new (url: string) => SocketLike;

/** Whether `value` is an object with a string `type` this protocol knows. */
function isFrame(value: unknown): value is LiveFrame & Record<string, unknown> {
  if (value === null || typeof value !== "object") return false;
  const type = (value as { type?: unknown }).type;
  return typeof type === "string" && FRAME_TYPES.has(type);
}

/** The page's own origin, spelled as a WebSocket address. */
function defaultUrl(): string {
  if (typeof location === "undefined" || location.host === undefined) return LIVE_PATH;
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}${LIVE_PATH}`;
}

/** The delay before reconnect number `attempt` (1-based), in milliseconds. */
export function retryDelayMs(attempt: number, backoff: readonly [number, number]): number {
  const [first, cap] = backoff;
  const seconds = Math.min(cap, first * 2 ** Math.max(0, attempt - 1));
  return Math.round(seconds * 1000);
}

/**
 * Opens the live channel and returns its handle.
 *
 * Nothing is sent until the first `subscribe`: a client that opens a socket and
 * asks for nothing is exactly the idle tab this transport refuses to pay for.
 */
export function createLiveClient(options: LiveClientOptions = {}): LiveClient {
  const url = options.url ?? defaultUrl();
  const ctor: SocketCtor | null =
    options.WebSocketCtor ?? (typeof WebSocket === "undefined" ? null : (WebSocket as SocketCtor));
  const doc =
    "document" in options ? (options.document ?? null) : typeof document === "undefined" ? null : document;
  const backoff = options.backoff ?? DEFAULT_BACKOFF;

  const handlers = new Set<(frame: LiveFrame) => void>();
  /** The ids the page wants; a subscription set, not a list of frames. */
  const wanted = new Set<string>();
  /** The last revision seen per block: the `have` of a re-subscribe. */
  const revisions = new Map<string, number>();

  let socket: SocketLike | null = null;
  let silence: ReturnType<typeof setTimeout> | null = null;
  let retry: ReturnType<typeof setTimeout> | null = null;
  let attempt = 0;
  let closed = false;
  let hidden = false;
  let listening = false;

  const isOpen = (): boolean => socket !== null && socket.readyState === 1;

  const send = (message: unknown): void => {
    if (!isOpen()) return;
    try {
      socket?.send(JSON.stringify(message));
    } catch {
      // A socket that refuses a write is as dead as a closed one; `onerror` or
      // `onclose` will offer the reconnect, and throwing here would take the
      // caller's subscription down with it.
    }
  };

  /** The wire form of a subscribe entry: `have` only when one is known. */
  const refsFor = (ids: readonly string[]): Array<{ id: string; have?: number }> =>
    ids.map((id) => {
      const have = revisions.get(id);
      return have === undefined ? { id } : { id, have };
    });

  const clearSilence = (): void => {
    if (silence === null) return;
    clearTimeout(silence);
    silence = null;
  };

  const clearRetry = (): void => {
    if (retry === null) return;
    clearTimeout(retry);
    retry = null;
  };

  /** (Re)arms the dead-connection deadline; any frame re-arms it. */
  const armSilence = (): void => {
    clearSilence();
    silence = setTimeout(() => {
      silence = null;
      // Silent for 45 s: close it (no goodbye) and let the retry reopen it.
      drop();
      scheduleRetry();
    }, SILENCE_MS);
  };

  /** Forgets the current socket without scheduling anything - the caller does. */
  function drop(): void {
    const current = socket;
    socket = null;
    clearSilence();
    if (current === null) return;
    current.onopen = null;
    current.onmessage = null;
    current.onclose = null;
    current.onerror = null;
    try {
      current.close();
    } catch {
      // Closing a socket that is already gone is not a failure.
    }
  }

  function scheduleRetry(): void {
    if (closed || hidden || retry !== null || socket !== null) return;
    attempt += 1;
    retry = setTimeout(() => {
      retry = null;
      open();
    }, retryDelayMs(attempt, backoff));
  }

  /** One parsed frame: remember its revision, fan out a job, tell handlers. */
  const deliver = (frame: LiveFrame & Record<string, unknown>): void => {
    if (frame.type === "block") {
      const id = frame.block;
      const revision = frame.revision;
      if (typeof id === "string" && typeof revision === "number") revisions.set(id, revision);
    }
    if (frame.type === "job") {
      const payload = (frame as { payload?: unknown }).payload;
      for (const subscriber of [...jobSubscribers]) subscriber(payload);
    }
    for (const handler of [...handlers]) handler(frame);
  };

  const onMessage = (event: { data?: unknown }): void => {
    armSilence();
    const raw = typeof event.data === "string" ? event.data : null;
    if (raw === null) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return; // A truncated frame is dropped, never thrown into the socket loop.
    }
    if (!isFrame(parsed)) return;
    deliver(parsed);
  };

  const connect = (): void => {
    if (closed || hidden || socket !== null || ctor === null) return;
    const next = new ctor(url);
    socket = next;
    next.onopen = () => {
      // A live connection resets the schedule: the next drop starts at 0.5 s.
      attempt = 0;
      armSilence();
      if (wanted.size > 0) send({ op: "subscribe", blocks: refsFor([...wanted]) });
    };
    next.onmessage = (event: { data?: unknown }) => onMessage(event);
    next.onclose = () => {
      if (socket !== next) return;
      socket = null;
      clearSilence();
      scheduleRetry();
    };
    next.onerror = () => {
      if (socket !== next) return;
      drop();
      scheduleRetry();
    };
  };

  // One watcher for the tab's visibility: hidden closes, visible reopens.
  const onVisibility = (): void => {
    if (closed || doc === null) return;
    hidden = doc.visibilityState === "hidden";
    if (hidden) {
      clearRetry();
      drop();
      return;
    }
    open();
  };

  function open(): void {
    if (closed || hidden || socket !== null) return;
    if (doc !== null && !listening) {
      listening = true;
      doc.addEventListener("visibilitychange", onVisibility);
    }
    connect();
  }

  const subscribe = (ids: readonly string[]): void => {
    if (closed) return;
    const fresh = ids.filter((id) => {
      if (wanted.has(id)) return false;
      wanted.add(id);
      return true;
    });
    if (wanted.size === 0) return;
    if (!isOpen()) {
      // Not connected yet: `onopen` sends the whole wanted set, `fresh` included.
      open();
      return;
    }
    if (fresh.length > 0) send({ op: "subscribe", blocks: refsFor(fresh) });
  };

  const unsubscribe = (ids: readonly string[]): void => {
    if (closed) return;
    const gone = ids.filter((id) => wanted.delete(id));
    if (gone.length === 0 || !isOpen()) return;
    send({ op: "unsubscribe", blocks: gone.map((id) => ({ id })) });
  };

  const on = (handler: (frame: LiveFrame) => void): (() => void) => {
    handlers.add(handler);
    return () => {
      handlers.delete(handler);
    };
  };

  const close = (): void => {
    if (closed) return;
    closed = true;
    clearRetry();
    if (listening && doc !== null) {
      doc.removeEventListener("visibilitychange", onVisibility);
      listening = false;
    }
    drop();
    handlers.clear();
    wanted.clear();
  };

  return { subscribe, unsubscribe, on, isOpen, close };
}