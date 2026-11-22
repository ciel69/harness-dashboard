"""One adapter per runtime: the contract, the registry and the `envelope` fallback.

`docs/telemetry-plane.md` section 8.2 - an adapter is a contract, not a file:

    adapter(runtime) -> {
      probe():            {available, root, version, reason}
      sessions(since):    [RawSession]
      spans(session):     [Span]            # turn | tool | interaction
      capability:         {ttft, tokens, tools, ...}
    }

* `records.py` - the two records an adapter hands back (`RawSession`, `Span`).
* `base.py`   - the `Adapter` protocol, `Probe`, the `REGISTRY`, the `adapter`
  decorator and `envelope()`.
* `reader.py` - the raw-record half of a transcript adapter: a directory of
  JSONL files comes back as a record list, and a missing one as `[]`.
* `_stubs.py` - `claude` and `codex`: registered, `available: False`, no spans,
  and a `records()` that reads their fixture-shaped transcripts through
  `reader.py`.
* `join.py`   - the session join ladder (section 3.2): `.harness/dispatch.json`
  raises a session to `session-id` at confidence 1.0, and a directory without
  the marker falls through to `dir` or `none`.
* `opencode.py` - the one adapter with raw data on this machine: `session_v2`
  for the session, `session_message` for one `turn` per assistant message and
  one `tool` per tool part. Its `capability` says `ttft: "none"`, because the
  store records no time-to-first-token.
* `kiro.py`   - Kiro's per-session event stream (`~/.kiro/sessions/<hash>/<id>/`):
  `turn_start`/`turn_end` become `turn` spans, `tool_call`/`tool_result` become
  `tool` spans, `pending_interaction` becomes an `interaction` span, and credits
  are the running total Kiro reports (`creditSplit`), marked `measured`.

`envelope()` is the floor of the capability matrix (section 4.1): any runtime it
is handed becomes a session record with `capability: "envelope"` and no spans,
and no exception escapes. A runtime with no adapter at all therefore still
appears on the Agents screen - its metrics read "not in the runtime", never 0.

This package is a self-contained leaf: it imports only from its own modules, not
from `util`, `domain` or the rest of `sources`, so the layer table of
`test_layering.py` (`sources` may reach `util`, `domain.models`, `sources`) holds
without an edit. `base.py` is the one module the layer table names for
`telemetry`, so importing these runtimes never widens the allowed edges.
"""
from __future__ import annotations

from .base import REGISTRY, Adapter, Probe, RawSession, Span, adapter, envelope
from .reader import load_records

# Imported for its side effect only: the two stubs register themselves through
# the `adapter` decorator at import time, so `REGISTRY` is populated by the one
# `import harness.sources.runtimes` a caller writes - a real adapter later is a
# new file plus one line here, with nothing else to edit.
from . import _stubs  # noqa: E402  (side effect: registers `claude` and `codex`)
from . import kiro  # noqa: E402  (side effect: registers `kiro`)
from . import opencode  # noqa: E402  (side effect: registers `opencode`)

__all__ = [
    "Adapter", "Probe", "RawSession", "Span", "REGISTRY", "adapter", "envelope",
    "load_records", "kiro", "opencode",
]
