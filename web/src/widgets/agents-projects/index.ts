// `widgets/agents-projects` - public API of the «Карта проектов» section.
//
// The matrix rides on `agents.presence`; the page hands the widget
// `summary.presence.matrix` and that block's phase.

export { default as AgentsProjects } from "./AgentsProjects.vue";
export type { AgentsProjectsProps } from "./AgentsProjects.vue";
export { matrixViewOf } from "./model/matrix";
export type { MatrixCellView, MatrixRowView, MatrixView } from "./model/matrix";
