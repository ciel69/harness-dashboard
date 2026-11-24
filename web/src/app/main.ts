// Entry point of the Vue client.
//
// Task 1 only needs a real, typed entry that Vite can bundle: the build,
// the manifest and the server routes are what this task proves. The shell,
// router, store and pages arrive in later tasks; mounting an empty app here
// keeps the entry honest (the IIFE does run, `#app` gets a root) without
// claiming any screen exists.

import { createApp } from "vue";

createApp({ render: () => null }).mount("#app");
