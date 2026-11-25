// Public entry of the `config` segment.
//
// `shared/config` answers one question: which `localStorage` keys does this
// client share with the page it replaces. A caller in another segment reaches
// it here, not through `storage-keys.ts` - the FSD rule `check-fsd.mjs` enforces
// as `DEEP-IMPORT`, and also what keeps the key spellings out of components as
// path imports.

export { DENSITY_KEY, LANG_KEY, LANGUAGES, METRIC_KEY } from "./storage-keys";
export type { Language } from "./storage-keys";
