// Entry point of the Vue client.
//
// Task 1 only needs a real, typed entry that Vite can bundle: the build,
// the manifest and the server routes are what this task proves. The shell,
// router, store and pages arrive in later tasks; mounting an empty app here
// keeps the entry honest (the IIFE does run, `#app` gets a root) without
// claiming any screen exists.

import { createApp } from "vue";

// The client's stylesheet rides with the entry: Vite pulls it out into
// `dist/app.css` (the name is pinned by `build.lib.cssFileName`), which is the
// third artefact the server contract names next to `app.js` and its map.
import "./app.css";

createApp({ render: () => null }).mount("#app");
