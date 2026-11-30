// `widgets/agents-productivity` - public API of the two `summary.agents`
// sections («Продуктивность» and «Профили и модели»).
//
// The widget takes the raw block plus its phase, so its own test can mount it
// without a store; the page computes the phase from `store.has`/`blockError`.

export { default as AgentsProductivity } from "./AgentsProductivity.vue";
export type { AgentsProductivityProps } from "./AgentsProductivity.vue";
export { modelsDiffer, productivityViewOf } from "./model/roles";
export type { AgentRoleView, ProductivityView, ProfileView } from "./model/roles";
