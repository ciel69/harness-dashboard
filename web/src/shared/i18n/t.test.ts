// Owner test for `shared/i18n`: the runtime and the language preference.
//
// Two behaviours live here, both from frontend-vue requirement 12:
//
//   1. **`t(key, vars)` is the legacy `t`, sentence for sentence.** The old page
//      ships from this same dictionary, so the acceptance is parity, not
//      elegance: one substitution pass, an unknown placeholder kept literal, an
//      unknown key returned as itself. The edge cases below were read off the
//      legacy function (`src/i18n.js`) before they were written as expectations,
//      including the surprising ones - `{{x}}` collapses to `{v}` because the
//      regex matches the inner pair first, and a value containing braces is
//      never re-expanded.
//   2. **The language is reactive and persisted under the legacy key.** A user
//      who picked `ru` on the old page must still get `ru` after the rebuild, so
//      the test seeds storage with the legacy key and reads it back through the
//      new module; nothing here writes a second key.
//
// Every test starts from a clean registry and a clean `localStorage`
// (`load`), because `lang` and the catalogues are module-level state and a
// leaked `ru` from one test would silently change the next one's expectations.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LANG_KEY } from "@/shared/config";

// The runtime is re-imported per test through `resetI18n`: `lang` is read from
// storage at module load, so a fresh module is the only honest way to test what
// a *page load* does with an existing preference.
type I18n = typeof import("@/shared/i18n");

const EN: Record<string, string> = {
  "a.title": "Harness dashboard",
  "a.sources": "{ledger} rows and {rules} rules",
  "a.only": "only in en",
  "a.open": "{name} and {other}",
  "a.plain": "no placeholders here",
  "a.braces": "{{x}}",
  "a.key": "key",
};

const RU: Record<string, string> = {
  "a.title": "Дашборд харнесса",
  "a.sources": "{ledger} строк и {rules} правил",
  "a.only": "только в ru",
  "a.open": "{name} и {other}",
  "a.plain": "здесь нет подстановок",
  "a.braces": "{{x}}",
  "a.key": "ключ",
};

/** A fresh module with `EN`/`RU` registered and the language set as asked. */
async function load(language: "en" | "ru" = "en"): Promise<I18n> {
  vi.resetModules();
  const module = await import("@/shared/i18n");
  module.registerMessages("en", EN);
  module.registerMessages("ru", RU);
  module.setLanguage(language);
  return module;}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  window.localStorage.clear();
  vi.unstubAllGlobals();
});

describe("t(): substitution", () => {
  it("fills every known placeholder from vars", async () => {
    const { t } = await load();
    expect(t("a.sources", { ledger: 41, rules: 7 })).toBe("41 rows and 7 rules");
  });

  it("returns the sentence unchanged when no vars are passed", async () => {
    const { t } = await load();
    expect(t("a.open")).toBe("{name} and {other}");
  });

  it("leaves a placeholder without a variable literal, never empty", async () => {
    const { t } = await load();
    // The spec's own negative: `{y}` stays visible rather than becoming "".
    expect(t("a.open", { name: "x" })).toBe("x and {other}");
  });

  it("substitutes in a single pass: a value containing braces is not re-expanded", async () => {
    const { t } = await load();
    expect(t("a.open", { name: "{other}", other: "O" })).toBe("{other} and O");
  });

  it("renders falsy values instead of treating them as missing", async () => {
    const { t } = await load();
    // `0` and `''` are values a caller passed on purpose; only `undefined` is
    // "no variable", which is the legacy distinction.
    expect(t("a.open", { name: 0, other: "" })).toBe("0 and ");
  });

  it("treats an explicitly undefined variable as missing", async () => {
    const { t } = await load();
    expect(t("a.open", { name: undefined, other: "O" })).toBe("{name} and O");
  });

  it("matches placeholders the way the legacy regex does, including nested braces", async () => {
    const { t } = await load();
    // Legacy parity, verified against `src/i18n.js` before this was written:
    // the regex finds the inner `{x}` first, so `{{x}}` becomes `{v}`.
    expect(t("a.braces", { x: "v" })).toBe("{v}");
  });

  it("does not touch a sentence with no placeholders", async () => {
    const { t } = await load();
    expect(t("a.plain", { irrelevant: 1 })).toBe("no placeholders here");
  });
});

