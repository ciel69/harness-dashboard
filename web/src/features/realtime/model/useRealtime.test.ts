// Owner test for item 10's `useRealtime.ts`: the frame-to-read mapping and the
// hidden-tab pause.
//
// The behaviours are Requirement 4.2 and 4.4, each with its negative:
//
//   * `invalidate` with `sections` refreshes those sections, not the board;
//   * `invalidate` **without** `sections` triggers a full load;
//   * `reload` forgets the ETags and then loads the whole board;
//   * a `hello` frame triggers nothing (and `ping` neither);
//   * a `job` frame is not this feature's business - it triggers nothing here;
//   * a hidden tab closes the stream, and coming back opens it and reads once;
//   * unmounting closes the stream and a second `stop()` is harmless.
//
// The stream is a double (`factory`): the double is where the test plays a
// frame into the same `onmessage` the browser would fill. `forgetTags` is the
// real one, read back through `tagFor` - the store's ETag memory is the thing
// `reload` must reset, so the test drives the real map rather than a mock.

import { effectScope } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchState, forgetTags, tagFor } from "../../../shared/api";
import type { EventFrame, StreamSource } from "../../../shared/api";

import { reactionFor, useRealtime } from "./useRealtime";

/** One stream the double opened, with the frames it can be fed. */
interface FakeStream extends StreamSource {
  url: string;
  closed: boolean;
  feed(frame: EventFrame): void;
}

const streams: FakeStream[] = [];

/** The factory the composable is given: records every stream it opens. */
function factory(url: string): StreamSource {
  const stream: FakeStream = {
    url,
    closed: false,
    onmessage: null,
    onerror: null,
    close() {
      stream.closed = true;
    },
    feed(frame) {
      stream.onmessage?.({ data: JSON.stringify(frame) });
    },
  };
  streams.push(stream);
  return stream;
}

/** A `document` double whose visibility a test can move. */
function fakeDocument(visibility: DocumentVisibilityState) {
  const listeners = new Set<() => void>();
  const doc = {
    visibilityState: visibility,
    addEventListener: (_type: string, handler: EventListener) => {
      listeners.add(handler as () => void);
    },
    removeEventListener: (_type: string, handler: EventListener) => {
      listeners.delete(handler as () => void);
    },
  };
  return {
    doc: doc as unknown as Document,
    hide() {
      doc.visibilityState = "hidden";
      for (const listener of [...listeners]) listener();
    },
    show() {
      doc.visibilityState = "visible";
      for (const listener of [...listeners]) listener();
    },
    listenerCount: () => listeners.size,
  };
}

/** A board double that records what it was asked and settles at once. */
function board() {
  const loads: number[] = [];
  const refreshes: string[][] = [];
  return {
    loads,
    refreshes,
    loadAll: vi.fn(async () => {
      loads.push(Date.now());
      return true;
    }),
    refreshSections: vi.fn(async (names: readonly string[]) => {
      refreshes.push([...names]);
      return true;
    }),
  };
}

/** Lets the microtask queue drain so a `void`ed read has run. */
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  streams.length = 0;
  forgetTags();
});

afterEach(() => {
  vi.restoreAllMocks();
  forgetTags();
});

describe("reactionFor: the frame-to-read mapping", () => {
  it("maps each frame to its read, and liveness to nothing", () => {
    expect(reactionFor({ type: "invalidate", payload: { sections: ["summary.cost"] } })).toEqual({
      kind: "sections",
      names: ["summary.cost"],
    });
    expect(reactionFor({ type: "invalidate" })).toEqual({ kind: "all" });
    expect(reactionFor({ type: "invalidate", payload: { sections: [] } })).toEqual({ kind: "all" });
    expect(reactionFor({ type: "reload" })).toEqual({ kind: "reload" });
    expect(reactionFor({ type: "hello" })).toBeNull();
    expect(reactionFor({ type: "ping" })).toBeNull();
    expect(reactionFor({ type: "job", payload: {} })).toBeNull();
  });
});

