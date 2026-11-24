// Vitest inherits the Vite aliases and the Vue plugin from `vite.config.ts`;
// nothing about the bundle matters to a test, so only the test environment is
// added. `jsdom` because components mount into a real DOM.
import { fileURLToPath, URL } from "node:url";

import { defineConfig, mergeConfig } from "vitest/config";

import viteConfig from "./vite.config";

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: "jsdom",
      // The globs below are relative to `web/`, not to wherever vitest was
      // started: the repository root has its own legacy `src/` and `tests/`,
      // and `tests/*.test.mjs` there are hand-run `node` scripts (esbuild era),
      // not vitest suites.
      root: fileURLToPath(new URL("./", import.meta.url)),
      include: ["src/**/*.test.ts", "tests/**/*.test.ts"],
    },
  }),
);
