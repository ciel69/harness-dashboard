// Owner test for frontend-vue requirement 12.3: every `t('<literal>')` written in
// `web/src` names a key the `en` catalogue has.
//
// The runtime's fallback is the key itself, which is the right behaviour (a hole
// is visible) and also a silent one: nothing throws, nothing logs, and the page
// renders `rule.medianDays` where a sentence belongs until somebody notices. A
// key in source is a fixed string, so the complete check is a scan - no render,
// no fixture, no page needing to exist yet.
//
// The scan lives in `./i18n-keys` so the negatives below judge with exactly the
// code the live assertion uses; a checker that is green on the tree and blind in
// its own tests proves nothing. The negatives are the cases that actually bite:
//
//   - a typo'd key (`rule.medianDay` for `rule.medianDays`) is missing;
//   - a call hidden in a comment is *not* a call - a `// t('todo.key')` left by
//     a developer must not turn the suite red;
//   - `format('x')` / `split('x')` are not `t` calls - the identifier must stand
//     alone;
//   - a dynamic key (`` t(\`rule.${name}\`) ``, `t(key)`) is skipped rather than
//     guessed at: its possible keys live in runtime data and a wrong guess is a
//     false failure that teaches people to ignore the check.
//
// The first live callers arrived with the OTel widgets (task 13); the pages
// add the rest. The machine predates both, which is why the negatives below
// exist: they are what keeps a green run meaning something.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { callSitesIn, isTestFile, missingKeys, scanDirectory } from "./i18n-keys";

/** `web/src`, the tree requirement 12.3 names. */
const WEB_SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "src");

/**
 * The `en` catalogue as the client loads it: the legacy table plus every slice
 * catalogue (`<slice>/i18n/en.json`) - the same set the app's single loader
 * (`app/i18n-register.ts`, task 12) registers, so a key a slice owns is as
 * present as one the legacy dictionary always had. Read from disk, because
 * this check is a scan of source, not a render of pages.
 */
function enCatalogue(): Record<string, string> {
  const merged: Record<string, string> = JSON.parse(
    fs.readFileSync(path.join(WEB_SRC, "shared", "i18n", "legacy.en.json"), "utf8"),
  );
  const walk = (dir: string): void => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === "node_modules" || entry.name === "dist") continue;
      const absolute = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(absolute);
      else if (entry.name === "en.json" && path.basename(path.dirname(absolute)) === "i18n") {
        Object.assign(merged, JSON.parse(fs.readFileSync(absolute, "utf8")));
      }
    }
  };
  walk(WEB_SRC);
  return merged;
}

const EN: Record<string, string> = enCatalogue();

describe("t() keys in web/src", () => {
  it("names a key the en catalogue has", () => {
    // Test files are skipped by default: a test asserting that an unknown key
    // returns itself has to write one, and that is the fallback working, not a
    // missing translation in the app.
    const missing = missingKeys(scanDirectory(WEB_SRC), EN);
    // Print the sites, not just the count: a bare "expected 0 to be 0" byte
    // differ is how a red run costs an hour.
    expect(missing.map((site) => `${site.file}:${site.line} ${site.key}`)).toEqual([]);
  });

  it("reads the real catalogue, so the assertion above is not vacuous", () => {
    // `EN` parsed from disk must actually hold the dictionary; an empty object
    // would make the check pass no matter what the source says.
    expect(Object.keys(EN).length).toBeGreaterThan(500);
    expect(EN["app.title"]).toBeTypeOf("string");
  });

  it("skips test files, and says so", () => {
    // The `t.test.ts` fixtures in `web/src` write unknown keys on purpose; if
    // the scan stopped excluding them the live check would fail on its own
    // owner test - which is what happened the first time this ran.
    const all = scanDirectory(WEB_SRC, { includeTests: true });
    const app = scanDirectory(WEB_SRC);
    expect(all.length).toBeGreaterThan(app.length);
    expect(app.every((site) => !isTestFile(site.file))).toBe(true);
  });
});

describe("the scan itself", () => {
  // These cases build source strings in memory - `t('a.one')` in a JS string is
  // test data, not a call the client makes, and scanning `web/src` would treat
  // it as one (it did: the `t.test.ts` fixtures above were reported as 18
  // unknown keys before these negatives were lifted out). That is also why the
  // live scan below runs over `src/` minus `*.test.ts`.
  it("finds a literal call in each quoting style", () => {
    const sites = callSitesIn(`t('a.one');\nt("a.two", { n: 1 });\nt(\`a.three\`);`);
    expect(sites.map((site) => site.key)).toEqual(["a.one", "a.two", "a.three"]);
    expect(sites.map((site) => site.line)).toEqual([1, 2, 3]);
  });

  it("reports a key the catalogue does not have, with file and line", () => {
    const sites = callSitesIn("const x = 1;\nconst y = t('rule.medianDay');", "pages/rules/Rules.vue");
    expect(missingKeys(sites, EN)).toEqual([{ key: "rule.medianDay", file: "pages/rules/Rules.vue", line: 2 }]);
  });

  it("accepts a key the catalogue does have", () => {
    expect(missingKeys(callSitesIn("t('app.title')"), EN)).toEqual([]);
  });

  it("does not read a call that lives in a comment", () => {
    // The single most common false positive: a commented-out call, or the word
    // `t(` in prose about `t(`.
    const source = "// t('todo.not.a.call')\n/* t('also.not.a.call') */\nconst real = t('app.title');";
    expect(callSitesIn(source).map((site) => site.key)).toEqual(["app.title"]);
  });

  it("is not fooled by another function whose name ends in t", () => {
    // `format(`, `split(`, `print(` and `mount(` all end in `t`; the identifier
    // before the paren must be `t` exactly.
    const source = "format('not.a.key');\nsplit('nope');\nprint('nope');\nchart('nope');";
    expect(callSitesIn(source)).toEqual([]);
  });

  it("skips a key that is a template with an interpolation", () => {
    // No single literal key exists; guessing `rule.` would be a false failure.
    expect(callSitesIn("t(`rule.${name}`); t(key); t(props.label);")).toEqual([]);
  });

  it("finds several calls on one line, each with its own key", () => {
    const sites = callSitesIn("const s = t('a.one') + t('a.two');");
    expect(sites.map((site) => site.key)).toEqual(["a.one", "a.two"]);
  });

  it("does not treat a property called t() on some object as the runtime", () => {
    // `i18n.t('x')` is a method on another object; only a bare `t(` is checked.
    expect(callSitesIn("i18n.t('not.checked'); this.t('also.not');")).toEqual([]);
  });
});
