// The frameworks the shell installs, in one place.
//
// `main.ts` stays what it was in task 1 - the one module that owns the
// mount - and everything the app installs comes from here, so a test that
// needs the same stack (or a narrower one, with synthetic pages) builds it
// through `createAppRouter(modules)` instead of importing the entry. The
// router here is created over the real page glob; that is the configuration
// the browser runs, and the only one that knows what pages exist today.

import { createPinia, type Pinia } from "pinia";
import type { Router } from "vue-router";

import { createAppRouter } from "./router";

/** The pair every `app.use(...)` in the entry comes from. */
export interface AppProviders {
  pinia: Pinia;
  router: Router;
}

export function createAppProviders(): AppProviders {
  return { pinia: createPinia(), router: createAppRouter() };
}
