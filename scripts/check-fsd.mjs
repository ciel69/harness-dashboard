// Feature-Sliced Design boundary check for `web/src/`.
//
// The spec (frontend-vue, Requirement 2) puts the rule on disk and now needs a
// machine to enforce it: a layer may depend only on layers below it, a slice
// exposes only its `index.ts`, and two packages have exactly one legal home
// (`echarts` in `shared/ui/chart/`, network calls in `shared/api/`). Without a
// checker the architecture drifts by one convenient import per task until the
// layers mean nothing; the tests in `web/tests/check-fsd.test.ts` are the proof
// that this script can fail, each fixture a different way of breaking it.
//
// The check is source-level on purpose. Resolving a specifier to a layer is
// path arithmetic (`@/` is `web/src/`, a relative path is joined onto the
// file's directory), never module resolution: the tree being checked may be a
// fixture with no `node_modules` and no vite alias, and a checker that needs a
// bundler to answer "which layer is this" is worthless in a fixture test.
//
// Output is one line per finding, `<file>:<line> <rule>`, where `<file>` is
// relative to the processed root with POSIX separators, `<line>` is 1-based and
// points at the import/usage, and `<rule>` is a stable id the test asserts on
// (`ROOT-ENTRY`, `LAYER-UP`, `CROSS-SLICE`, `DEEP-IMPORT`, `ECHARTS-HOME`,
// `FETCH-HOME`, `NO-DOM-SVG`). A pass prints nothing.
//
// Exit codes are part of the contract (R2.6):
//   0  clean
//   1  at least one violation
//   2  bad arguments, or the root directory does not exist

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

// Layer order, lowest first. A file in `LAYERS[i]` may import `LAYERS[j]` only
// when `j <= i`; importing a higher index is the "up" violation.
const LAYERS = ["shared", "entities", "features", "widgets", "pages", "app"];

// `app` and `shared` have segments, not slices - the cross-slice rule (R2.3)
// applies only to these four.
const SLICED_LAYERS = new Set(["entities", "features", "widgets", "pages"]);

// The only names allowed at the root of the tree besides the layer dirs (R2.1).
const ROOT_FILES = new Set(["vite-env.d.ts"]);

// Every extension the tree may hold; only the last three are parsed for
// imports and usages. `.d.ts` files carry no runtime imports worth policing.
const PARSE_EXTENSIONS = new Set([".ts", ".tsx", ".js", ".mjs", ".jsx", ".vue"]);
const SKIP_DIRECTORIES = new Set(["node_modules", "dist", ".git"]);

// A namespace of one package stays in one directory: `echarts` and any deep
// `echarts/*` resolve to the same home (R2.5).
const ECHARTS_PREFIX = "echarts";
const ECHARTS_HOME = "shared/ui/chart";
const FETCH_HOME = "shared/api";

// Hand-written SVG and DOM string assembly are what ECharts replaced (R2.7):
// their presence anywhere is a violation regardless of layer.
const FORBIDDEN_SOURCE = [
  { pattern: "createElementNS", label: "NO-DOM-SVG" },
  { pattern: "svgEl", label: "NO-DOM-SVG" },
  { pattern: "document.write", label: "NO-DOM-SVG" },
];

/**
 * Parses argv. Returns `{ root }` or throws an object with `code: 2`'s
 * message, so `main` can exit without a half-parsed root.
 *
 * @param {string[]} argv
 * @returns {{ root: string }}
 */
function parseArgs(argv) {
  let root = null;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--root") {
      const value = argv[i + 1];
      if (value === undefined || value.startsWith("--")) {
        throw new Error("--root requires a directory");
      }
      root = value;
      i += 1;
    } else if (arg.startsWith("--root=")) {
      root = arg.slice("--root=".length);
      if (root === "") {
        throw new Error("--root requires a directory");
      }
    } else {
      throw new Error(`unknown argument: ${arg}`);
    }
  }
  return { root: root === null ? path.join(ROOT, "web", "src") : path.resolve(root) };
}

/**
 * Recursively lists files under `dir`, skipping build output and vendored code.
 *
 * @param {string} dir
 * @returns {string[]} absolute paths
 */
function listFiles(dir) {
  /** @type {string[]} */
  const out = [];
  /** @type {fs.Dirent[]} */
  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const entry of entries) {
    const absolute = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (SKIP_DIRECTORIES.has(entry.name)) continue;
      out.push(...listFiles(absolute));
    } else if (entry.isFile()) {
      out.push(absolute);
    }
  }
  return out;
}

/**
 * Turns an absolute path into the tree-relative POSIX path used in findings and
 * layer arithmetic, e.g. `entities/otel/model/queries.ts`.
 *
 * @param {string} root
 * @param {string} absolute
 * @returns {string}
 */
