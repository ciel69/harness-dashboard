// Public API of `shared/ui/top-bar` - the header and the freshness indicator.
//
// The *rule* of the indicator (four states, one moment) is `entities/app-state`:
// `shared` may not import `entities`, so a page or a test that needs the rule
// rather than the badge reads it there. What this segment exports is the
// drawing: the two components, the sampler that feeds them, and the two types
// they share.

export { default as BrandMark } from "./BrandMark.vue";
export { default as FreshnessBadge } from "./FreshnessBadge.vue";
export { default as TopBar } from "./TopBar.vue";
export { useFreshness } from "./useFreshness";
export type { FreshnessSources, FreshnessView, UseFreshness } from "./useFreshness";
