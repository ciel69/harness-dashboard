// Vite configuration for the Vue client under `web/`.
//
// The bundle is a **library** build in `iife` form, not a page build: the
// server serves `index.html` itself and the client is one `<script src="/app.js">`,
// so the entry must be self-executing and must not carry module chrome. The
// names are part of the server contract (`harness/app/cli.py` STATIC_FILES and
// `harness/views/status.py` both look for `dist/app.js`), so they are pinned
// here rather than left to Vite's `[name]-[hash]` default.
//
// Aliases are the import surface the rest of the spec (FSD check, pages,
// golden fixtures) is written against, so they are declared once, here, and
// `vitest.config.ts` merges this file to inherit them.
//
// One thing here is not a bundler setting and must not be treated as one:
// `GRAFANA_BASE` (R11.2 of otel-metrics). The address is written once, in
// `harness/config.py`; this config asks Python for it at config time and hands
// it to Vite's `define`, so `src/config.js`'s `typeof __GRAFANA_BASE__` guard
// is substituted with the real URL at bundle time. Moving the build from
// esbuild to Vite dropped that inline once and the client silently lost its
// links - which is why the lookup lives in `scripts/grafana-base.mjs`, shared
// with the manifest writer, and why it throws instead of falling back.

import { fileURLToPath, URL } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

import { GRAFANA_DEFINE, readGrafanaBase } from "../scripts/grafana-base.mjs";

const here = (relative) => fileURLToPath(new URL(relative, import.meta.url));

// Asked once, at config load: a missing answer is a build error naming
// `harness/config.py` and `GRAFANA_BASE`, never a bundle with a made-up address.
// The value is emitted as a JSON string literal, which is what `define` expects
// and what makes a quote or backslash in it harmless.
const grafanaBase = readGrafanaBase(here(".."));

export default defineConfig({
  root: here("."),
  plugins: [vue()],
  define: {
    [GRAFANA_DEFINE]: JSON.stringify(grafanaBase),
    // Vue's ESM-bundler build checks `process.env.NODE_ENV` on nearly every
    // path. A library build does not substitute it - only a page build does -
    // so without this line the shipped `dist/app.js` throws
    // `ReferenceError: process is not defined` on the first frame and the page
    // stays blank. `npm run build` is a production build, and the value is
    // pinned here rather than left to the ambient shell so the bundle says
    // what it is.
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  resolve: {
    alias: {
      "@": here("./src"),
      "@golden": here("../tests/fixtures/golden"),
      "@ops": here("../ops"),
    },
  },
  build: {
    outDir: here("../dist"),
    emptyOutDir: false, // `dist/` also holds build.json, written by scripts/build.mjs
    // `web/public/` holds the three page icons, and they are served from there:
    // the server's static table (`harness/app/cli.py`) names those paths, and
    // that is how they reach a browser. Vite's default `copyPublicDir` would
    // also copy them into `dist/` - a second copy per icon that `build.json`
    // does not list and `build_status` never compares, so it could go stale
    // silently, and the tab would show a mark nothing in the build knows about.
    // One home per icon is the rule; this is where it is enforced.
    copyPublicDir: false,
    sourcemap: true,
    target: "es2020",
    lib: {
      entry: here("./src/app/main.ts"),
      name: "HarnessDashboard",
      formats: ["iife"],
      fileName: () => "app.js",
      // Vite 8 names a library's extracted stylesheet from this option (the
      // installed `vite@8.3.8` `LibraryOptions.cssFileName`), emitted as
      // `app.css` next to `app.js` - the third name in the server contract.
      cssFileName: "app",
    },
  },
});