function toTreePath(root, absolute) {
  return path.relative(root, absolute).split(path.sep).join("/");
}

/**
 * Splits a tree path into layer and the rest, or `null` when it is not in a
 * known layer (the root-entry rule reports those separately).
 *
 * @param {string} treePath
 * @returns {{ layer: string, rest: string[] } | null}
 */
function parseLayer(treePath) {
  const parts = treePath.split("/");
  const layer = parts[0];
  if (!LAYERS.includes(layer)) return null;
  return { layer, rest: parts.slice(1) };
}

/**
 * Applies the cross-slice and deep-path rules (R2.3, R2.4) to an import of
 * `targetTreePath` from `fromTreePath`. Returns a rule id or `null`.
 *
 * Both files are assumed to be inside layers; the caller only asks for layer
 * rules once it has resolved the target to a layer.
 *
 * @param {string} fromTreePath
 * @param {string} targetTreePath
 * @returns {string | null}
 */
function sliceRule(fromTreePath, targetTreePath) {
  const from = parseLayer(fromTreePath);
  const target = parseLayer(targetTreePath);
  if (target === null) return null;

  // Cross-slice: two different slices of the same layer (R2.3). `app` and
  // `shared` are exempt because they have no slices.
  if (SLICED_LAYERS.has(from.layer) && from.layer === target.layer) {
    const fromSlice = from.rest[0];
    const targetSlice = target.rest[0];
    if (fromSlice !== undefined && targetSlice !== undefined && fromSlice !== targetSlice) {
      return "CROSS-SLICE";
    }
  }

  // Deep path: outside its own slice, only the slice's public entry may be
  // reached. `shared` reaches a segment's `index.ts`; a sliced layer reaches
  // `<slice>` or `<slice>/index.ts` (R2.4).
  const sameSlice =
    SLICED_LAYERS.has(from.layer) && from.layer === target.layer && from.rest[0] === target.rest[0];
  if (sameSlice) return null;

  if (target.layer === "app") {
    // `app` is one layer with no slices. Its own files (`main.ts`, `router.ts`)
    // are imported within `app` freely, and nothing below `app` may reach into
    // it (that is LAYER-UP, already reported). No deep-path rule applies here.
    return null;
  }

  if (target.layer === "shared") {
    // A shared module's public API is some `…/index.ts` under `shared`; that is
    // the only file another layer may reach. `shared/ui/chart` resolves to its
    // `index.ts` and is legal; `shared/ui/chart/echarts-setup.ts` is deep.
    //
    // Inside one segment, though, its parts import each other directly: that is
    // what a segment is, and the alternative (everything through its own
    // `index.ts`) would be a cycle. The design's single road to ECharts is
    // exactly this shape - `BaseChart.vue` imports `./echarts-setup`, and the
    // segment's `index.ts` re-exports both.
    const insideSegment = from.layer === "shared" && from.rest[0] === target.rest[0];
    if (insideSegment) return null;
    const isEntry = target.rest.length > 0 && target.rest[target.rest.length - 1] === "index.ts";
    return isEntry ? null : "DEEP-IMPORT";
  }

  // Sliced layers: outside one's own slice only `<layer>/<slice>/index.ts` (the
  // public API) may be reached. An unresolved directory target has no `/index.ts`
  // suffix, so it is treated as a deep path.
  if (target.rest.length < 2) return "DEEP-IMPORT"; // must name a slice and a file
  const isEntry = target.rest[target.rest.length - 1] === "index.ts";
  return isEntry ? null : "DEEP-IMPORT";
}

/**
 * Resolves an import specifier to a tree-relative path, or `null` when it
 * points outside the tree (a package, or a relative hop that escapes `root`).
 *
 * `@/x` is `web/src/x`, the alias the whole spec is written against. A relative
 * specifier is joined onto the importing file's directory. Directory imports
 * stay directory-shaped, which is what R2.4 wants: `entities/otel` (no trailing
 * `index.ts`) is the public API spelling, `entities/otel/model/x` is a deep path.
 *
 * @param {string} fromTreePath
 * @param {string} specifier
 * @returns {string | null}
 */
