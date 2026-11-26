// Owner test for `features/live`: the open page's blocks on one socket.
//
// The shell hands `useLiveBlocks` a function of the current route; this test
// drives that function directly and inspects the socket the composable made.
// The behaviours are requirement 5.1/5.2, each with its negative:
//
//   * a route change subscribes **only the difference**: a block two pages
//     share is not re-subscribed, the leaves are unsubscribed;
//   * `[]` is `meta.shell` and nothing else - the `/api/otel/*` pages load no
//     board;
//   * frames reach the store: a `block` through `applyBlock`, an `error`
//     through `applyError`, and `hello`/`ping`/`job` through neither (the job
//     junction is `shared/api`'s, and the client already fans it out);
//   * `stop()` closes the socket.

import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAppState } from "../../../entities/app-state";

import { liveIdsFor, SHELL_BLOCK, useLiveBlocks } from "./useLiveBlocks";

/** The fake socket: open/close, and the frames it was sent. */
class FakeSocket {
  static OPEN = 1;
  static readonly made: FakeSocket[] = [];

  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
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

  open(): void {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.();
  }

  push(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }

  /** Every block id this socket was asked to subscribe/ unsubscribe. */
  blocksOf(op: string): string[] {
    return this.sent
      .map((item) => JSON.parse(item) as { op: string; blocks: Array<{ id: string }> })
      .filter((item) => item.op === op)
      .flatMap((item) => item.blocks.map((block) => block.id));
  }
}

/** The latest socket the composable opened. */
function lastSocket(): FakeSocket {
  return FakeSocket.made[FakeSocket.made.length - 1];
}

beforeEach(() => {
  FakeSocket.made.length = 0;
  // The composable resolves the board from the active Pinia, so each test gets
  // a fresh store instead of the previous test's blocks and errors.
  setActivePinia(createPinia());
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

/** Wires the composable over the fake socket, with a mutable route. */
function wire(route: { blocks?: string[] }) {
  const live = useLiveBlocks(() => liveIdsFor(route.blocks), {
    url: "ws://test/api/live",
    WebSocketCtor: FakeSocket as unknown as typeof WebSocket,
    document: null,
  });
  return { store: useAppState(), live, route };
}

describe("liveIdsFor: the shell block is always there", () => {
  it("is [meta.shell] for a page with blocks: [], and no ids for an un-migrated page", () => {
    expect(liveIdsFor([])).toEqual([SHELL_BLOCK]);
    expect(liveIdsFor(undefined)).toEqual([SHELL_BLOCK]);
    expect(liveIdsFor(["overview.kpi", "meta.shell"])).toEqual([SHELL_BLOCK, "overview.kpi"]);
  });
});

describe("useLiveBlocks: one socket, the difference on navigation", () => {
  it("subscribes the full set at first, and only the difference on a route change", () => {
    const route: { blocks?: string[] } = {
      blocks: ["overview.kpi", "overview.money", "overview.trend", "tasks.rows"],
    };
    const { live } = wire(route);
    expect(FakeSocket.made).toHaveLength(1);
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual([
      SHELL_BLOCK,
      "overview.kpi",
      "overview.money",
      "overview.trend",
      "tasks.rows",
    ]);

    // overview → money: five ids shared, two new, three gone.
    socket.sent.length = 0;
    route.blocks = ["overview.kpi", "overview.money", "overview.trend", "projects.list", "money.by-project"];
    live.sync();
    expect(socket.blocksOf("unsubscribe")).toEqual(["tasks.rows"]);
    expect(socket.blocksOf("subscribe")).toEqual(["projects.list", "money.by-project"]);

    // The socket was reused: a route change is not a reconnect.
    expect(FakeSocket.made).toHaveLength(1);
    live.stop();
  });

  it("does not re-subscribe a shared block across two routes", () => {
    const route: { blocks?: string[] } = { blocks: ["tasks.rows", "projects.list"] };
    const { live } = wire(route);
    const socket = lastSocket();
    socket.open();
    socket.sent.length = 0;

    route.blocks = ["tasks.rows", "overview.specs"];
    live.sync();
    // `tasks.rows` is shared: it is neither subscribed again nor unsubscribed.
    expect(socket.blocksOf("subscribe")).toEqual(["overview.specs"]);
    expect(socket.blocksOf("unsubscribe")).toEqual(["projects.list"]);
    live.stop();
  });

  it("blocks: [] subscribes only meta.shell and unsubscribes the page's blocks", () => {
    const route: { blocks?: string[] } = { blocks: ["overview.kpi"] };
    const { live } = wire(route);
    const socket = lastSocket();
    socket.open();
    socket.sent.length = 0;

    route.blocks = [];
    live.sync();
    expect(socket.blocksOf("subscribe")).toEqual([]);
    expect(socket.blocksOf("unsubscribe")).toEqual(["overview.kpi"]);
    live.stop();
  });
});

describe("useLiveBlocks: frames reach the store", () => {
  it("routes a block frame to applyBlock and an error frame to applyError", () => {
    const { store, live } = wire({ blocks: ["overview.kpi"] });
    const socket = lastSocket();
    socket.open();

    socket.push({
      type: "block",
      block: "overview.kpi",
      revision: 5,
      at: "2026-11-20T12:00:00Z",
      data: { summary: { window: 30 } },
    });
    expect(store.blockStates["overview.kpi"]).toMatchObject({ revision: 5, source: "live", error: null });
    expect(store.has(["overview.kpi"])).toBe(true);

    socket.push({ type: "error", block: "overview.kpi", code: "collector_failed", message: "boom" });
    expect(store.blockError("overview.kpi")).toEqual({ code: "collector_failed", message: "boom" });
    live.stop();
  });

  it("drops hello, ping and job - they are the client's and the junction's business", () => {
    const { store, live } = wire({ blocks: ["overview.kpi"] });
    const socket = lastSocket();
    socket.open();

    socket.push({ type: "hello", v: 2, boot: "p1", blocks: [] });
    socket.push({ type: "ping", at: "t" });
    socket.push({ type: "job", payload: { id: "j" } });

    expect(store.blockStates).toEqual({});
    expect(store.has(["overview.kpi"])).toBe(false);
    live.stop();
  });
});

describe("useLiveBlocks: lifecycle", () => {
  it("stop() closes the only socket", () => {
    const { live } = wire({ blocks: ["overview.kpi"] });
    const socket = lastSocket();
    socket.open();
    live.stop();
    expect(socket.closed).toBe(1);
    expect(live.isOpen()).toBe(false);
  });

  it("leaves no socket when it never synced", () => {
    const live = useLiveBlocks(() => [SHELL_BLOCK], {
      immediate: false,
      WebSocketCtor: FakeSocket as unknown as typeof WebSocket,
    });
    expect(FakeSocket.made).toHaveLength(0);
    live.stop();
    expect(FakeSocket.made).toHaveLength(0);
  });
});