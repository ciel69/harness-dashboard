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
//   4. `readBoot(document)` reads the inline boot block and `applyBoot` folds
//      it into the store **before** the mount, so the first render already
//      holds the server's latest built blocks (requirement 4.5) - no request
//      is made to get there;
//   5. the app mounts into `#app`, the host `index.html` carries; an absent
//      host stays a no-op rather than an error, so a page without the mount
//      point still loads instead of throwing. The shell opens the socket from
//      its own `onMounted` - after this first commit - so neither `fetch` nor
//      `new WebSocket` runs before the page has painted.
//
// The stylesheets ride with the entry as they did in task 1: Vite extracts
// them into `dist/app.css`, the third artefact of the server contract next
// to `app.js` and its map. The order is the cascade - tokens define what the
// base layout consumes, and the three shell sheets (navigation, header,
// status strip with the empty state) follow the base atoms they refine - and
// `app.css` keeps the mount-point box task 1 promised.

import { createApp } from "vue";

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/nav.css";
import "./styles/top-bar.css";
import "./styles/status.css";
import "./styles/tables.css";
import "./styles/link-cards.css";
import "./app.css";

import { useAppState } from "@/entities/app-state";

import App from "./App.vue";
import { readBoot } from "./boot";
import { registerCatalogues } from "./i18n-register";
import { installNormalisedHash } from "./legacy-hash";
import { createAppProviders } from "./providers";

const host = document.getElementById("app");
if (host) {
  installNormalisedHash();
  registerCatalogues();
  const { pinia, router } = createAppProviders();
  // The boot block is the first paint: fold it in before `mount`, never after.
  useAppState(pinia).applyBoot(readBoot(document));
  const app = createApp(App);
  app.use(pinia).use(router);
  app.mount(host);
}
