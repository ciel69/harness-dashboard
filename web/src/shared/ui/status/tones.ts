// The chip's tone table: which of the four pill tones a severity wears.
//
// Four tones, six values. `sparse`, `unknown` and `neutral` share grey on
// purpose - they all mean "no estimate" and are told apart by their word, not
// by a shade (requirement 16.1). Red, yellow and green each keep one tone of
// their own, and no tone serves two *estimated* values.
//
// Kept out of the component so a caller can ask "what tone would this be"
// without mounting a chip, and so the owner test can assert the mapping itself
// rather than a rendered class.

import type { StatusKey } from "./status-keys";

/** The four pill tones. */
export type ChipTone = "red" | "yellow" | "green" | "gray";

/** The tone per severity value. Total over the six. */
export const TONE_OF: Record<StatusKey, ChipTone> = {
  red: "red",
  yellow: "yellow",
  green: "green",
  sparse: "gray",
  unknown: "gray",
  neutral: "gray",
};
