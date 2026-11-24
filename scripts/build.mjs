// Bundles the Vue client under `web/` into `dist/app.js` and records what went
// into it.
//
// `dist/build.json` is the server's only source of truth for "is the bundle
// current": it lists every product of the build (`dist/app.js`, `dist/app.css`,
// `dist/app.js.map`), every module the build pulled in, each with its size and
// mtime, and the values the bundler substituted into the client (`defines`), so
// `serve.py` can compare that against the files on disk without running the
// bundler. The bundler is Vite, called through its JS API rather than its CLI,
// because the manifest has to be written from the same run that produced the
// bundle - a second `vite build` invocation would describe a different graph.
//
// `GRAFANA_BASE` is not a constant of this script: it is read from
// `harness/config.py` through `scripts/grafana-base.mjs` (the same function the
// Vite config calls) and recorded under `defines.__GRAFANA_BASE__`. R11.2 of
// otel-metrics: one spelling of the address, in Python, inlined by the build.
//
// `esbuild` is still in `devDependencies` although nothing here calls it: the
// legacy `src/` tree can be bundled by hand (`npx esbuild`) on the
// `frontend-vue` branch, where this script already builds the new entry. Task
// 23 deletes that tree and the dependency together.
//
// Exit codes are the server's contract as much as the file names are:
//   0  built (and the manifest rewritten)
//   1  the build failed; the previous `build.json` is left byte-identical
//   2  there is nothing to build with - `node_modules` is absent; also when
//      `GRAFANA_BASE` cannot be read from `harness/config.py`, which is a
//      missing setup step (no interpreter, or a broken config), not a bad diff

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

import { GRAFANA_DEFINE, readGrafanaBase } from "./grafana-base.mjs";

const ENTRY = "web/src/app/main.ts";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DIST = path.join(ROOT, "dist");
const MANIFEST = path.join(DIST, "build.json");
const CONFIG = path.join(ROOT, "web", "vite.config.ts");
const WATCH = process.argv.includes("--watch");

function fail(message, code) {
  console.error(message);
  process.exit(code);
}

// Nothing to build with is a setup step, not a broken build: say what to run.
if (!fs.existsSync(path.join(ROOT, "node_modules"))) {
  fail("node_modules is absent: run npm install", 2);
}

// The address the bundle will carry, read before the bundler starts: a config
// that cannot learn it is a setup problem (same class as a missing
// `node_modules`), so it exits 2 and names `harness/config.py`.
let defineValue;
try {
  defineValue = readGrafanaBase(ROOT);
} catch (error) {
  fail((error && error.message) || String(error), 2);
}

const { build, version: viteVersion } = await import("vite");

// The value the manifest records. The *inline* is `web/vite.config.ts`'s
// `define` - one place, so removing it there is a removal; this file reads the
// same answer to record it, and `scripts/grafana-base.mjs` is the one function
// both call.
const defines = { [GRAFANA_DEFINE]: defineValue };

/** A path as the manifest carries it: relative to the repository, POSIX. */
function manifestPath(file) {
  return path.relative(ROOT, file).replace(/\\/g, "/");
}

/** Every chunk and asset of a build, whether Vite returned one output or a list. */
function outputsOf(result) {
  const runs = Array.isArray(result) ? result : [result];
  return runs.flatMap((run) => (run && run.output) || []);
}

/**
 * The modules of one build's graph, as `files[]` rows.
 *
 * `output` is what Vite reports after a run. Three kinds of name must never
 * reach the manifest: `node_modules` (a dependency is not a source the owner
 * edited), `\0`-prefixed virtual modules (Rollup's own ids, not files), and
 * anything carrying a `?query` - the same file under a different query is one
 * file, and its stat is the file's, already listed under its plain path.
 */
function inputFiles(output) {
  const files = [];
  const seen = new Set();
  for (const chunk of output) {
    for (const candidate of [chunk.facadeModuleId, ...(chunk.moduleIds || [])]) {
      if (typeof candidate !== "string") continue;
      if (candidate.startsWith("\0") || candidate.includes("?query")) continue;
      if (!path.isAbsolute(candidate)) continue;
      const rel = manifestPath(candidate);
      if (rel.startsWith("..")) continue;
      if (rel.startsWith("node_modules/") || rel.includes("/node_modules/")) continue;
      if (seen.has(rel)) continue;
      seen.add(rel);
      let stat;
      try {
        stat = fs.statSync(candidate);
      } catch {
        continue; // a virtual id that slipped past the checks is not a file
      }
      files.push({ path: rel, size: stat.size, mtimeMs: stat.mtimeMs });
    }
  }
  files.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  return files;
}

