// Owner test for item 5's `events.ts`: the stream, dispatched by body type.
//
// The server sends no `event:` line, so a client that listened for named
// events would never hear anything - and that failure is silent. The owner
// behaviours are therefore about *which frames do what*:
//
//   * `invalidate` and `reload` reach `onFrame`;
//   * `hello` and `ping` reach neither `onFrame` nor `subscribeJobs` (they are
//     liveness, not news - a board that reloaded on every 20 s `ping` would
//     poll a hidden tab through the socket);
//   * `job` reaches `onFrame` and every `subscribeJobs` subscriber;
//   * a malformed line is dropped, not thrown;
//   * `close` detaches and closes, and closing twice is harmless.
//
// The stream is a double (`factory`), because an `EventSource` cannot be
// driven from a test: the double is the one thing the browser's stream and the
// test share, which is why `openEventStream` takes the factory at all.

import { afterEach, describe, expect, it, vi } from "vitest";

import { openEventStream, parseFrame, subscribeJobs } from "./events";
import type { EventFrame, StreamSource } from "./index";

/** One fake `EventSource`: records its URL and lets a test push frames. */
class FakeSource implements StreamSource {
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  closed = 0;
  constructor(readonly url: string) {}

  push(data: string): void {
    this.onmessage?.({ data });
  }

  pushFrame(frame: unknown): void {
    this.push(JSON.stringify(frame));
  }

  close(): void {
    this.closed += 1;
  }
}

/** The factory `openEventStream` is given, plus the source it made. */
function stream() {
  const made: FakeSource[] = [];
  const factory = (url: string) => {
    const source = new FakeSource(url);
    made.push(source);
    return source;
  };
  return { made, factory, get last() { return made[made.length - 1]; } };
}

const unsubscribers: (() => void)[] = [];

afterEach(() => {
  while (unsubscribers.length) unsubscribers.pop()!();
});

describe("openEventStream: the frame type lives in the body", () => {
  it("opens /api/events and delivers invalidate and reload to onFrame", () => {
    const frames = stream();
    const seen: EventFrame[] = [];
    const close = openEventStream((frame) => seen.push(frame), { factory: frames.factory });

    expect(frames.last.url).toBe("/api/events");

    frames.last.pushFrame({ v: 1, type: "invalidate", revision: 8, at: "t", payload: { sections: ["summary.cost"] } });
    frames.last.pushFrame({ v: 1, type: "reload", revision: 9, at: "t", payload: { reason: "behind" } });

    expect(seen).toEqual([
      { v: 1, type: "invalidate", revision: 8, at: "t", payload: { sections: ["summary.cost"] } },
      { v: 1, type: "reload", revision: 9, at: "t", payload: { reason: "behind" } },
    ]);
    close();
  });

  it("lets hello and ping reach neither onFrame nor subscribeJobs", () => {
    // The item's negative case, asserted on both channels at once: a `ping` is
    // what a board would refresh on if it treated every frame as news.
    const frames = stream();
    const seen: EventFrame[] = [];
    const jobs: unknown[] = [];
    unsubscribers.push(subscribeJobs((payload) => jobs.push(payload)));
    const close = openEventStream((frame) => seen.push(frame), { factory: frames.factory });

    frames.last.pushFrame({ v: 1, type: "hello", revision: 3, at: "t", payload: { journal: true } });
    frames.last.pushFrame({ v: 1, type: "ping", revision: 3, at: "t", payload: {} });
    frames.last.pushFrame({ v: 1, type: "ping", revision: 3, at: "t" });

    // The handlers saw the bytes - the stream did not throw them away before
    // parsing - and the consumers received nothing.
    expect(frames.last.onmessage).toBeTypeOf("function");
    expect(jobs).toEqual([]);
    expect(seen).toEqual([]);
    close();
  });

  it("routes job frames to onFrame and to every subscribeJobs subscriber", () => {
    const frames = stream();
    const seen: EventFrame[] = [];
    const first: unknown[] = [];
    const second: unknown[] = [];
    unsubscribers.push(subscribeJobs((payload) => first.push(payload)));
    unsubscribers.push(subscribeJobs((payload) => second.push(payload)));
    const close = openEventStream((frame) => seen.push(frame), { factory: frames.factory });

    const payload = { id: "job_1", state: "done" };
    frames.last.pushFrame({ v: 1, type: "job", revision: null, at: "t", payload });

    expect(seen).toHaveLength(1);
    expect(seen[0].type).toBe("job");
    expect(first).toEqual([payload]);
    expect(second).toEqual([payload]);
    close();
  });

  it("stops delivering a job to a subscriber that unsubscribed", () => {
    const frames = stream();
    const jobs: unknown[] = [];
    const off = subscribeJobs((payload) => jobs.push(payload));
    const close = openEventStream(() => {}, { factory: frames.factory });

    frames.last.pushFrame({ v: 1, type: "job", payload: 1 });
    off();
    frames.last.pushFrame({ v: 1, type: "job", payload: 2 });

    expect(jobs).toEqual([1]);
    close();
  });
});

