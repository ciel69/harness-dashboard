// Bundles the client entry into dist/app.js and records what went into it.
//
// dist/build.json is the server's only source of truth for "is the bundle
// current": it lists every input esbuild pulled in with its size and mtime, so
// serve.py can compare that against the files on disk without running esbuild.

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const ENTRY = "src/main.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(ROOT, "dist", "app.js");
const MANIFEST = path.join(ROOT, "dist", "build.json");
const WATCH = process.argv.includes("--watch");

// `GRAFANA_BASE` is declared once, in `harness/config.py`, and inlined here.
// The page is static, so a Python constant cannot reach it at runtime - the
// build is the only place the two can meet. Reading the assignment out of the
// source (rather than importing Python) keeps the build free of a Python
// process and its environment: the value that ships is the value in the file.
const CONFIG_PY = path.join(ROOT, "harness", "config.py");
const GRAFANA_DEFINE = "__GRAFANA_BASE__";

function readGrafanaBase() {
  let source;
  try {
    source = fs.readFileSync(CONFIG_PY, "utf8");
  } catch (error) {
    fail(`cannot read ${path.relative(ROOT, CONFIG_PY)}: ${error.message}`, 1);
  }
  // The assignment line only: `GRAFANA_BASE = os.environ.get("GRAFANA_BASE", "<default>")`
  // or a plain `GRAFANA_BASE = "<value>"`. The default branch is what ships.
  const assignment = source.match(/^GRAFANA_BASE\s*=\s*(.+)$/m);
  if (!assignment) {
    fail(`harness/config.py has no GRAFANA_BASE assignment at the start of a line`, 1);
  }
  const value = assignment[1].match(/["']([^"']+)["']\s*\)?\s*$/);
  if (!value) {
    fail(`harness/config.py: cannot read a string out of GRAFANA_BASE = ${assignment[1]}`, 1);
  }
  return value[1];
}

function fail(message, code) {
  console.error(message);
  process.exit(code);
}

const GRAFANA_BASE = readGrafanaBase();

let esbuild;
try {
  esbuild = await import("esbuild");
} catch {
  fail("esbuild is not installed: run npm install", 2);
}

const packageJson = JSON.parse(fs.readFileSync(path.join(ROOT, "package.json"), "utf8"));
const esbuildVersion = (esbuild.version
  || (packageJson.devDependencies && packageJson.devDependencies.esbuild)
  || "").replace(/^[^0-9]*/, "");

function inputFiles(metafile) {
  const files = [];
  for (const input of Object.keys((metafile && metafile.inputs) || {})) {
    const rel = input.replace(/\\/g, "/");
    if (rel.startsWith("node_modules/")) continue;
    let stat;
    try {
      stat = fs.statSync(path.join(ROOT, rel));
    } catch {
      continue;
    }
    files.push({ path: rel, size: stat.size, mtimeMs: stat.mtimeMs });
  }
  return files;
}

function writeManifest(metafile) {
  const manifest = {
    builtAt: new Date().toISOString(),
    entry: ENTRY,
    esbuild: esbuildVersion,
    // What the build inlined, so the check that the Python constant and the
    // bundle agree does not have to guess at minified source.
    defines: { [GRAFANA_DEFINE]: GRAFANA_BASE },
    files: inputFiles(metafile),
  };
  fs.writeFileSync(MANIFEST, JSON.stringify(manifest, null, 2) + "\n", "utf8");
  return manifest;
}

fs.mkdirSync(path.dirname(OUT), { recursive: true });

const options = {
  entryPoints: [ENTRY],
  bundle: true,
  format: "iife",
  target: "es2020",
  outfile: "dist/app.js",
  sourcemap: true,
  metafile: true,
  logLevel: "info",
  absWorkingDir: ROOT,
  // The client reads `GRAFANA_BASE` from here; the literal is built from the
  // Python source, so no `src/` file carries a copy of the address.
  define: { [GRAFANA_DEFINE]: JSON.stringify(GRAFANA_BASE) },
};

if (!WATCH) {
  let result;
  try {
    result = await esbuild.build(options);
  } catch (error) {
    // The old build.json stays as it is: the bundle on disk is still the one
    // the manifest describes, so the server reports the stale source instead.
    fail(error.message || String(error), 1);
  }
  const manifest = writeManifest(result.metafile);
  console.log("wrote %s (%d input(s), built %s)",
              path.relative(ROOT, MANIFEST).replace(/\\/g, "/"),
              manifest.files.length, manifest.builtAt);
} else {
  const context = await esbuild.context({
    ...options,
    plugins: [{
      name: "build-manifest",
      setup(build) {
        build.onEnd((result) => {
          if (result.errors && result.errors.length) return;
          try {
            const manifest = writeManifest(result.metafile);
            console.log("wrote dist/build.json (%d input(s), built %s)",
                        manifest.files.length, manifest.builtAt);
          } catch (error) {
            console.error(error.message || String(error));
          }
        });
      },
    }],
  });
  await context.watch();
  console.log("watching %s", ENTRY);
}