/**
 * The artefacts one build left in `dist/`, as `files[]` rows.
 *
 * The contract names three names in `dist/` (`app.js`, `app.css`,
 * `app.js.map`), and naming them is not the same as emitting them: a stylesheet
 * no module imports is a name with no file behind it. So the outputs Vite
 * reports are turned into rows too, and a product whose file is absent from the
 * manifest - a bundle that simply never carried CSS - fails the build instead of
 * leaving a manifest that describes a bundle the server cannot serve.
 */
function outputFiles(output, dist) {
  const files = [];
  const seen = new Set();
  for (const chunk of output) {
    const name = chunk && chunk.fileName;
    if (typeof name !== "string") continue;
    const absolute = path.join(dist, name);
    if (!path.resolve(absolute).startsWith(dist + path.sep)) continue;
    const rel = manifestPath(absolute);
    if (seen.has(rel)) continue;
    seen.add(rel);
    let stat;
    try {
      stat = fs.statSync(absolute);
    } catch (error) {
      throw new Error(`the build reported ${rel} but it is not on disk: ${error.message}`);
    }
    files.push({ path: rel, size: stat.size, mtimeMs: stat.mtimeMs });
  }
  files.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  return files;
}

/** Inputs and products of one build, deduplicated: each path appears once. */
function manifestFiles(output) {
  const files = [];
  const seen = new Set();
  for (const row of [...outputFiles(output, DIST), ...inputFiles(output)]) {
    if (seen.has(row.path)) continue;
    seen.add(row.path);
    files.push(row);
  }
  files.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  return files;
}

function writeManifest(output, defines) {
  const manifest = {
    builtAt: new Date().toISOString(),
    entry: ENTRY,
    bundler: `vite@${viteVersion}`,
    // The values the bundler substituted into the client, under the identifier
    // each one replaced. It was `defines` under esbuild (otel-metrics task 11)
    // and it keeps the same key and meaning now: `define` is Vite's name for
    // the same mechanism, and a check for "did the base URL reach the bundle"
    // must not have to parse minified source to answer. Today the one entry is
    // `__GRAFANA_BASE__`, read from `harness/config.py` (R11.2).
    defines,
    files: manifestFiles(output),
  };
  const body = JSON.stringify(manifest, null, 2) + "\n";
  // Written whole, after the bundle is on disk: a manifest that describes a
  // bundle the run never finished is exactly the lie `build_status` prevents.
  fs.writeFileSync(MANIFEST, body, "utf8");
  return manifest;
}

fs.mkdirSync(DIST, { recursive: true });

/** One Vite build; returns the output bundle Vite reported. */
function buildOnce() {
  return build({
    configFile: CONFIG,
    // `build()` resolves to one `RollupOutput` for a single-output config.
    write: true,
  });
}

function reportBuilt(manifest) {
  console.log("wrote dist/build.json (%d input(s), built %s)",
              manifest.files.length, manifest.builtAt);
}

if (!WATCH) {
  let output;
  try {
    output = outputsOf(await buildOnce());
  } catch (error) {
    // The previous manifest stays byte-identical: the bundle on disk is still
    // the one it describes, and `build_status` will see the edited source as
    // stale rather than reporting a build that did not happen.
    fail((error && error.message) || String(error), 1);
  }
  reportBuilt(writeManifest(output, defines));
} else {
  // Vite's own watcher decides when a rebuild happens; this file only decides
  // what the manifest says afterwards. `generateBundle` sees each build's
  // output, `buildEnd` says whether that build failed, and `closeBundle` fires
  // in both cases - so a failed rebuild must clear `lastOutput`, or the
  // manifest would be rewritten to describe a bundle that was never produced.
  let lastOutput = null;
  let failed = false;
  const manifestPlugin = {
    name: "harness-build-manifest",
    apply: "build",
    generateBundle(_options, bundle) {
      lastOutput = Object.values(bundle);
    },
    buildStart() {
      // One error must not silence every later rebuild.
      failed = false;
      lastOutput = null;
    },
    buildEnd(error) {
      if (error) {
        failed = true;
        lastOutput = null;
      }
    },
    closeBundle() {
      if (failed || !lastOutput) return;
      reportBuilt(writeManifest(lastOutput, defines));
    },
  };

  const watcher = await build({
    configFile: CONFIG,
    plugins: [manifestPlugin],
    build: { watch: {} },
  });
  watcher.on("event", (event) => {
    if (event.code === "ERROR") {
      // A failed rebuild leaves the previous manifest alone; keep watching.
      console.error((event.error && event.error.message) || String(event.error));
    }
  });
  console.log("watching %s", ENTRY);
}
