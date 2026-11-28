// The kind of emptiness: the three states a section can be in.
//
// It is the class suffix (`empty-state--empty` and so on) and the dot's colour,
// and it is the same three words `blockState.ts` returns as a phase - kept as a
// type here because the component takes a kind, not a phase, and a page that
// writes `<EmptyState kind="unavailable">` must see the vocabulary it may use.

/** Which of the three states an empty section is in. */
export type EmptyKind = "empty" | "unavailable" | "loading";
