// The six severity values, in one place.
//
// `data-status` is the contract every page and every status chip shares, so
// the list and its type are declared here, in a plain module: `Chip.vue` needs
// the values, the owner test asserts on all six, and a page spec only ever
// needs the type. Declaring them inside the component would make the list
// importable only from a `.vue` file, which no consumer outside Vue can do.
//
// The tone mapping is *not* here - it is the chip's own look, and it is the one
// thing a redesign of the chip may change without touching any caller.

/** One severity value: the six `data-status` strings. */
export type StatusKey = "red" | "yellow" | "green" | "sparse" | "unknown" | "neutral";

/** All six, in the order the design's table lists them. */
export const STATUS_KEYS: readonly StatusKey[] = ["red", "yellow", "green", "sparse", "unknown", "neutral"];

/** The three "no estimate" values: one grey, told apart by their caption. */
export const UNESTIMATED_KEYS: readonly StatusKey[] = ["sparse", "unknown", "neutral"];
