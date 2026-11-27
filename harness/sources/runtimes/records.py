"""The two records an adapter hands back: one session, one span.

`docs/telemetry-plane.md` section 3.1 is the schema these mirror. They live in
their own module for one mechanical reason: `base.py` already holds `Probe`, the
`Adapter` protocol, the registry, the decorator and `envelope()`, and the module
budget allows three top-level classes, so the records get a file. It is also the
right seam - a record is data a caller meets directly, `base.py` is the contract.

**Everything but the identity defaults to `None`** (P1): the session table has
~30 fields, and an adapter that fills three of them must not be forced to invent
the other twenty-seven. An absent metric is `None`, never `0`, because
`None` means "not in the runtime" and `0` means "measured zero".

Read-only by construction: no file, no connection, no import.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# `capability` values a session can carry (section 3.1). The floor is `envelope`:
# no transcript was read. `base.envelope()` reuses this constant.
CAPABILITY_ENVELOPE = "envelope"
CAPABILITY_TRANSCRIPT = "transcript"
CAPABILITY_HOOK = "hook"


@dataclass
class RawSession:
    """One runtime session before its spans are read - the session's identity.

    The five required fields are what the schema v2 session table keys on; every
    other field is optional. `capability` says how much was actually read, so a
    caller can tell an envelope-only session from a fully traced one without
    inspecting the spans.
    """

    id: str
    runtime: str
    origin: str
    started_at: str
    capability: str = CAPABILITY_ENVELOPE

    ended_at: Optional[str] = None
    agent: Optional[str] = None
    role: Optional[str] = None
    model: Optional[str] = None
    models: Optional[list] = None
    repo: Optional[str] = None
    task_key: Optional[str] = None
    spec: Optional[str] = None
    dispatch_id: Optional[str] = None
    parent_id: Optional[str] = None
    status: Optional[str] = None
    liveness: Optional[str] = None
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    tokens_cache_read: Optional[int] = None
    tokens_cache_write: Optional[int] = None
    tokens_reasoning: Optional[int] = None
    cost_rub: Optional[float] = None
    cost_kind: Optional[str] = None
    credits: Optional[float] = None
    credit_kind: Optional[str] = None
    join_kind: Optional[str] = None
    join_confidence: Optional[float] = None
    source_path: Optional[str] = None
    source_offset: Optional[int] = None
    attrs: Optional[dict] = None
    # Appended last so the positional order the earlier callers were written
    # against does not move (metrics-kiro-ingest 1).
    title: Optional[str] = None
    # A session the adapter proved unchanged against the journal's own stamp: the
    # writer plans no row for it, so `updated_at` does not move either
    # (metrics-kiro-ingest 2, Requirement 1.6).
    unchanged: bool = False
    # The decoded `messages.jsonl` events a `sessions()` read already paid for, so
    # the credit figure and the span rows are cut from one read of the stream
    # (metrics-kiro-ingest 3). `None` means "not read here" - the caller reads.
    stream: Optional[list] = None


@dataclass
class Span:
    """One row of the canonical model (section 3.1): session, turn, tool, interaction.

    `span_id` and `session_id` are the identity, `kind` says which row of the
    model this is, and `capability` how it was read. Every metric field is
    optional: a runtime that gives turns but no TTFT leaves `ttft_ms` at `None`,
    and the screen prints "not in the runtime" rather than a zero (P1).
    """

    span_id: str
    session_id: str
    kind: str
    capability: str

    parent_span_id: Optional[str] = None
    origin: Optional[str] = None
    dispatch_id: Optional[str] = None
    task_key: Optional[str] = None
    repo: Optional[str] = None
    spec: Optional[str] = None
    runtime: Optional[str] = None
    agent: Optional[str] = None
    role: Optional[str] = None
    model: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_ms: Optional[int] = None
    status: Optional[str] = None
    liveness: Optional[str] = None
    error_class: Optional[str] = None
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    tokens_cache_read: Optional[int] = None
    tokens_cache_write: Optional[int] = None
    tokens_reasoning: Optional[int] = None
    cost_rub: Optional[float] = None
    cost_kind: Optional[str] = None
    credits: Optional[float] = None
    credit_kind: Optional[str] = None
    ttft_ms: Optional[int] = None
    tool_name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_ok: Optional[bool] = None
    finish_reason: Optional[str] = None
    source_path: Optional[str] = None
    source_offset: Optional[int] = None
    join_kind: Optional[str] = None
    join_confidence: Optional[float] = None
    attrs: Optional[dict] = None
