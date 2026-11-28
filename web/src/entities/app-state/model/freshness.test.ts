// Owner test for the header indicator's rule (redesign-foundation R3.1-R3.4).
//
// The rule is pure, so this file is table-driven: a boot document, the blocks'
// own stamps and the socket's answer produce exactly one of four states. The
// four scenarios the design names are each a case:
//
//   * `boot === null`            -> `connecting`, moment `DASH`;
//   * `builtAt: "not-a-date"`    -> `cache`, age `DASH`, moment from the blocks;
//   * open socket                -> `live`;
//   * closed past 500 ms         -> `offline`, whatever `bootStale` says.
//
// It lives beside the rule, in the entity, because `shared` may not import
// `entities`: the *drawing* test (`shared/ui/top-bar`) can only see what the
// visible component says, and the rule itself is tested where it is written.

import { describe, expect, it } from "vitest";

import { DASH, shortDateTime } from "@/shared/lib";

import type { BlockStates } from "./block-state";
import {
  CONNECT_GRACE_MS,
  freshAgeSeconds,
  freshnessState,
  momentStamp,
  newestAt,
  readableBuiltAt,
} from "./freshness";

/** A clock the test owns: every call is relative to one made-up "now". */
const NOW = Date.parse("2026-11-20T12:00:00Z");

/** A held block, as the store keeps it. */
function held(at: string, source: "boot" | "live" = "live", stale = false): BlockStates[string] {
  return { revision: 1, at, source, stale, warnings: [], error: null };
}

/** A boot document built `secondsAgo` before the test's "now". */
function boot(
  secondsAgo: number,
  builtAt = new Date(NOW - secondsAgo * 1000).toISOString(),
): { builtAt: string; stale: boolean } {
  return { builtAt, stale: false };
}

describe("freshness: the moment's chain", () => {
  it("prints a readable builtAt, never an unreadable one", () => {
    expect(readableBuiltAt(boot(10))).toBe(true);
    expect(readableBuiltAt(boot(10, "not-a-date"))).toBe(false);
    expect(readableBuiltAt(null)).toBe(false);
  });

  it("falls back to the newest block stamp, and only then to nothing", () => {
    const states: BlockStates = {
      "meta.shell": held("2026-11-20T11:00:00Z"),
      "overview.kpi": held("2026-11-20T11:30:00Z"),
    };
    expect(newestAt(states, ["meta.shell", "overview.kpi"])).toBe("2026-11-20T11:30:00Z");
    // A readable boot stamp wins over the blocks.
    expect(momentStamp(boot(10), states, ["meta.shell", "overview.kpi"])).toBe(boot(10).builtAt);
    // An unreadable one does not: the blocks answer instead.
    expect(momentStamp(boot(10, "not-a-date"), states, ["meta.shell", "overview.kpi"])).toBe(
      "2026-11-20T11:30:00Z",
    );
    // With no source at all the moment is `null`, which the badge prints as DASH.
    expect(momentStamp(null, {}, ["meta.shell"])).toBeNull();
    expect(shortDateTime(momentStamp(null, {}, []))).toBe(DASH);
  });

  it("measures the age in seconds, and refuses to measure an unreadable one", () => {
    expect(freshAgeSeconds(boot(149), NOW)).toBe(149);
    expect(freshAgeSeconds(boot(149, "not-a-date"), NOW)).toBeNull();
    expect(freshAgeSeconds(null, NOW)).toBeNull();
  });
});

describe("freshness: the four states", () => {
  it("boot === null inside the grace window is connecting, with DASH as the moment", () => {
    expect(freshnessState(null, {}, ["meta.shell"], false, 0, NOW)).toBe("connecting");
    expect(momentStamp(null, {}, ["meta.shell"])).toBeNull();
    expect(freshAgeSeconds(null, NOW)).toBeNull();
  });

  it("boot === null with the socket open is live, and still has no moment", () => {
    expect(freshnessState(null, {}, ["meta.shell"], true, 0, NOW)).toBe("live");
  });

  it("an unreadable builtAt is cache with a dash for the age", () => {
    const unreadable = boot(0, "not-a-date");
    const states: BlockStates = { "meta.shell": held("2026-11-20T11:30:00Z", "boot", true) };
    const state = freshnessState(unreadable, states, ["meta.shell"], false, CONNECT_GRACE_MS, NOW);
    expect(state).toBe("cache");
    expect(freshAgeSeconds(unreadable, NOW)).toBeNull();
    // The moment comes from the blocks, not from the unreadable string.
    expect(momentStamp(unreadable, states, ["meta.shell"])).toBe("2026-11-20T11:30:00Z");
  });

  it("an open socket with fresh blocks is live; a stale boot value keeps it in cache", () => {
    const fresh: BlockStates = { "meta.shell": held("2026-11-20T11:59:59Z") };
    expect(freshnessState(boot(1), fresh, ["meta.shell"], true, 5000, NOW)).toBe("live");

    const staleBoot: BlockStates = { "meta.shell": held("2026-11-20T11:30:00Z", "boot", true) };
    expect(freshnessState(boot(1), staleBoot, ["meta.shell"], true, 5000, NOW)).toBe("cache");
  });

  it("an old boot age is cache even with an open socket", () => {
    const fresh: BlockStates = { "meta.shell": held("2026-11-20T11:59:59Z") };
    // 400 s > BOOT_STALE_MS (300 s): the client's own clock is the second opinion.
    expect(freshnessState(boot(400), fresh, ["meta.shell"], true, 5000, NOW)).toBe("cache");
  });

  it("a socket closed past the grace window is offline, whatever the boot says", () => {
    const fresh: BlockStates = { "meta.shell": held("2026-11-20T11:59:59Z") };
    // Boot present and stale: `cache` would be the state if the socket mattered not.
    expect(freshnessState(boot(400), fresh, ["meta.shell"], false, CONNECT_GRACE_MS, NOW)).toBe("cache");
    expect(freshnessState(boot(400), fresh, ["meta.shell"], false, CONNECT_GRACE_MS + 1, NOW)).toBe("offline");
    // No boot at all: still offline - a closed socket is a closed socket.
    expect(freshnessState(null, {}, ["meta.shell"], false, 2000, NOW)).toBe("offline");
  });

  it("inside the grace window a closed socket is connecting, not offline", () => {
    const fresh: BlockStates = { "meta.shell": held("2026-11-20T11:59:59Z") };
    expect(freshnessState(boot(1), fresh, ["meta.shell"], false, CONNECT_GRACE_MS, NOW)).toBe("connecting");
  });
});
