// Owner test for `shared/config/storage-keys`: the keys are the legacy page's.
//
// A `localStorage` key is a contract with the user's browser. `src/state.js`
// writes `harness.lang`, `harness.density` and `harness.metric` today, and the
// whole point of moving them into a typed module is that the Vue client reads
// and writes the *same* three strings - otherwise every preference a user set
// before the rebuild quietly resets to the default on the first visit after it.
//
// The legacy file is the source of truth while it exists (task 23 deletes it),
// so the check reads the constants out of it rather than restating them here: a
// test that duplicated the literals could pass while both copies drifted from
// the browser. When `src/` is gone this test goes with it, and the module's own
// values become the reference.
//
// The negative half matters as much: a rename is exactly the change a reviewer
// would wave through ("just a constant"), and it is the one that loses data.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { DENSITY_KEY, LANG_KEY, LANGUAGES, METRIC_KEY } from "@/shared/config";

// The test's own directory, spelled from the module URL rather than assumed:
// `web/src/shared/config`. `fileURLToPath` is the same route
// `web/tests/check-fsd.test.ts` takes to reach the repository.
const HERE = path.dirname(fileURLToPath(import.meta.url));

/** `web/src/`, the tree a second spelling would hide in. */
const WEB_SRC = path.resolve(HERE, "..", "..");

/** `<repo>/src/state.js`, read from disk: the legacy key spellings live there. */
const LEGACY_STATE = path.resolve(WEB_SRC, "..", "..", "src", "state.js");

/** This module, which is of course allowed to contain its own values. */
const STORAGE_KEYS_MODULE = path.join(WEB_SRC, "shared", "config", "storage-keys.ts");

/** The string a legacy `export const NAME = '...'` assigns, or `null`. */
function legacyConstant(source: string, name: string): string | null {
  const match = new RegExp(`export const ${name} = '([^']*)';`).exec(source);
  return match === null ? null : match[1];
}

/**
 * Every source file under `dir` containing `literal`, as absolute paths.
 *
 * Tests are included on purpose: a test that hard-codes the key is the second
 * spelling, not a check of it. Comments are not stripped - the failure mode
 * being prevented is a value, and values are quoted.
 */
function occurrences(dir: string, literal: string): string[] {
  const hits: string[] = [];
  const walk = (current: string): void => {
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const absolute = path.join(current, entry.name);
      if (entry.isDirectory()) {
        walk(absolute);
      } else if (/\.(ts|vue|js|json)$/.test(entry.name) && fs.readFileSync(absolute, "utf8").includes(literal)) {
        hits.push(absolute);
      }
    }
  };
  walk(dir);
  return hits.sort();
}

describe("storage keys", () => {
  const legacy = fs.readFileSync(LEGACY_STATE, "utf8");

  it("spells the language key exactly as src/state.js does", () => {
    // `undefined !== 'harness.lang'` for any typo, so this is the whole check.
    expect(legacyConstant(legacy, "LANG_KEY")).toBe(LANG_KEY);
  });

  it("spells the density and metric keys exactly as src/state.js does", () => {
    expect(legacyConstant(legacy, "DENSITY_KEY")).toBe(DENSITY_KEY);
    expect(legacyConstant(legacy, "METRIC_KEY")).toBe(METRIC_KEY);
  });

  it("reads the legacy constants at all (a reworded legacy file must not pass silently)", () => {
    // Without this, a regex that matches nothing would compare `null` to a real
    // key and fail confusingly, or worse - if both sides were null - pass.
    expect(legacyConstant(legacy, "LANG_KEY")).toBeTypeOf("string");
    expect(legacyConstant(legacy, "NOPE_NOT_THERE")).toBeNull();
  });

  it("names the two languages the dictionary is written in, in switcher order", () => {
    expect([...LANGUAGES]).toEqual(["en", "ru"]);
  });

  it("is the only spelling of the language key in client code", () => {
    // One key, three consumers (the runtime, the switcher, the legacy page). A
    // second literal in *code* under `web/src` is the bug this file exists to
    // prevent: the two would drift and only one would be migrated. Prose in a
    // comment is not a spelling, so the search is for a quoted literal.
    expect(occurrences(WEB_SRC, `"${LANG_KEY}"`)).toEqual([STORAGE_KEYS_MODULE]);
  });
});
