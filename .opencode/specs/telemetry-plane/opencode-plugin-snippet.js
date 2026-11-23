// harness-spans.js - the telemetry plane's live layer: OpenCode events -> one JSON
// line each in <state>/harness-spans.jsonl.
//
// `.opencode/specs/telemetry-plane/tasks.md` task 7 (requirements 8.1-8.5). This
// is the snapshot the conductor installs at
// `~/.config/opencode/plugins/harness-spans.js`; it sits BESIDE
// `orca-opencode-status.js` and never replaces it, so the two share the one
// `event` hook OpenCode gives a plugin and nothing else.
//
// Shape, as the sibling plugin's: a bare module of helpers, an exported factory
// for OpenCode 1 (`export const HarnessSpansPlugin`, the `{ event }` object) and
// an `export default` that is either that factory or the OpenCode 2
// `{ id, server, setup }` object, chosen by `ORCA_OPENCODE_PLUGIN_API`. The
// conductor installs ONE file under both names.
//
// The rules that matter more than the event list:
//
// * **Never throw into the host.** Every handler is wrapped; a failed write is
//   no line at all, never a broken session. The factory itself cannot throw.
// * **Append-only, one line per event, one write per line.** A line is built as
//   a complete JSON string plus `\n` and handed to `fs.appendFileSync` once, so
//   a concurrent append cannot interleave half of it.
// * **No secrets.** Only ids, names, statuses, durations and counts are copied:
//   never a request body, a header, a token or a prompt. The event object is
//   read field by field (see `spanOf`), not stringified.
//
// The line shape `harness/telemetry/live.py` reads is:
//
//   {"event":"session.next.tool.called","session_id":"ses_…","runtime":"opencode",
//    "span_id":"opencode:ses_…:tool:call_1","kind":"tool","tool_name":"shell",
//    "tool_call_id":"call_1","status":"ok","duration_ms":12,
//    "mcp":{"server":"codegraph","tool":"explore"},"started_at":"…","ts":"…"}
//
// `span_id` is built here as well as in the reader, so a line read alone (a
// debug tail, a future exporter) still carries its identity; the reader rebuilds
// the same id and a second line about one call upserts instead of duplicating.

const fs = require("fs");
const os = require("os");
const path = require("path");

// How long an unanswered `permission.asked` / `question.asked` may sit before
// the plugin closes it itself (requirement 8.3). The reader never invents a
// close; a window that expires is written as its own `timeout` line.
const INTERACTION_TIMEOUT_MS = 10 * 60 * 1000;

// The tool name prefix every MCP server's tool carries: `mcp__<server>__<tool>`.
// Split once, so the spool carries `mcp.server` and `mcp.tool` apart and the
// reader never has to un-join a dotted string (requirement 8.2).
const MCP_PREFIX = "mcp__";

const OPEN = new Map();      // span key -> { line, at, timer } for open interactions
const STARTED = new Map();   // tool call id -> epoch ms the call was first seen
const NAMES = new Map();     // tool call id -> tool name, learned at `input.started`

function stateDir() {
  return (
    process.env.HARNESS_SPANS_STATE_DIR ||
    path.join(os.homedir(), ".config", "opencode", "state")
  );
}

function spoolFile() {
  return process.env.HARNESS_SPANS_FILE || path.join(stateDir(), "harness-spans.jsonl");
}

// One line, one write. A failure is swallowed: the caller is a host hook.
function append(record) {
  let text;
  try {
    text = JSON.stringify(record) + "\n";
  } catch (_err) {
    return false; // a cyclic payload is nothing to write, not a crash
  }
  try {
    fs.appendFileSync(spoolFile(), text, { encoding: "utf8" });
    return true;
  } catch (_err) {
    return false;
  }
}

function text(value) {
  return typeof value === "string" && value ? value : undefined;
}

