// `useRealtime` - the live channel, wired to the board.
//
// `GET /api/events` sends notices, not data: a frame says *something changed*
// and the board reads it from `/api/state` again. The mapping from frame to
// read is the whole of this file (Requirement 4.2):
//
//   invalidate + `sections`  -> refresh just those sections (one request)
//   invalidate, no `sections` -> refresh the whole board
//   reload                    -> forget every ETag, then refresh the whole board
//   hello, ping               -> nothing: they are liveness, not news
//   job                       -> nothing here: `shared/api` fans it out to
//                                `subscribeJobs`, and the eval-run feature is
//                                that subscriber. This feature must not import it.
//
// **A hidden tab closes the stream** (Requirement 4.4). A socket kept open in a
// background tab is a tab that keeps reloading a board nobody looks at; the
// browser also throttles and eventually kills it, so "closed" is also the honest
// state. Coming back opens the stream again and reads the board once - the
// numbers moved while we were away, and waiting for the next frame would leave
// the page stale for as long as nothing else moves.
//
// The stream factory is a parameter: an `EventSource` cannot be driven from a
// test, and `openEventStream` already takes one (`shared/api`). The document
// and the visibility listener are injectable for the same reason.
//
// Cleanup: on unmount the stream closes and the listener detaches. Calling
// `stop()` twice is not an error - a scope dispose and a `visibilitychange`
// handler both may (closing twice is documented as harmless in `events.ts`).

import { getCurrentScope, onScopeDispose } from "vue";

import { forgetTags, openEventStream } from "../../../shared/api";
import type { EventFrame, StreamFactory } from "../../../shared/api";
/** What `useRealtime` needs from the board; `useAppState()` satisfies it. */
export interface RealtimeBoard {
  loadAll(): Promise<boolean>;
  refreshSections(names: readonly string[]): Promise<boolean>;
}

export interface UseRealtimeOptions {
  /** The stream's opener; the browser's `EventSource` by default. */
  factory?: StreamFactory;
  /** Where the visibility lives; the real `document` by default. */
  document?: Document | null;
  /** Open the stream at once; `false` lets a test call `start()` itself. */
  immediate?: boolean;
  /** Told about a broken connection; the browser reconnects on its own. */
  onError?: (event: unknown) => void;
}

export interface UseRealtime {
  /** Opens the stream now (a no-op when it is already open). */
  start(): void;
  /** Closes the stream and detaches the listener, for good. */
  stop(): void;
  /** Whether the stream is currently open; the owner test's window. */
  isOpen(): boolean;
}

/** What the board is told about a frame; `null` means "nothing to do". */
type Reaction = { kind: "all" } | { kind: "sections"; names: string[] } | { kind: "reload" } | null;

/** Maps one frame to the read it causes (`events.ts` drops `hello`/`ping`). */
export function reactionFor(frame: EventFrame): Reaction {
  switch (frame.type) {
    case "invalidate": {
      const names = frame.payload?.sections;
      if (Array.isArray(names) && names.length > 0) return { kind: "sections", names };
      return { kind: "all" };
    }
    case "reload":
      return { kind: "reload" };
    default:
      return null;
  }
}

/** The document, or `null` where there is none (a plain node process). */
function currentDocument(options: UseRealtimeOptions): Document | null {
  if ("document" in options) return options.document ?? null;
  return typeof document === "undefined" ? null : document;
}

/** Whether the tab is visible; a document without the state counts as visible. */
function isVisible(doc: Document | null): boolean {
  return doc === null || doc.visibilityState !== "hidden";
}

export function useRealtime(board: RealtimeBoard, options: UseRealtimeOptions = {}): UseRealtime {
  const doc = currentDocument(options);
  let close: (() => void) | null = null;
  let stopped = false;
  let listening = false;

  const react = (frame: EventFrame): void => {
    const reaction = reactionFor(frame);
    if (reaction === null) return;
    if (reaction.kind === "sections") {
      void board.refreshSections(reaction.names);
      return;
    }
    if (reaction.kind === "reload") forgetTags();
    void board.loadAll();
  };

  const open = (): void => {
    if (stopped || close !== null) return;
    close = openEventStream(react, { factory: options.factory, onError: options.onError });
  };

  const shut = (): void => {
    if (close === null) return;
    const closer = close;
    close = null;
    closer();
  };

  const start = (): void => {
    if (stopped) return;
    if (!isVisible(doc)) {
      // A hidden tab has no stream: `start()` on one waits for visibility.
      return;
    }
    open();
  };

  const onVisibility = (): void => {
    if (stopped) return;
    if (isVisible(doc)) {
      open();
      // Opened from hidden: the board moved while the socket was shut.
      void board.loadAll();
    } else {
      shut();
    }
  };

  const listen = (): void => {
    if (listening || doc === null) return;
    listening = true;
    doc.addEventListener("visibilitychange", onVisibility);
  };

  const stop = (): void => {
    stopped = true;
    if (listening && doc !== null) {
      doc.removeEventListener("visibilitychange", onVisibility);
    }
    listening = false;
    shut();
  };

  listen();
  if (options.immediate !== false) start();

  if (getCurrentScope()) onScopeDispose(stop);

  return { start, stop, isOpen: () => close !== null };
}
