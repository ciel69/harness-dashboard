// Public API of `shared/ui/empty` - the empty section's rule in one place.
//
// A page that has to say "nothing here" reaches for four things:
//
//   * `blockState(has, blockError)` - which of the three states the block is
//     in, from the two store readings requirement 17.3 names;
//   * `countedLabel(...)` - the heading's "0 of N" / `DASH`;
//   * `EmptyState` - the box, with `empty` / `unavailable` / `loading`;
//   * `BlockError` - the failure line under it, carrying `data-block-error`.
//
// Foundation supplies the rule and the boxes; whether a particular section
// calls them is each page spec's own acceptance (requirement 17.6).

export { default as BlockError } from "./BlockError.vue";
export { blockState, countedLabel } from "./blockState";
export type { BlockFailure, BlockPhase, BlockStatus } from "./blockState";
export { default as EmptyState } from "./EmptyState.vue";
export type { EmptyKind } from "./kinds";
