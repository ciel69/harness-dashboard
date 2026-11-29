// The slice's public API: the widget and the two facts a page test reads from
// it (`SESSION_LIST_LIMIT`, and the row builder when a page wants rows).

export { default as OtelSessionList, SESSION_LIST_LIMIT, sessionRowsOf } from "./OtelSessionList.vue";
export type { OtelSessionListProps, SessionRow } from "./OtelSessionList.vue";
