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
  every registered adapter must not need to know which ones are stubs;
* `records(directory)` -> the raw records `reader.load_records` reads from that
  directory, so the sample transcripts in `tests/fixtures/transcripts/` are
  already something the harness parses today and a parser later only has to
  interpret them. A missing directory is `[]`, the same normal "not here" the
  other methods answer.

Neither stub invents a metric and neither parses a transcript (P1, P5): the
reader opens files read-only, and nothing here interprets a record.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .base import Probe, RawSession, adapter
from .reader import load_records


class _TranscriptStub:
    """The two shared answers of a transcript stub; subclasses name themselves."""

    name = ""
    reason = ""

    def probe(self) -> Probe:
        """No transcript adapter yet, so the runtime is not traceable here."""
        return Probe(available=False, reason=self.reason)

    def sessions(self, since: Optional[str] = None) -> list:
        """Nothing is read until `probe()` says the data is available."""
        return []

    def spans(self, session: RawSession) -> list:
        """No transcript parser yet: a session yields no spans, not a guess."""
        return []

    def records(self, directory) -> list:
        """The raw records under `directory`; a missing one is `[]`, never a raise."""
        return load_records(Path(directory))


@adapter
class ClaudeAdapter(_TranscriptStub):
    """Placeholder for `~/.claude/projects/**/*.jsonl` (433 transcripts, 1.86 GB).

    The format is measured and documented (section 1.2: `assistant.message.usage`
    tokens, `api-request.params.model`, `tools-used`), only the parser is not
    written. The capability says it will be a transcript adapter when it is.
    """

    name = "claude"
    reason = "claude transcript adapter not implemented (P2, deferred)"
    capability = {"ttft": "estimated", "tokens": "direct", "tools": "direct"}


@adapter
class CodexAdapter(_TranscriptStub):
    """Placeholder for `~/.codex/sessions/**/rollout-*.jsonl.zst` (1.78 GB).

    The one runtime with a ready TTFT field (section 4: `task_complete`
    `time_to_first_token_ms`), which is why its capability promises a direct
    TTFT - when the parser exists.
    """

    name = "codex"
    reason = "codex transcript adapter not implemented (P2, deferred)"
    capability = {"ttft": "direct", "tokens": "direct", "tools": "direct"}
