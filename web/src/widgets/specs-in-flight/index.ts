// Public API of the `widgets/specs-in-flight` slice (FSD R2.4): the board the
// «Спеки» page renders, and the model its owner test judges. `format.ts` is
// consumed here, never edited - it stays the one formatter.

export { default as SpecsInFlight } from "./SpecsInFlight.vue";
export { boardOf, cardOf, cardsOf, closedOf, closedRowsOf, groupsOf, GROUP_CAP, specsInFlightOf } from "./model/cards";
export type {
  BoardView,
  CardGroup,
  CardView,
  ClosedView,
  MarkState,
  MarkView,
  StageState,
  StageView,
} from "./model/cards";
