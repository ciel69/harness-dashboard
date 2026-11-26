// `readBoot(document)` - the boot block the server inlines into `index.html`.
//
// The first paint must not wait for a request (requirement 4.5), so the server
// writes the latest built versions of the inline blocks into one
// `<script id="harness-boot" type="application/json">` element and the client
// reads it **before** `app.mount`. Everything about that read is defensive,
// because the element is the one place a malformed document can reach the app
// before any code of ours runs:
//
//   * **A missing element, an empty body, a value that is not an object, or
//     JSON that does not parse is `null`** - not an exception and not a
//     half-read boot. A client with no boot opens the socket and draws from the
//     frames, which is the same page one frame later.
//   * **`v` must be `1`**, the version this client speaks. A future server's
//     payload is not guessed at: `null` and the socket again.
//   * **`stale` is mandatory at both levels.** The server always writes it
//     (requirement 4.2); a payload without it is a document this client cannot
//     make an honest banner out of, so it is refused rather than defaulted to
//     "fresh".
//   * **Every block must carry its own `stale`** for the same reason. A block
//     missing it is dropped, not invented: the rest of the boot still paints.
//     `builtAt` may be any string; an unparseable stamp ages to infinity and the
//     banner stays up - the conservative direction.
//
// The narrowing is explicit rather than a cast: `JSON.parse` returns `any`, and
// a `as Boot` on it would make every field below a promise nobody checked.

import type { Boot } from "@/shared/api";

/** The element's id; the marker the server replaces (`harness/app/inline.py`). */
export const BOOT_ELEMENT_ID = "harness-boot";

/** The protocol version this client reads; any other is not a boot for it. */
const BOOT_VERSION = 1;

/** Whether `value` is a plain object (`null` and arrays are not). */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** One embedded block, or `null` when its mandatory fields are missing. */
function readBlock(value: unknown): Boot["blocks"][string] | null {
  if (!isRecord(value)) return null;
  const { revision, at, stale } = value;
  if (typeof revision !== "number" || typeof at !== "string" || typeof stale !== "boolean") return null;
  const data = isRecord(value.data) ? value.data : {};
  const warnings = Array.isArray(value.warnings)
    ? value.warnings.filter((item): item is string => typeof item === "string")
    : undefined;
  return { revision, at, data, stale, ...(warnings === undefined ? {} : { warnings }) };
}

/**
 * The boot block in `document`, or `null` when there is none this client can
 * use. Never throws.
 */
export function readBoot(doc: Document | null | undefined): Boot | null {
  if (!doc) return null;
  const element = doc.getElementById(BOOT_ELEMENT_ID);
  const raw = element?.textContent;
  if (typeof raw !== "string" || raw.trim() === "") return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecord(parsed)) return null;
  if (parsed.v !== BOOT_VERSION) return null;
  if (typeof parsed.builtAt !== "string" || typeof parsed.stale !== "boolean") return null;
  if (!isRecord(parsed.blocks)) return null;
  const blocks: Boot["blocks"] = {};
  for (const [id, value] of Object.entries(parsed.blocks)) {
    const block = readBlock(value);
    if (block !== null) blocks[id] = block;
  }
  return { v: BOOT_VERSION, builtAt: parsed.builtAt, stale: parsed.stale, blocks };
}