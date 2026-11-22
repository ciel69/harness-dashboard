"""`claude` and `codex`: registered, unavailable, and honest about why.

`docs/telemetry-plane.md` section 13 (P2, deferred 20.11.2026): the transcript
adapters for claude and codex are not built yet. Their contract, their registry
entries and these stubs ship anyway, so turning one on later is **one file plus
one line in `runtimes/__init__.py`** - the schema, the server and the UI do not
move.

Until then each stub answers exactly what the design says a runtime without a
transcript adapter answers:

* `probe()` -> `available: False` with a non-empty `reason`, so the Agents screen
  says "not in the runtime" and names the adapter that is missing (8.3);
* `sessions()` and `spans()` -> `[]`, without raising: a collector that probes
  every registered adapter must not need to know which ones are stubs.

Neither stub invents a metric and neither reads a file (P1, P5).
"""
from __future__ import annotations

from typing import Optional

from .base import Probe, RawSession, adapter


@adapter
class ClaudeAdapter:
    """Placeholder for `~/.claude/projects/**/*.jsonl` (433 transcripts, 1.86 GB).

    The format is measured and documented (section 1.2: `assistant.message.usage`
    tokens, `api-request.params.model`, `tools-used`), only the parser is not
    written. The capability says it will be a transcript adapter when it is.
    """

    name = "claude"
    capability = {"ttft": "estimated", "tokens": "direct", "tools": "direct"}

    def probe(self) -> Probe:
        """No transcript adapter yet, so the runtime is not traceable here."""
        return Probe(
            available=False,
            reason="claude transcript adapter not implemented (P2, deferred)",
        )

    def sessions(self, since: Optional[str] = None) -> list:
        """Nothing is read until `probe()` says the data is available."""
        return []

    def spans(self, session: RawSession) -> list:
        """No transcript parser yet: a session yields no spans, not a guess."""
        return []


@adapter
class CodexAdapter:
    """Placeholder for `~/.codex/sessions/**/rollout-*.jsonl.zst` (1.78 GB).

    The one runtime with a ready TTFT field (section 4: `task_complete`
    `time_to_first_token_ms`), which is why its capability promises a direct
    TTFT - when the parser exists.
    """

    name = "codex"
    capability = {"ttft": "direct", "tokens": "direct", "tools": "direct"}

    def probe(self) -> Probe:
        """No transcript adapter yet, so the runtime is not traceable here."""
        return Probe(
            available=False,
            reason="codex transcript adapter not implemented (P2, deferred)",
        )

    def sessions(self, since: Optional[str] = None) -> list:
        """Nothing is read until `probe()` says the data is available."""
        return []

    def spans(self, session: RawSession) -> list:
        """No transcript parser yet: a session yields no spans, not a guess."""
        return []