function resolveSpecifier(rootPath, fromTreePath, specifier) {
  let treeTarget;
  if (specifier.startsWith("@/")) {
    treeTarget = specifier.slice(2);
  } else if (specifier.startsWith("./") || specifier.startsWith("../")) {
    const baseDir = path.posix.dirname(fromTreePath);
    treeTarget = path.posix.normalize(path.posix.join(baseDir, specifier));
  } else {
    // Bare specifier: a package. `echarts` is handled by the placement rule in
    // `checkFile`; everything else is not a layer path.
    return null;
  }

  if (treeTarget === ".." || treeTarget.startsWith("../")) return null;
  treeTarget = treeTarget.replace(/\/+$/, "");
  if (treeTarget.length === 0) return null;

  // Expand a directory import to the file it means, so `shared/ui/chart` and
  // `shared/ui/chart/index.ts` are one target. The filesystem is consulted
  // because "is this a directory or a file" is not visible in the specifier;
  // an unresolved target stays as written and is judged as a deep path.
  const has = (rel) => fs.existsSync(path.join(rootPath, rel));
  if (!/\.(ts|tsx|js|mjs|jsx|vue)$/.test(treeTarget)) {
    for (const candidate of [`${treeTarget}/index.ts`, `${treeTarget}.ts`, `${treeTarget}.vue`, `${treeTarget}.js`, `${treeTarget}/index.js`]) {
      if (has(candidate)) return candidate;
    }
  }
  return treeTarget;
}

/**
 * Returns true when `treePath` lies inside `dir` (or at it), both POSIX
 * relative paths.
 *
 * @param {string} treePath
 * @param {string} dir
 * @returns {boolean}
 */
function isInside(treePath, dir) {
  return treePath === dir || treePath.startsWith(`${dir}/`);
}

