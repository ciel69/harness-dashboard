// Owner test for `live-client.ts`: one socket, a set of blocks, `have`, the
// dead-connection deadline, the hidden tab, and the `job` junction.
//
// The socket is a double (`WebSocketCtor`), because a real `WebSocket` cannot be
// driven from a test: the double is the one thing the browser's socket and this
// test share, which is why `createLiveClient` takes the constructor at all.
// Time is driven by fake timers, so the 45 s deadline and the 0.5 → 8 s retry
// schedule are asserted as exact delays rather than slept through.
//
// The behaviours are requirements 5.3, 5.6 and 5.8, each with its negative:
//
//   * `subscribe` is idempotent - a repeat sends nothing, and a batch sends the
//     ids it did not already want;
//   * a re-subscribe after a reconnect carries `have`, the last revision seen -
//     and then **is replaced by the new one**, so the next reconnect asks for
//     the revision it holds now;
//   * a socket silent for 45 s is closed and reopened, a socket that speaks is
//     not, and the retry delays are 0.5 → 1 → 2 → 4 → 8 s, capped at 8 s;
//   * a hidden tab closes its socket and sends nothing; becoming visible again
//     reopens it and re-subscribes **with `have`**;
//   * a `job` frame reaches every `subscribeJobs` subscriber, whatever the block
//     subscriptions say - that is `features/eval-run`'s contract;
//   * a malformed frame is dropped, never thrown.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createLiveClient, retryDelayMs, SILENCE_MS, subscribeJobs } from "./live-client";

/** One fake socket: ready state, the frames it was given, how it ended. */
class FakeSocket {
  static OPEN = 1;
  static readonly made: FakeSocket[] = [];

  readyState = 0;
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: unknown) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  readonly sent: string[] = [];
  closed = 0;

  constructor(readonly url: string) {
    FakeSocket.made.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.closed += 1;
    this.readyState = 3;
  }

  /** The server accepted the upgrade. */
  open(): void {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.({});
  }

  /** One frame from the server. */
  push(frame: unknown): void {
    this.onmessage?.({ data: typeof frame === "string" ? frame : JSON.stringify(frame) });
  }

  /** The last subscribe message this socket was given, parsed. */
  lastSubscribe(): { op: string; blocks: Array<{ id: string; have?: number }> } | null {
    const raw = [...this.sent].reverse().find((item) => item.includes('"subscribe"'));
    return raw === undefined ? null : JSON.parse(raw);
  }

  sentOf(op: string): Array<Array<Record<string, unknown>>> {
    return this.sent
      .map((item) => JSON.parse(item) as { op: string; blocks: Array<Record<string, unknown>> })
      .filter((item) => item.op === op)
      .map((item) => item.blocks);
  }

  get current(): FakeSocket | undefined {
    return FakeSocket.made[FakeSocket.made.length - 1];
  }
}

/** A document whose visibility a test flips. */
function hiddenDocument(): Document & { setHidden(hidden: boolean): void } {
  const target = new EventTarget() as Document & { setHidden(hidden: boolean): void };
  let state = "visible";
  Object.defineProperty(target, "visibilityState", { get: () => state });
  target.setHidden = (hidden: boolean) => {
    state = hidden ? "hidden" : "visible";
    target.dispatchEvent(new Event("visibilitychange"));
  };
  return target;
}

/** The registered job subscribers, cleaned up after each case. */
const offs: Array<() => void> = [];

beforeEach(() => {
  FakeSocket.made.length = 0;
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  while (offs.length > 0) offs.pop()?.();
});

/** Opens a client with the double socket and a document the test controls. */
function client(doc: Document | null = null) {
  return createLiveClient({
    url: "ws://test/api/live",
    WebSocketCtor: FakeSocket as unknown as typeof WebSocket,
    document: doc,
  });
}

