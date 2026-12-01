// Public API of the `widgets/specs-in-flight` slice (FSD R2.4): the section the
// Tasks page renders on its board tab, and the model its owner test judges.
// `format.ts` is consumed here, never edited - it stays the one formatter.

export { default as SpecsInFlight } from "./SpecsInFlight.vue";
export type { SpecsInFlightProps, SpecsSelection } from "./SpecsInFlight.vue";
export { boardOf, cardOf, cardsOf, closedOf, closedRowsOf, groupsOf } from "./model/cards";
export type {
  BoardView,
  CardGroup,
  CardView,
  ClosedView,
  StandingView,
  StageState,
  StageView,
} from "./model/cards";
