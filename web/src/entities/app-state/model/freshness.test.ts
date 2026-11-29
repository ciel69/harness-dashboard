// Owner test for the header indicator's rule (redesign-foundation R3.1-R3.5).
//
// The rule is pure, so this file is table-driven: the socket's answer and the
// time since the shell mounted produce exactly one of three states. The point
// of the change is what the state is *not*: an open socket is `live` whether or
// not a frame has moved since the page was built, because the transport is
// what the badge names and the moment's clock carries the data's age.
//
//   * closed inside the 500 ms grace  -> `connecting`;
//   * open, at any age of the data    -> `live`;
//   * closed past the grace window    -> `offline`.
//
// The moment's chain is a separate question and keeps its own cases: a readable
// `boot.builtAt`, else the newest block stamp, else nothing (`DASH`).
//
// It lives beside the rule, in the entity, because `shared` may not import
// `entities`: the *drawing* test (`shared/ui/top-bar`) can only see what the
// visible component says, and the rule itself is tested where it is written.

import { describe, expect, it } from "vitest";

import { localClock } from "@/shared/lib";

import type { BlockStates } from "./block-state";
import {
  CONNECT_GRACE_MS,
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
    // With no source at all the moment is `null`, and the badge prints nothing.
    expect(momentStamp(null, {}, ["meta.shell"])).toBeNull();
  });

  it("formats the moment as a local clock time, not as the raw stamp", () => {
    // The chain hands over the raw stamp; the formatter prints the reader's own
    // zone. The zone itself is pinned in `shared/lib/format.test.ts`, where the
    // formatter lives.
    const stamp = momentStamp(boot(0), {}, ["meta.shell"]);
    expect(stamp).toBe("2026-11-20T12:00:00.000Z");
    expect(localClock(stamp)).toMatch(/^\d{2}:\d{2}$/);
  });
});

describe("freshness: the three states of the transport", () => {
  it("a closed socket inside the grace window is connecting", () => {
    expect(freshnessState(false, 0)).toBe("connecting");
    expect(freshnessState(false, CONNECT_GRACE_MS)).toBe("connecting");
  });

  it("a closed socket past the grace window is offline", () => {
    expect(freshnessState(false, CONNECT_GRACE_MS + 1)).toBe("offline");
    expect(freshnessState(false, 60_000)).toBe("offline");
  });

  it("an open socket is live, at any age of the data", () => {
    // Once from the moment of mounting...
    expect(freshnessState(true, 0)).toBe("live");
    // ...and long after the boot document aged past `BOOT_STALE_MS`: no frame
    // having arrived is not a reason to call a healthy socket a cache.
    expect(freshnessState(true, 400_000)).toBe("live");
  });
});