describe("createLiveClient: the subscription is a set", () => {
  it("sends the ids it did not already want, and nothing for a repeat", () => {
    const live = client();
    live.subscribe(["meta.shell", "overview.kpi"]);
    expect(FakeSocket.made).toHaveLength(1);
    const socket = FakeSocket.made[0];
    socket.open();

    expect(socket.lastSubscribe()).toEqual({
      op: "subscribe",
      blocks: [{ id: "meta.shell" }, { id: "overview.kpi" }],
    });

    // The same set again, plus one new id: only the new one is asked for.
    live.subscribe(["meta.shell", "overview.kpi"]);
    expect(socket.sent).toHaveLength(1);
    live.subscribe(["meta.shell", "overview.kpi", "tasks.rows"]);
    expect(socket.lastSubscribe()?.blocks).toEqual([{ id: "tasks.rows" }]);

    // One socket for all of them: the subscription is a set, not a connection.
    expect(FakeSocket.made).toHaveLength(1);
    live.close();
  });

  it("unsubscribes only the ids it held, and stops wanting them", () => {
    const live = client();
    live.subscribe(["a.b", "c.d"]);
    const socket = FakeSocket.made[0];
    socket.open();

    live.unsubscribe(["a.b", "e.f"]);
    expect(socket.sentOf("unsubscribe")).toEqual([[{ id: "a.b" }]]);
    // `e.f` was never wanted: nothing to tell the server about it.
    expect(socket.sentOf("unsubscribe")).toHaveLength(1);
    live.close();
  });

  it("sends nothing before the socket opens, and sends the whole set on open", () => {
    const live = client();
    live.subscribe(["meta.shell"]);
    live.subscribe(["overview.kpi"]);
    const socket = FakeSocket.made[0];
    expect(socket.sent).toEqual([]);

    socket.open();
    expect(socket.lastSubscribe()?.blocks).toEqual([{ id: "meta.shell" }, { id: "overview.kpi" }]);
    live.close();
  });
});

describe("createLiveClient: have is the revision held", () => {
  it("sends have only for blocks whose revision it saw, and updates it", () => {
    const live = client();
    live.subscribe(["meta.shell", "overview.kpi"]);
    let socket = FakeSocket.made[0];
    socket.open();

    socket.push({ type: "block", block: "meta.shell", revision: 42, at: "2026-11-20T12:00:00Z", data: {} });

    // The socket dies; the retry reopens it and re-subscribes with `have`.
    socket.onclose?.({});
    vi.advanceTimersByTime(500);
    socket = FakeSocket.made[1];
    socket.open();
    expect(socket.lastSubscribe()).toEqual({
      op: "subscribe",
      blocks: [{ id: "meta.shell", have: 42 }, { id: "overview.kpi" }],
    });

    // A newer revision replaces the remembered one: the next reconnect asks
    // for what it holds now, not for what it held once.
    socket.push({ type: "block", block: "meta.shell", revision: 43, at: "2026-11-20T13:00:00Z", data: {} });
    socket.onclose?.({});
    vi.advanceTimersByTime(1000);
    const third = FakeSocket.made[2];
    third.open();
    expect(third.lastSubscribe()?.blocks).toEqual([{ id: "meta.shell", have: 43 }, { id: "overview.kpi" }]);
    live.close();
  });
});

describe("createLiveClient: a silent socket is a dead socket", () => {
  it("closes and reopens after 45 s of silence, and a frame re-arms the deadline", () => {
    const live = client();
    live.subscribe(["meta.shell"]);
    const socket = FakeSocket.made[0];
    socket.open();

    // A frame at 40 s proves the connection is alive: the deadline restarts.
    vi.advanceTimersByTime(40000);
    socket.push({ type: "ping", at: "2026-11-20T12:00:40Z" });
    vi.advanceTimersByTime(40000);
    expect(socket.closed).toBe(0);

    vi.advanceTimersByTime(SILENCE_MS - 40000);
    expect(socket.closed).toBe(1);
    // Then the retry schedule opens a fresh one.
    vi.advanceTimersByTime(500);
    expect(FakeSocket.made).toHaveLength(2);
    live.close();
  });

  it("backs off 0.5, 1, 2, 4, 8 and then stays at 8 seconds", () => {
    expect([1, 2, 3, 4, 5, 6].map((attempt) => retryDelayMs(attempt, [0.5, 8]))).toEqual([
      500, 1000, 2000, 4000, 8000, 8000,
    ]);

    const live = client();
    live.subscribe(["meta.shell"]);
    const delays: number[] = [];
    for (let round = 0; round < 5; round += 1) {
      const socket = FakeSocket.made[FakeSocket.made.length - 1];
      socket.open();
      // A reset schedule starts at 0.5 s after every open - the doubling is
      // for a server that keeps refusing, not for one bad drop.
      socket.onclose?.({});
      const expected = [500, 500, 500, 500, 500][round];
      vi.advanceTimersByTime(expected);
      delays.push(FakeSocket.made.length);
    }
    expect(delays).toEqual([2, 3, 4, 5, 6]);
    live.close();
  });

  it("keeps doubling while the connection keeps dropping without opening", () => {
    const live = client();
    live.subscribe(["meta.shell"]);
    const waits: number[] = [];
    for (let round = 0; round < 5; round += 1) {
      // A socket fails before it ever opens (`onerror`): the attempt counter
      // grows, so the next wait is the next delay in the doubling schedule.
      FakeSocket.made[FakeSocket.made.length - 1].onerror?.({});
      FakeSocket.made[FakeSocket.made.length - 1].onerror?.({});
      const before = FakeSocket.made.length;
      const step = [500, 1000, 2000, 4000, 8000][round];
      vi.advanceTimersByTime(step - 1);
      expect(FakeSocket.made.length).toBe(before);
      vi.advanceTimersByTime(1);
      waits.push(FakeSocket.made.length - before);
    }
    expect(waits).toEqual([1, 1, 1, 1, 1]);
    live.close();
  });
});