describe("t(): fallbacks", () => {
  it("returns the key itself when no catalogue has it", async () => {
    const { t } = await load();
    // The spec's own negative: an unknown key is its own id, so a missing
    // translation is visible in the UI instead of rendering as an empty node.
    expect(t("нет.такого")).toBe("нет.такого");
    expect(t("no.such.key")).toBe("no.such.key");
  });

  it("falls back to en when the current language lacks the key", async () => {
    const { t } = await load("ru");
    // `a.enOnly` exists only in `en`, and nothing registers it in `ru`: the
    // lookup must reach across rather than return the key.
    const { registerMessages } = await import("@/shared/i18n");
    registerMessages("en", { "a.enOnly": "english only" });
    expect(t("a.enOnly")).toBe("english only");
  });

  it("prefers the current language over en", async () => {
    const { t } = await load("ru");
    expect(t("a.title")).toBe("Дашборд харнесса");
  });

  it("substitutes inside a sentence that came from the en fallback", async () => {
    const { t, registerMessages } = await load("ru");
    registerMessages("en", { "a.fallbackOpen": "{n} in en" });
    expect(t("a.fallbackOpen", { n: 3 })).toBe("3 in en");
  });

  it("exposes the raw sentence through message(), with the same fallbacks", async () => {
    const { message } = await load("ru");
    expect(message("a.open")).toBe("{name} и {other}");
    expect(message("never.registered")).toBeUndefined();
  });
});

describe("the catalogue registry", () => {
  it("lets a later registration override one key and keep the rest", async () => {
    const { t, registerMessages } = await load();
    registerMessages("en", { "a.plain": "refined" });
    expect(t("a.plain")).toBe("refined");
    expect(t("a.title")).toBe("Harness dashboard");
  });

  it("keeps the two languages independent", async () => {
    const { t, registerMessages } = await load("en");
    registerMessages("ru", { "a.title": "Свой заголовок" });
    expect(t("a.title")).toBe("Harness dashboard");
  });
});

describe("the language preference", () => {
  it("starts from the legacy localStorage key", async () => {
    window.localStorage.setItem(LANG_KEY, "ru");
    // No `setLanguage` here: this is what a page load sees, nothing more.
    vi.resetModules();
    const { lang, t, registerMessages } = await import("@/shared/i18n");
    expect(lang.value).toBe("ru");
    registerMessages("ru", RU);
    expect(t("a.title")).toBe("Дашборд харнесса");
  });

  it("persists a switch under the same key, not a new one", async () => {
    const { setLanguage, lang } = await load("en");
    setLanguage("ru");
    expect(lang.value).toBe("ru");
    expect(window.localStorage.getItem(LANG_KEY)).toBe("ru");
    // No second spelling: a rebuild must not strand the legacy page's key.
    expect(window.localStorage.getItem(LANG_KEY)).toBe("ru");
    expect(Object.keys(window.localStorage)).toEqual([LANG_KEY]);
  });

  it("re-runs a computed when the language changes", async () => {
    const { computed } = await import("vue");
    const { t, setLanguage } = await load("en");
    const title = computed(() => t("a.title"));
    expect(title.value).toBe("Harness dashboard");
    setLanguage("ru");
    expect(title.value).toBe("Дашборд харнесса");
  });

  it("falls back to the default language for a stored value it cannot speak", async () => {
    window.localStorage.setItem(LANG_KEY, "de");
    vi.resetModules();
    const { lang } = await import("@/shared/i18n");
    expect(lang.value).toBe("en");
  });

  it("picks ru for a ru browser when nothing is stored", async () => {
    vi.stubGlobal("navigator", { language: "ru-RU" });
    vi.resetModules();
    const { lang } = await import("@/shared/i18n");
    expect(lang.value).toBe("ru");
  });

  it("survives a storage that throws (private mode, no localStorage)", async () => {
    const getItem = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    vi.resetModules();
    const module = await import("@/shared/i18n");
    expect(module.lang.value).toBe("en");
    expect(() => module.setLanguage("ru")).not.toThrow();
    expect(module.lang.value).toBe("ru");
    getItem.mockRestore();
    setItem.mockRestore();
  });

  it("mirrors the choice onto <html lang> for a screen reader", async () => {
    const { setLanguage } = await load("en");
    setLanguage("ru");
    expect(document.documentElement.lang).toBe("ru");
  });
});
