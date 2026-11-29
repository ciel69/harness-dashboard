// The slice's public API: the widget, the row cap, and the row builder when a
// page wants the rows without the table.

export { default as OtelSessionList, SESSION_LIST_LIMIT } from "./OtelSessionList.vue";
export type { OtelSessionListProps } from "./OtelSessionList.vue";
export { sessionRowsOf } from "./model/rows";
export type { SessionRow } from "./model/rows";
