// Public API of `shared/ui/status` - the severity scale and the status strip.
//
// What a page needs from here is small and stable:
//
//   * `Chip` - the one way to print a severity word, with its tone;
//   * `STATUS_KEYS` / `StatusKey` / `TONE_OF` - the six values and how they map
//     to the four tones, so a page can group or filter without re-implementing
//     the table;
//   * `StatusBanner` / `StatusStrip` / `StatusMessage` - the shell's `warn` and
//     `error` line (a page does not mount these; the shell does).

export { default as Chip } from "./Chip.vue";
export type { StatusMessage } from "./messages";
export { STATUS_KEYS, UNESTIMATED_KEYS } from "./status-keys";
export type { StatusKey } from "./status-keys";
export { default as StatusBanner } from "./StatusBanner.vue";
export { default as StatusStrip } from "./StatusStrip.vue";
export { TONE_OF } from "./tones";
export type { ChipTone } from "./tones";