const IMPORT_FROM = /\bfrom\s+["']([^"']+)["']/g;
const SIDE_EFFECT_IMPORT = /^\s*import\s+["']([^"']+)["']/;
const DYNAMIC_IMPORT = /\bimport\s*\(\s*["']([^"']+)["']\s*\)/g;
const EXPORT_FROM = /\bexport\s+(?:[^;"']*?\bfrom\s+)?["']([^"']+)["']/g;

/**
 * Blanks out comments while preserving every line break, so a word in a comment
 * (`fetch(`, `echarts`, `import x from "y"`) is never mistaken for code. Line
 * numbers stay valid because only the characters of the comment are replaced
 * with spaces and newlines are kept.
 *
 * Handles `//` line comments and `/* *\/` block comments. String literals are
 * scanned alongside so that `"//"` inside a value is not treated as a comment;
 * the scanner is deliberately small - a template literal's `${}` is not
 * re-entered, which is fine because this check only needs the *statement*
 * skeleton, not an exact parse.
 *
 * @param {string} source
 * @returns {string}
 */
function stripComments(source) {
  let out = "";
  let i = 0;
  let quote = null; // one of `'`, `"`, "`" when inside a string
  while (i < source.length) {
    const ch = source[i];
    const next = source[i + 1];
    if (quote !== null) {
      out += ch;
      if (ch === "\\") {
        out += next ?? "";
        i += 2;
        continue;
      }
      if (ch === quote) quote = null;
      i += 1;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      quote = ch;
      out += ch;
      i += 1;
      continue;
    }
    if (ch === "/" && next === "/") {
      while (i < source.length && source[i] !== "\n") {
        out += " ";
        i += 1;
      }
      continue;
    }
    if (ch === "/" && next === "*") {
      out += "  ";
      i += 2;
      while (i < source.length && !(source[i] === "*" && source[i + 1] === "/")) {
        out += source[i] === "\n" ? "\n" : " ";
        i += 1;
      }
      if (i < source.length) {
        out += "  ";
        i += 2;
      }
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

/**
 * Extracts every module specifier a source file pulls in: `import … from`,
 * `import "…"`, `export … from` and `import("…")`.
 *
 * `import.meta.glob("…")` is not a module import - its argument is a glob
 * pattern, and the spec allows it explicitly (the router and the i18n registry
 * collect page and catalogue modules with it). It is skipped by name so its
 * pattern is never mistaken for a specifier.
 *
 * @param {string} source
 * @returns {Array<{ specifier: string, line: number }>}
 */
function extractImports(source) {
  /** @type {Array<{ specifier: string, line: number }>} */
  const found = [];

  /**
   * @param {string} specifier
   * @param {number} offset absolute character index into `source`
   */
  const push = (specifier, offset) => {
    const line = source.slice(0, offset).split("\n").length;
    found.push({ specifier, line });
  };

  /** @param {RegExp} regex */
  const scan = (regex) => {
    regex.lastIndex = 0;
    let match;
    while ((match = regex.exec(source)) !== null) {
      // `import.meta.glob("…")` shares the `import(` prefix with a dynamic
      // import; the property access before the paren is what tells them apart.
      const before = source.slice(Math.max(0, match.index - 5), match.index);
      if (before.endsWith(".meta")) continue;
      push(match[1], match.index);
    }
  };

  // Side-effect imports are line-anchored: `import "./x"` at the start of a
  // statement, not the middle of a line.
  for (const match of source.matchAll(new RegExp(SIDE_EFFECT_IMPORT.source, "g"))) {
    push(match[1], match.index ?? 0);
  }
  scan(IMPORT_FROM);
  scan(DYNAMIC_IMPORT);
  scan(EXPORT_FROM);

  // Same specifier can be found by more than one pattern (a bare `import "x"`
  // also matches nothing else, but `from` plus `export from` share text). Dedupe
  // by specifier+line so one statement is one finding at most.
  const seen = new Set();
  return found.filter((item) => {
    const key = `${item.line}:${item.specifier}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * Checks one parsed file and returns its findings.
 *
 * @param {string} rootPath
 * @param {string} absolute
 * @returns {string[]} formatted findings
 */
function checkFile(rootPath, absolute) {
  const treePath = toTreePath(rootPath, absolute);
  const raw = fs.readFileSync(absolute, "utf8");
  // Comments are prose, not code: a word like `fetch(` explained in a comment
  // must not be read as a call. Scan the comment-stripped view everywhere.
  const source = stripComments(raw);
  /** @type {string[]} */
  const findings = [];

  /** @param {number} line @param {string} rule */
  const report = (line, rule) => findings.push(`${treePath}:${line} ${rule}`);

  const fromLayer = parseLayer(treePath);

  // Root entry rule (R2.1): at the top of the tree only the six layer
  // directories and `vite-env.d.ts`. A file that is neither is reported on its
  // first line - it is a wrong placement, not a wrong import.
  if (fromLayer === null) {
    const first = treePath.split("/")[0];
    if (!ROOT_FILES.has(treePath) && !LAYERS.includes(first)) {
      report(1, "ROOT-ENTRY");
      return findings;
    }
    // A file directly under a layer with no further path (e.g. a stray
    // `shared.ts` at the root that is not a layer) is caught above; a file in a
    // known layer with no slice or segment (`shared/index.ts`) is fine.
  }

  // Import rules need the importer to be inside a layer.
  if (fromLayer !== null) {
    for (const { specifier, line } of extractImports(source)) {
      // `echarts` placement (R2.5) is about the specifier itself, before any
      // resolution: a package specifier is never a layer path.
      if (specifier === ECHARTS_PREFIX || specifier.startsWith(`${ECHARTS_PREFIX}/`)) {
        if (!isInside(treePath, ECHARTS_HOME)) report(line, "ECHARTS-HOME");
        continue;
      }

      const target = resolveSpecifier(rootPath, treePath, specifier);
      if (target === null) continue;

      const targetLayer = parseLayer(target);
      if (targetLayer === null) continue; // outside the layer tree

      // Layer order (R2.2): the target's layer may not be above the importer's.
      const fromIndex = LAYERS.indexOf(fromLayer.layer);
      const targetIndex = LAYERS.indexOf(targetLayer.layer);
      if (targetIndex > fromIndex) report(line, "LAYER-UP");

      const rule = sliceRule(treePath, target);
      if (rule !== null) report(line, rule);
    }
  }

  // Forbidden source substrings (R2.7). Source-level, not import-level: the ban
  // is on hand-written SVG and DOM string assembly wherever it appears, so it
  // bypasses the import rules entirely.
  const fileLines = source.split(/\r?\n/);
  for (let i = 0; i < fileLines.length; i += 1) {
    for (const { pattern, label } of FORBIDDEN_SOURCE) {
      if (fileLines[i].includes(pattern)) report(i + 1, label);
    }
  }

  // Network home (R2.5): `fetch(` and `new EventSource(` only in `shared/api/`.
  // This is usage, not import - the ban is on where a request may originate.
  if (!isInside(treePath, FETCH_HOME)) {
    for (let i = 0; i < fileLines.length; i += 1) {
      if (/\bfetch\s*\(/.test(fileLines[i]) || /\bnew\s+EventSource\s*\(/.test(fileLines[i])) {
        report(i + 1, "FETCH-HOME");
      }
    }
  }

  return findings;
}

function main() {
  let args;
  try {
    args = parseArgs(process.argv.slice(2));
  } catch (error) {
    process.stderr.write(`check-fsd: ${error.message}\n`);
    process.exit(2);
  }

  if (!fs.existsSync(args.root) || !fs.statSync(args.root).isDirectory()) {
    process.stderr.write(`check-fsd: no such directory: ${args.root}\n`);
    process.exit(2);
  }

  const files = listFiles(args.root);
  /** @type {string[]} */
  const findings = [];
  for (const absolute of files) {
    if (!PARSE_EXTENSIONS.has(path.extname(absolute))) continue;
    findings.push(...checkFile(args.root, absolute));
  }

  if (findings.length === 0) {
    process.exit(0);
  }
  // Sort for deterministic output: the test compares exact lines.
  findings.sort();
  process.stdout.write(`${findings.join("\n")}\n`);
  process.exit(1);
}

main();
