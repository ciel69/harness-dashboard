// Bundles the client entry into dist/app.js and records what went into it.
//
// dist/build.json is the server's only source of truth for "is the bundle
// current": it lists every input esbuild pulled in with its size and mtime, so
// serve.py can compare that against the files on disk without running esbuild.

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const ENTRY = "app.js"; // wave 2 flips this to src/main.js

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(ROOT, "dist", "app.js");
const MANIFEST = path.join(ROOT, "dist", "build.json");
const WATCH = process.argv.includes("--watch");

function fail(message, code) {
  console.error(message);
  process.exit(code);
}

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