function num(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function iso(ms) {
  return new Date(typeof ms === "number" ? ms : Date.now()).toISOString();
}

// `mcp__server__tool` -> { server, tool }; anything else is undefined.
function splitMcp(name) {
  if (typeof name !== "string" || !name.startsWith(MCP_PREFIX)) return undefined;
  const rest = name.slice(MCP_PREFIX.length);
  const at = rest.indexOf("__");
  if (at <= 0 || at + 2 >= rest.length) return undefined;
  return { server: rest.slice(0, at), tool: rest.slice(at + 2) };
}

function spanId(sessionID, kind, identity) {
  return "opencode:" + sessionID + ":" + kind + ":" + identity;
}

// One tool event as a spool line, or null when the event names no tool call.
// `duration_ms` is only written when the tool reports one, or when the plugin
// timed it from the first sighting of the call id - a number it can defend.
function toolLine(event, properties) {
  const part = properties.part && typeof properties.part === "object" ? properties.part : {};
  const state = part.state && typeof part.state === "object" ? part.state : {};
  const callID = text(part.callID) || text(part.call_id) || text(part.id) ||
    text(properties.callID) || text(properties.toolCallID) || text(properties.call_id) ||
    text(properties.id);   // OpenCode 2.3.0: the call id is `properties.id`
  const sessionID = text(properties.sessionID) || text(part.sessionID);
  if (!callID || !sessionID) return null;

  const name = text(part.tool) || text(properties.tool) || text(properties.toolName) ||
    text(properties.name) ||   // native: `session.tool.input.started` names the tool
    NAMES.get(callID);         // ...and the outcome event carries no name: remember it
  const rawStatus = text(state.status) || text(properties.status) ||
    (event === "session.tool.success" ? "completed" :
     event === "session.tool.failed" ? "error" : undefined);
  const status = rawStatus === "completed" ? "ok" : rawStatus === "error" ? "error" : rawStatus;

  let durationMs = num(properties.durationMs) || num(properties.duration_ms) ||
    num(state.time && state.time.end && state.time.end - state.time.start);
  if (durationMs === undefined && STARTED.has(callID)) {
    durationMs = Math.max(0, Date.now() - STARTED.get(callID));
  }
  if (name && !NAMES.has(callID)) NAMES.set(callID, name);
  if (NAMES.size > 2048) NAMES.delete(NAMES.keys().next().value);
  if (!STARTED.has(callID)) STARTED.set(callID, Date.now());
  if (STARTED.size > 2048) STARTED.delete(STARTED.keys().next().value);

  const record = {
    event: event,
    session_id: sessionID,
    runtime: "opencode",
    span_id: spanId(sessionID, "tool", callID),
    kind: "tool",
    tool_name: name,
    tool_call_id: callID,
    status,
    duration_ms: durationMs,
    started_at: iso(state.time && state.time.start),
    ts: iso(properties.time),
  };
  const mcp = splitMcp(name);
  if (mcp) record.mcp = mcp;
  else if (text(properties.mcpServer)) {
    // A server that names its tool plainly still gives both halves apart.
    record.mcp = { server: text(properties.mcpServer),
                   tool: text(properties.mcpTool) || name };
  }
  for (const key of ("agent", "model", "message_id", "parent_span_id")) {
    const value = text(properties[key]) || text(part[key]);
    if (value) record[key] = value;
  }
  return record;
}

// An interaction line: the request id is the identity, so `asked` and `replied`
// land on one span and the reader upserts (requirement 8.3).
function interactionLine(type, properties) {
  const requestID = text(properties.requestID) || text(properties.requestId) ||
    text(properties.id);
  const sessionID = text(properties.sessionID) || text(properties.session_id);
  if (!requestID || !sessionID) return null;
  const replied = type.endsWith(".replied") || type.endsWith(".rejected");
  const asked = type.endsWith(".asked");
  return {
    event: type,
    session_id: sessionID,
    runtime: "opencode",
    span_id: spanId(sessionID, "interaction", requestID),
    kind: "interaction",
    request_id: requestID,
    status: replied ? "replied" : asked ? "open" : undefined,
    ts: iso(properties.time),
  };
}

// `permission.asked` / `question.asked` open a span; a timer closes it at
// `timeout` when no reply arrives, so a live prompt never stays open forever.
function trackOpen(line) {
  const key = line.span_id;
  const existing = OPEN.get(key);
  if (existing && existing.timer) clearTimeout(existing.timer);
  const timer = setTimeout(() => {
    OPEN.delete(key);
    append({ ...line, event: line.event + ".timeout", status: "timeout",
             ended_at: iso(), ts: iso() });
  }, INTERACTION_TIMEOUT_MS);
  // A timer must never keep the process alive on its own.
  if (timer && typeof timer.unref === "function") timer.unref();
  OPEN.set(key, { line, at: Date.now(), timer });
}

function settleOpen(sessionID) {
  // `session.idle` closes the session's open interaction spans: a prompt that
  // was answered and whose reply event was missed is `closed`, never left open.
  for (const [key, entry] of OPEN) {
    if (entry.line.session_id !== sessionID) continue;
    if (entry.timer) clearTimeout(entry.timer);
    OPEN.delete(key);
    append({ ...entry.line, event: entry.line.event + ".closed", status: "closed",
             ended_at: iso(), ts: iso() });
  }
  for (const callID of Array.from(STARTED.keys())) STARTED.delete(callID);
}

// The one event handler. It is wrapped by `dispatch`, so a throw here is a
// silent no-op for the host and never a broken session.
function handle(event) {
  if (!event || typeof event.type !== "string") return;
  const properties = event.properties && typeof event.properties === "object"
    ? event.properties : {};
  const type = event.type;

  // OpenCode 2.3.0's native tool vocabulary, measured from a live session:
  // `session.tool.input.started` names the tool (`properties.name`),
  // `session.tool.called`/`progress` mark it running, `session.tool.success` and
  // `session.tool.failed` are the outcomes - and every one of them names the call
  // as `properties.id`. The `session.next.tool.*` names are OpenCode 1 and never
  // fire here; keeping both costs one condition.
  if (type === "session.tool.input.started" || type === "session.tool.called" ||
      type === "session.tool.progress" || type === "session.tool.success" ||
      type === "session.tool.failed" ||
      type === "session.next.tool.called" || type === "session.next.tool.progress" ||
      type === "session.next.tool.result") {
    const line = toolLine(type, properties);
    if (line) append(line);
    return;
  }

  // The native OpenCode 2 stream carries a tool call as `message.part.updated`
  // with `part.type === "tool"` - measured against the sibling plugin that
  // works in this build (it subscribes to the same list). `session.next.tool.*`
  // is the OpenCode 1 vocabulary and never fires here; keeping both costs one
  // condition and means the line does not depend on which host it runs in.
  if (type === "message.part.updated" || type === "message.updated") {
    // Only a tool part is a span; a text or reasoning part is not (requirement 8.1).
    const part = properties.part;
    if (part && part.type === "tool") {
      const line = toolLine(type, properties);
      if (line) append(line);
    }
    return;
  }

  if (type === "permission.asked" || type === "question.asked" ||
      type === "permission.v2.asked" || type === "question.v2.asked") {
    const line = interactionLine(type, properties);
    if (line) {
      append(line);
      trackOpen(line);
    }
    return;
  }

  if (type === "permission.replied" || type === "permission.v2.replied" ||
      type === "question.replied" || type === "question.rejected" ||
      type === "question.v2.replied" || type === "question.v2.rejected") {
    const line = interactionLine(type, properties);
    if (line) {
      const had = OPEN.get(line.span_id);
      if (had && had.timer) clearTimeout(had.timer);
      OPEN.delete(line.span_id);
      append(line);
    }
    return;
  }

  if (type === "session.idle") {
    const sessionID = text(properties.sessionID);
    if (!sessionID) return;
    append({ event: type, session_id: sessionID, runtime: "opencode",
             span_id: spanId(sessionID, "session", "idle"), kind: "session",
             status: "idle", ended_at: iso(), ts: iso(properties.time) });
    settleOpen(sessionID);
  }
}

// A handler that cannot throw into the host: any error becomes no line.
function dispatch(event) {
  try {
    handle(event);
  } catch (_err) {
    /* a failed write is a missing line, never a broken session */
  }
}

export const HarnessSpansPlugin = (_ctx) => ({
  event: async (input) => {
    dispatch(input && input.event ? input.event : input);
  },
  // A host that disposes the plugin drops pending timers with it.
  dispose: async () => {
    for (const entry of OPEN.values()) if (entry.timer) clearTimeout(entry.timer);
    OPEN.clear();
    STARTED.clear();
  },
});

// OpenCode 2: subscribe once and feed the same handler. A setup that cannot
// subscribe returns a no-op disposer instead of throwing at startup.
async function setupHarnessSpans(ctx) {
  const noop = async () => {};
  try {
    if (!ctx || typeof ctx.event?.subscribe !== "function") {
      // Silence here is how the live layer was dead for a day without a
      // single line in any log: a host without the v2 event API must say so.
      console.warn("[harness-spans] no ctx.event.subscribe - live spans disabled");
      return noop;
    }
    const controller = new AbortController();
    const consume = async () => {
      for await (const input of ctx.event.subscribe({ signal: controller.signal })) {
        if (controller.signal.aborted) break;
        dispatch({ type: input?.type, properties: input?.data || input?.properties || {} });
      }
    };
    consume().catch((error) => {
      if (!controller.signal.aborted) {
        console.warn("[harness-spans] event subscription failed:", error && error.message);
      }
    });
    return async () => {
      controller.abort();
      for (const entry of OPEN.values()) if (entry.timer) clearTimeout(entry.timer);
      OPEN.clear();
    };
  } catch (_err) {
    return noop;
  }
}

export default process.env.ORCA_OPENCODE_PLUGIN_API === "v1" ? HarnessSpansPlugin : {
  id: "harness-spans",
  server: HarnessSpansPlugin,
  setup: setupHarnessSpans,
};
