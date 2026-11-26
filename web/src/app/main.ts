// The entry: the one module that owns the mount.
//
// Task 1 built this file around the only panel the page had; the shell
// (task 12) replaces what it mounts, not the job it holds. The order below
// is the order the parts must meet in:
//
//   1. `installNormalisedHash()` rewrites a legacy bookmark into the
//      router's spelling **before** any router exists to misread it;
//   2. `registerCatalogues()` loads the dictionary before the first
//      sentence renders;
//   3. `createAppProviders()` builds the store and the router over the real
//      page glob;
//   4. the app mounts into `#app` - which the legacy `index.html` does not
//      carry yet (task 23 adds it), so an absent host is a no-op, not an
//      error: on this branch the page stays the legacy one until the switch.
//
// The stylesheets ride with the entry as they did in task 1: Vite extracts
// them into `dist/app.css`, the third artefact of the server contract next
// to `app.js` and its map. The order is the cascade - tokens define what the
// base layout and the table rules consume - and `app.css` keeps the
// mount-point box task 1 promised.

import { createApp } from "vue";

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/tables.css";
import "./app.css";

import App from "./App.vue";
import { registerCatalogues } from "./i18n-register";
import { installNormalisedHash } from "./legacy-hash";
import { createAppProviders } from "./providers";

const host = document.getElementById("app");
if (host) {
  installNormalisedHash();
  registerCatalogues();
  const app = createApp(App);
  const { pinia, router } = createAppProviders();
  app.use(pinia).use(router);
  app.mount(host);
}
