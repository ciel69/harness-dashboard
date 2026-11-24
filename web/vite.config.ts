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

import { fileURLToPath, URL } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

const here = (relative) => fileURLToPath(new URL(relative, import.meta.url));

export default defineConfig({
  root: here("."),
  plugins: [vue()],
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