describe("useRealtime: frames", () => {
  it("opens /api/events once and refreshes the named sections", async () => {
    const app = board();
    const { doc } = fakeDocument("visible");
    const realtime = useRealtime(app, { factory, document: doc, immediate: false });

    expect(streams).toHaveLength(0);
    expect(app.loads).toHaveLength(0);

    // `immediate: false` still opens nothing: `start()` does.
    realtime.start();
    expect(streams).toHaveLength(1);
    expect(streams[0].url).toBe("/api/events");

    streams[0].feed({ type: "invalidate", payload: { sections: ["summary.cost", "ledger"] } });
    await settled();
    expect(app.refreshes).toEqual([["summary.cost", "ledger"]]);
    expect(app.loads).toHaveLength(0);
  });

  it("invalidate without sections triggers a full load", async () => {
    const app = board();
    const { doc } = fakeDocument("visible");
    useRealtime(app, { factory, document: doc });
    await settled();
    expect(app.loads).toHaveLength(0);

    streams[0].feed({ type: "invalidate" });
    await settled();
    expect(app.loads).toHaveLength(1);
    expect(app.refreshes).toHaveLength(0);
  });

  it("reload forgets the tags and then loads the whole board", async () => {
    const app = board();
    const { doc } = fakeDocument("visible");
    useRealtime(app, { factory, document: doc });

    forgetTags();
    // Remember a tag the way a real read would: the double below is the client.
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 200, headers: { ETag: 'W/"9"' } })),
    );
    await fetchState();
    expect(tagFor()).toBe('W/"9"');

    streams[0].feed({ type: "reload", payload: { reason: "deploy" } });
    await settled();
    expect(tagFor()).toBeNull();
    expect(app.loads).toHaveLength(1);
    vi.unstubAllGlobals();
  });

  it("a hello frame triggers nothing", async () => {
    const app = board();
    const { doc } = fakeDocument("visible");
    useRealtime(app, { factory, document: doc });

    streams[0].feed({ type: "hello" });
    streams[0].feed({ type: "ping" });
    streams[0].feed({ type: "job", payload: { id: "j1" } });
    await settled();
    expect(app.loads).toHaveLength(0);
    expect(app.refreshes).toHaveLength(0);
  });
});

describe("useRealtime: the hidden tab", () => {
  it("closes the stream when the tab is hidden and reopens and reads on return", async () => {
    const app = board();
    const page = fakeDocument("visible");
    useRealtime(app, { factory, document: page.doc });
    expect(streams).toHaveLength(1);
    expect(streams[0].closed).toBe(false);

    page.hide();
    expect(streams[0].closed).toBe(true);

    page.show();
    expect(streams).toHaveLength(2);
    expect(streams[1].closed).toBe(false);
    await settled();
    expect(app.loads).toHaveLength(1);
  });

  it("starts with no stream on a hidden tab, and hides/closes only one", async () => {
    const app = board();
    const page = fakeDocument("hidden");
    useRealtime(app, { factory, document: page.doc });
    expect(streams).toHaveLength(0);

    page.show();
    expect(streams).toHaveLength(1);
    page.hide();
    page.hide();
    expect(streams).toHaveLength(1);
    expect(streams[0].closed).toBe(true);
  });
});

describe("useRealtime: cleanup", () => {
  it("unmounting closes the stream and detaches the listener", () => {
    const app = board();
    const page = fakeDocument("visible");
    const scope = effectScope();
    scope.run(() => useRealtime(app, { factory, document: page.doc }));
    expect(streams[0].closed).toBe(false);
    expect(page.listenerCount()).toBe(1);

    scope.stop();
    expect(streams[0].closed).toBe(true);
    expect(page.listenerCount()).toBe(0);
  });

  it("a second stop is harmless and a stopped composable ignores visibility", () => {
    const app = board();
    const page = fakeDocument("visible");
    const realtime = useRealtime(app, { factory, document: page.doc });
    realtime.stop();
    realtime.stop();
    expect(realtime.isOpen()).toBe(false);

    page.hide();
    page.show();
    expect(streams).toHaveLength(1);
    expect(app.loads).toHaveLength(0);
  });
});
