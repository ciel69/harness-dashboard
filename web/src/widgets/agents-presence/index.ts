// `widgets/agents-presence` - public API of the «Сейчас работают» section.
//
// The page composes the widget and computes the block's phase from the store;
// the widget takes the raw `summary.presence` plus that phase, so its own test
// can mount it without a store.

export { default as AgentsPresence } from "./AgentsPresence.vue";
export type { AgentsPresenceProps } from "./AgentsPresence.vue";
export { presenceViewOf, workLabelOf } from "./model/presence";
export type { PresenceRowView, PresenceView } from "./model/presence";
