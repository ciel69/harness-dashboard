// Public API of the `entities/task` slice (FSD R2.4): the ledger rows with the
// fields legacy decorated in place, derived here on copies instead.
//
// A layer above reaches this slice through this file and nowhere deeper. The
// board's own guards stay in `entities/app-state`; this slice owns one thing -
// what a *task row* is once the three legacy fields are computed - and hands
// out pure functions plus the one `computed` wrapper a page mounts it through.

export { deriveTaskRow, deriveTaskRows, specNameOf, useTaskRows } from "./model/rows";
export type { DerivedFields, DerivedTaskRow, TaskRow } from "./model/rows";
