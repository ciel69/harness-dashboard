// The messages the status strip renders.
//
// A message is a level and a sentence: the strip never builds text, and the
// shell never builds markup. Two levels, because two are all the rule set has -
// `info` is the header indicator's job (requirement 2.1), and a third level
// here would be a way to smuggle it back in.

/** One status message: what it is, and what it says. */
export interface StatusMessage {
  /** `error` for a broken build, `warn` for sources that could not be read. */
  level: "warn" | "error";
  /** The sentence, already translated; newlines are significant. */
  text: string;
}