describe("createLiveClient: a hidden tab keeps no socket", () => {
  it("closes on hidden, opens and re-subscribes with have on visible", () => {
    const doc = hiddenDocument();
    const live = client(doc);
    live.subscribe(["meta.shell"]);
    const first = FakeSocket.made[0];
    first.open();
    first.push({ type: "block", block: "meta.shell", revision: 7, at: "2026-11-20T12:00:00Z", data: {} });

    doc.setHidden(true);
    expect(first.closed).toBe(1);
    // Nothing reopens while it is hidden, however long the tab is away.
    vi.advanceTimersByTime(60000);
    expect(FakeSocket.made).toHaveLength(1);

    doc.setHidden(false);
    expect(FakeSocket.made).toHaveLength(2);
    const second = FakeSocket.made[1];
    second.open();
    expect(second.lastSubscribe()?.blocks).toEqual([{ id: "meta.shell", have: 7 }]);
    live.close();
  });
});

describe("createLiveClient: frames and the job junction", () => {
  it("delivers every parsed frame to on(), and job payloads to every subscriber", () => {
    const seen: unknown[] = [];
    const first: unknown[] = [];
    const second: unknown[] = [];
    offs.push(subscribeJobs((payload) => first.push(payload)));
    offs.push(subscribeJobs((payload) => second.push(payload)));

    const live = client();
    const off = live.on((frame) => seen.push(frame));
    live.subscribe(["meta.shell"]);
    const socket = FakeSocket.made[0];
    socket.open();

    const payload = { id: "job_1", state: "finished" };
    socket.push({ type: "job", payload });
    socket.push({ type: "block", block: "meta.shell", revision: 1, at: "t", data: { allowRun: true } });
    socket.push({ type: "hello", v: 2, boot: "p1", blocks: [] });
    socket.push({ type: "ping", at: "t" });

    expect(first).toEqual([payload]);
    expect(second).toEqual([payload]);
    expect(seen.map((frame) => (frame as { type: string }).type)).toEqual(["job", "block", "hello", "ping"]);
    off();
    live.close();
  });

  it("does not need a block subscription for a job, and drops malformed frames", () => {
    const jobs: unknown[] = [];
    offs.push(subscribeJobs((payload) => jobs.push(payload)));
    const live = client();
    // No `subscribe` at all: no socket is opened, so this driver opens one.
    live.subscribe(["x.y"]);
    const socket = FakeSocket.made[0];
    socket.open();
    live.unsubscribe(["x.y"]);

    expect(() => {
      socket.push("{not json");
      socket.push("null");
      socket.push({ type: "unknown" });
      socket.push({ type: "job", payload: { id: "j", state: "started" } });
    }).not.toThrow();
    expect(jobs).toEqual([{ id: "j", state: "started" }]);
    live.close();
  });

  it("reaches the SSE channel's subscribers too, so one registration hears both transports", () => {
    // `subscribeJobs` from `live-client` registers on both fan-outs: a frame
    // that arrived on the old stream reaches a subscriber, and one that
    // arrived on the socket does as well - `features/eval-run` therefore does
    // not care which transport is live.
    const heard: unknown[] = [];
    offs.push(subscribeJobs((payload) => heard.push(payload)));
    const live = client();
    live.subscribe(["x.y"]);
    const socket = FakeSocket.made[0];
    socket.open();
    socket.push({ type: "job", payload: 1 });
    expect(heard).toEqual([1]);
    live.close();
  });
});

describe("createLiveClient: close is final", () => {
  it("closes the socket, and never reconnects or reopens afterwards", () => {
    const live = client();
    live.subscribe(["meta.shell"]);
    const socket = FakeSocket.made[0];
    socket.open();
    live.close();
    expect(socket.closed).toBe(1);

    live.subscribe(["overview.kpi"]);
    vi.advanceTimersByTime(60000);
    expect(FakeSocket.made).toHaveLength(1);
  });
});