describe("openEventStream: malformed input and teardown", () => {
  it("drops a line that is not JSON, or whose type is unknown, without throwing", () => {
    const frames = stream();
    const seen: EventFrame[] = [];
    const close = openEventStream((frame) => seen.push(frame), { factory: frames.factory });

    expect(() => {
      frames.last.push("{\"type\": \"inval");
      frames.last.push("null");
      frames.last.push("42");
      frames.last.pushFrame({ type: "unknown-kind", payload: {} });
      frames.last.pushFrame({ type: "job" });
      frames.last.pushFrame({ v: 1, type: "invalidate", revision: 1, at: "t", payload: {} });
    }).not.toThrow();

    // Only the well-formed frame landed.
    expect(seen).toHaveLength(1);
    expect(seen[0].type).toBe("invalidate");
    close();
  });

  it("closes the source and detaches its handlers, twice without error", () => {
    const frames = stream();
    const seen: EventFrame[] = [];
    const close = openEventStream((frame) => seen.push(frame), { factory: frames.factory });

    close();
    expect(frames.last.closed).toBe(1);
    expect(frames.last.onmessage).toBeNull();

    // A frame pushed after close is not delivered (simulating a queued event).
    frames.last.pushFrame({ type: "invalidate" });
    expect(seen).toEqual([]);

    expect(() => close()).not.toThrow();
    expect(frames.last.closed).toBe(1);
  });

  it("reports a broken connection to onError, and stays quiet after close", () => {
    const frames = stream();
    const errors: unknown[] = [];
    const close = openEventStream(() => {}, { factory: frames.factory, onError: (event) => errors.push(event) });

    frames.last.onerror?.({ type: "error" });
    expect(errors).toHaveLength(1);

    close();
    frames.last.onerror?.({ type: "error" });
    expect(errors).toHaveLength(1);
  });
});

describe("parseFrame", () => {
  it("returns the frame for each known type and null for everything else", () => {
    expect(parseFrame('{"type":"hello"}')?.type).toBe("hello");
    expect(parseFrame('{"type":"ping"}')?.type).toBe("ping");
    expect(parseFrame('{"type":"reload"}')?.type).toBe("reload");
    expect(parseFrame('{"type":"invalidate","payload":{"sections":["a"]}}')).toMatchObject({
      payload: { sections: ["a"] },
    });
    expect(parseFrame('{"type":"job","payload":{}}')).toEqual({ type: "job", payload: {} });

    expect(parseFrame("")).toBeNull();
    expect(parseFrame("[]")).toBeNull();
    expect(parseFrame('{"type":7}')).toBeNull();
    expect(parseFrame('{"payload":{"x":1}}')).toBeNull();
  });

  it("is not called through a named listener - the double never registers one", () => {
    // The regression this item names: a client that used `addEventListener`
    // for `invalidate` would still pass every assertion above, because the
    // double never fires named events. `onmessage` is the only channel.
    const frames = stream();
    const close = openEventStream(vi.fn(), { factory: frames.factory });
    expect(frames.last.onmessage).toBeTypeOf("function");
    close();
  });
});
