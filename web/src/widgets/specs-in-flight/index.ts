// `widgets/specs-in-flight` - public API of the «Спеки в работе» strip.
//
// The page declares the block and mounts the strip; the strip reads
// `summary.specsInFlight` from the board and emits the one thing the page owns:
// the `(spec, repo)` pair a click puts into the table's existing filters.
//
// The model is exported because it is this slice's testable core - the shape of
// a card, the sentence of a stage, the worker and idle lines, the closed-day
// rows - and a caller that needs one of those questions answered should not
// re-derive them.

export { default as SpecsInFlight } from "./SpecsInFlight.vue";
export type { SpecsInFlightProps } from "./SpecsInFlight.vue";

export {
  VISIBLE_CLOSED,
  VISIBLE_PER_PROJECT,
  VISIBLE_PROJECTS,
  cardViews,
  closedHead,
  closedRows,
  groupsOf,
  projectHead,
  specsInFlightSection,
} from "./model/cards";
export type {
  CardView,
  ClosedHead,
  ClosedRow,
  MarkState,
  MarkView,
  ProjectGroup,
  ProjectHead,
  SpecRequest,
  SpecsSection,
  StageState,
  StageView,
} from "./model/cards";
