// The literal-key scan behind `i18n-keys.test.ts` (frontend-vue requirement
// 12.3): every `t('<literal>')` in client source must exist in the `en`
// catalogue.
//
// A `t()` call with a key nobody registered is invisible until a page renders
// it, and then the user sees `rule.medianDays` where a sentence belongs - the
// runtime's fallback is deliberately the key itself (`t` returns it rather than
// an empty node), which makes the defect *readable* but still a defect. Since
// the key is written as a string in source, the cheapest complete check is a
// scan of source, not a render of every page.
//
// What counts as a call, and what does not:
//
//   - `t('a.b')`, `t("a.b", vars)`, `t(\`a.b\`)` - a literal first argument,
//     optionally followed by anything (the second argument is `vars`, not text);
//   - `t(someVariable)`, `t(\`rule.${name}\`)`, `t(key)` - **not** checked here.
//     A computed key is a different problem (the set of possible keys lives in
//     runtime data), and guessing at it would produce false failures. The
//     dynamic call sites are the ones a slice's own tests cover.
//   - a commented-out call is not a call, so comments are stripped first. The
//     scanner is line-oriented around the call itself rather than a tokenizer:
//     it looks for the identifier `t` not preceded by a word character (so
//     `format('x')` is not a `t` call) and a quoted literal immediately after
//     the open paren.

import fs from "node:fs";
import path from "node:path";

/** A call found in source: which key, and where. */
export interface CallSite {
  /** The literal key as written (escapes are left to JSON, not unescaped here). */
  readonly key: string;
  /** Path relative to the scanned directory, POSIX separators. */
  readonly file: string;
  /** 1-based line of the call. */
  readonly line: number;
}

/** Source extensions scanned; `.d.ts` carries no runtime calls worth checking. */
const SOURCE_EXTENSIONS = new Set([".ts", ".vue", ".js", ".mjs"]);

/** Directories that are build output or vendored code, never client source. */
const SKIP = new Set(["node_modules", "dist", ".git"]);

/**
 * Whether a path is a test file. Requirement 12.3 is about what the app asks the
 * catalogue for at runtime, and a test asserting *that an unknown key returns
 * itself* must write an unknown key - so the live scan skips test files and
 * keeps the two from contradicting each other. The scan function takes this as
 * an option rather than baking it in, so the negatives can prove the scanner on
 * in-memory source without a directory rule in the way.
 */
export function isTestFile(file: string): boolean {
  return /\.test\.[cm]?[jt]sx?$/.test(file) || /\.spec\.[cm]?[jt]sx?$/.test(file);
}

/**
 * Blanks comments while keeping every newline, so line numbers stay exact and a
 * word inside a comment (`t('never.checked')` in prose) is not a call.
 *
 * String literals are tracked so `"//"` in a value is not read as a comment -
 * the same small scanner `scripts/check-fsd.mjs` uses, and for the same reason.
 */
export function stripComments(source: string): string {
  let out = "";
  let index = 0;
  let quote: string | null = null;
  while (index < source.length) {
    const char = source[index];
    const next = source[index + 1];
    if (quote !== null) {
      out += char;
      if (char === "\\") {
        out += next ?? "";
        index += 2;
        continue;
      }
      if (char === quote) quote = null;
      index += 1;
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      quote = char;
      out += char;
      index += 1;
      continue;
    }
    if (char === "/" && next === "/") {
      while (index < source.length && source[index] !== "\n") {
        out += " ";
        index += 1;
      }
      continue;
    }
    if (char === "/" && next === "*") {
      out += "  ";
      index += 2;
      while (index < source.length && !(source[index] === "*" && source[index + 1] === "/")) {
        out += source[index] === "\n" ? "\n" : " ";
        index += 1;
      }
      if (index < source.length) {
        out += "  ";
        index += 2;
      }
      continue;
    }
    out += char;
    index += 1;
  }
  return out;
}

/**
 * `t` as a whole identifier, immediately followed by `(` and a string literal.
 *
 * The lookbehind rejects `format(`, `split(`, `mont(` - anything where `t` is
 * the tail of another name. The literal may be single-, double- or
 * backtick-quoted, and may hold anything but its own quote: a key is a dotted
 * identifier (`rule.medianDays`), never text with a quote in it.
 *
 * `$` in the backtick branch keeps a template with an interpolation
 * (`` t(`rule.${name}`) ``) from matching at all: it has no single literal key,
 * and a half-parsed one (`rule.`) would be a false failure.
 */
const CALL = /(?<![\w$.])t\s*\(\s*(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\\n$]|\\.)*)`)/g;

/** Every literal `t(...)` call in one comment-stripped source text. */
export function callSitesIn(source: string, file = "<inline>"): CallSite[] {
  const stripped = stripComments(source);
  const sites: CallSite[] = [];
  CALL.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = CALL.exec(stripped)) !== null) {
    const key = match[1] ?? match[2] ?? match[3];
    sites.push({ key, file, line: stripped.slice(0, match.index).split("\n").length });
  }
  return sites;
}

/** Every source file under `dir`, as absolute paths. */
function listSources(dir: string, includeTests: boolean): string[] {
  const found: string[] = [];
  const walk = (current: string): void => {
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      if (SKIP.has(entry.name)) continue;
      const absolute = path.join(current, entry.name);
      if (entry.isDirectory()) walk(absolute);
      else if (SOURCE_EXTENSIONS.has(path.extname(entry.name)) && (includeTests || !isTestFile(entry.name))) {
        found.push(absolute);
      }
    }
  };
  walk(dir);
  return found.sort();
}

/**
 * Every literal `t(...)` call under `dir`, with paths relative to it.
 *
 * `includeTests` defaults to `false`: the live check asks what the *app* lands
 * in its catalogue, and a test that deliberately writes `t('no.such.key')` is
 * exercising the fallback, not shipping a missing translation. Pass `true` to
 * scan a tree as plain text, which is what the fixtures check needs.
 */
export function scanDirectory(dir: string, options: { includeTests?: boolean } = {}): CallSite[] {
  const sites: CallSite[] = [];
  for (const absolute of listSources(dir, options.includeTests ?? false)) {
    const relative = path.relative(dir, absolute).split(path.sep).join("/");
    sites.push(...callSitesIn(fs.readFileSync(absolute, "utf8"), relative));
  }
  return sites;
}

/** The calls whose key the catalogue does not have, sorted for a stable report. */
export function missingKeys(sites: readonly CallSite[], catalogue: Record<string, string>): CallSite[] {
  return sites
    .filter((site) => catalogue[site.key] === undefined)
    .sort((left, right) =>
      left.key === right.key ? left.file.localeCompare(right.file) : left.key.localeCompare(right.key),
    );
}
