// Owner test for `shared/config/storage-keys`: the keys are the browser's.
//
// A `localStorage` key is a contract with a browser that already holds a value
// under it, not an implementation detail: `harness.lang`, `harness.density` and
// `harness.metric` are the three strings the legacy page wrote, and a new
// spelling is a different key, so every user who picked a language, a density
// or a granularity before the rebuild silently gets the default on the next
// visit. Task 23 deleted the legacy tree, which makes this module the only copy
// of those strings - so the literals are written down here, byte for byte, and
// the readers/writers are driven through them.
//
// The literals come first on purpose. A test that asked the module for its own
// value and compared it to a second copy of the module would pass while both
// drifted from the browser; the strings below are the browser's side.

import { beforeEach, describe, expect, it, vi } from "vitest";

import { DENSITY_KEY, LANG_KEY, LANGUAGES, METRIC_KEY } from "@/shared/config";
import { setLanguage } from "@/shared/i18n";

/** The three strings a browser may already hold, exactly as it holds them. */
const BROWSER_KEYS = {
  language: "harness.lang",
  density: "harness.density",
  metric: "harness.metric",
} as const;

beforeEach(() => {
  window.localStorage.clear();
});

describe("storage keys: the literals a browser already holds", () => {
  it("spells the language key exactly as the legacy page wrote it", () => {
    window.localStorage.setItem(BROWSER_KEYS.language, "ru");
    expect(LANG_KEY).toBe("harness.lang");
    expect(window.localStorage.getItem(LANG_KEY)).toBe("ru");
  });

  it("spells the density key exactly as the legacy page wrote it", () => {
    window.localStorage.setItem(BROWSER_KEYS.density, "full");
    expect(DENSITY_KEY).toBe("harness.density");
    expect(window.localStorage.getItem(DENSITY_KEY)).toBe("full");
  });

  it("spells the metric key exactly as the legacy page wrote it", () => {
    window.localStorage.setItem(BROWSER_KEYS.metric, "day");
    expect(METRIC_KEY).toBe("harness.metric");
    expect(window.localStorage.getItem(METRIC_KEY)).toBe("day");
  });

  it("keeps the three preferences on three distinct keys", () => {
    // One shared string would make a density choice overwrite a language, which
    // is a rename that looks like a refactor and loses data.
    expect([LANG_KEY, DENSITY_KEY, METRIC_KEY]).toEqual([
      BROWSER_KEYS.language,
      BROWSER_KEYS.density,
      BROWSER_KEYS.metric,
    ]);
    expect(new Set([LANG_KEY, DENSITY_KEY, METRIC_KEY]).size).toBe(3);
  });

  it("names the two languages the dictionary is written in, in switcher order", () => {
    expect([...LANGUAGES]).toEqual(["en", "ru"]);
  });
});

describe("storage keys: read and write through the helpers", () => {
  it("reads a language a previous page stored under the same literal", async () => {
    // The cut-over property: what the legacy page wrote is what the client
    // starts in, with no migration step and no second key.
    window.localStorage.setItem(BROWSER_KEYS.language, "ru");
    vi.resetModules();
    const fresh = await import("@/shared/i18n");
    expect(fresh.lang.value).toBe("ru");
  });

  it("writes the chosen language under that literal, not a new one", () => {
    setLanguage("ru");
    expect(window.localStorage.getItem(BROWSER_KEYS.language)).toBe("ru");
    expect(window.localStorage.length).toBe(1);
    expect(Object.keys(window.localStorage)).toEqual([BROWSER_KEYS.language]);
  });

  it("treats a stored value it cannot speak as nothing stored", async () => {
    window.localStorage.setItem(BROWSER_KEYS.language, "de");
    vi.resetModules();
    const fresh = await import("@/shared/i18n");
    expect(fresh.lang.value).toBe("en");
    // The unknown value is left untouched: a client that cannot read it is not
    // a reason to overwrite what another tool may own.
    expect(window.localStorage.getItem(BROWSER_KEYS.language)).toBe("de");
  });
});
