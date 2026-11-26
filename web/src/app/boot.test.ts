// Owner test for `app/boot.ts`: the inlined boot block, read before the mount.
//
// The element is the one place a malformed document reaches the app before any
// of our code runs, so the read is defensive on purpose and the cases are its
// contract (requirement 4.5 and its edge cases):
//
//   * a well-formed payload becomes a typed `Boot` - `stale` at both levels, a
//     block whose `stale` is mandatory;
//   * a missing element, an empty body, `null`, a value that is not an object,
//     JSON that does not parse, a `v` this client does not speak, and a boot
//     without its own `stale` are all `null` - the client then works from the
//     socket;
//   * a block missing its mandatory fields is dropped, and the rest still paint
//     - the boot is not discarded for one bad block.

import { beforeEach, describe, expect, it } from "vitest";

import { BOOT_ELEMENT_ID, readBoot } from "./boot";

/** Puts `text` into the boot element - the marker the server replaces. */
function inline(text: string): void {
  document.body.innerHTML = `<script id="${BOOT_ELEMENT_ID}" type="application/json">${text}</script>`;
}

/** A well-formed boot payload. */
function payload() {
  return {
    v: 1,
    builtAt: "2026-11-20T11:55:00Z",
    stale: false,
    blocks: {
      "meta.shell": {
        revision: 12,
        at: "2026-11-20T11:54:00Z",
        data: { allowRun: true },
        stale: false,
        warnings: ["pricing missing"],
      },
      "overview.kpi": {
        revision: 13,
        at: "2026-11-20T11:55:00Z",
        data: { summary: { window: 30 } },
        stale: true,
      },
    },
  };
}

beforeEach(() => {
  document.body.innerHTML = "";
});

describe("readBoot: a valid payload", () => {
  it("returns a typed Boot with both stale flags and each block's fields", () => {
    inline(JSON.stringify(payload()));
    const boot = readBoot(document);

    expect(boot).not.toBeNull();
    expect(boot?.v).toBe(1);
    expect(boot?.builtAt).toBe("2026-11-20T11:55:00Z");
    expect(boot?.stale).toBe(false);
    expect(boot?.blocks["meta.shell"]).toEqual({
      revision: 12,
      at: "2026-11-20T11:54:00Z",
      data: { allowRun: true },
      stale: false,
      warnings: ["pricing missing"],
    });
    // The mandatory per-block flag: a stale block stays stale, it is not
    // defaulted away.
    expect(boot?.blocks["overview.kpi"]?.stale).toBe(true);
    expect(boot?.blocks["overview.kpi"]?.warnings).toBeUndefined();
  });
});

describe("readBoot: everything else is null", () => {
  it("is null with no element, an empty body, or a null marker", () => {
    expect(readBoot(document)).toBeNull();
    inline("");
    expect(readBoot(document)).toBeNull();
    inline("null");
    expect(readBoot(document)).toBeNull();
  });

  it("is null for broken JSON and for a value that is not an object", () => {
    inline('{"v": 1, "blocks": ');
    expect(readBoot(document)).toBeNull();
    inline("42");
    expect(readBoot(document)).toBeNull();
    inline("[]");
    expect(readBoot(document)).toBeNull();
  });

  it("is null for a version it does not speak, missing builtAt, or a missing root stale", () => {
    inline(JSON.stringify({ ...payload(), v: 2 }));
    expect(readBoot(document)).toBeNull();

    const noBuilt = { ...payload(), builtAt: undefined };
    inline(JSON.stringify(noBuilt));
    expect(readBoot(document)).toBeNull();

    const noStale = { ...payload(), stale: undefined };
    inline(JSON.stringify(noStale));
    expect(readBoot(document)).toBeNull();
  });

  it("drops one block without its mandatory stale, and keeps the rest", () => {
    const broken = payload();
    // A block whose `stale` is absent is not a boot value the banner can trust.
    inline(JSON.stringify({ ...broken, blocks: { ...broken.blocks, "overview.kpi": { revision: 1, at: "t", data: {} } } }));
    const boot = readBoot(document);
    expect(boot).not.toBeNull();
    expect(Object.keys(boot?.blocks ?? {})).toEqual(["meta.shell"]);
  });

  it("a document without the element (a plain node process) is null, not a throw", () => {
    expect(readBoot(null)).toBeNull();
    expect(readBoot(undefined)).toBeNull();
  });
});