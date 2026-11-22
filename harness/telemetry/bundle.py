"""`telemetry/bundle.py` - one self-contained, deterministic bundle for the analyst.

`docs/telemetry-plane.md` section 9.1 and `.opencode/specs/telemetry-plane`
requirements 10.2-10.4 / task 17: the analyst agent reads a *slice*, never the
logs themselves - one full transcript is up to 20 MB and an agent that read it
would burn more than the improvement saves. This module assembles that slice.

**Offline by construction: no network, no model calls.** Everything here is the
local data a caller hands in - the session facts, the spans, the parsed log
report, the rule registry, the files to inventory - so the artefact can be
rebuilt on a machine with no network and with no model provider reachable. That
is the point of the bundle, and it is not an accident of the current caller.

The bundle has exactly **five parts**:

* `scope` - what it is about: agent, window, repos, spec, and two counts;
* `numbers` - the aggregates: errors by class, retries by level, tool names,
  token and time totals, money with its kind;
* `evidence` - the raw material: tool errors, retries at all three levels, and
  the worst sessions (see `bundle_evidence`);
* `inventory` - file paths with `sha256`, **never file contents**;
* `history` - what the plane recorded before for the same scope (the registry).

**Deterministic.** Two runs over one window produce a byte-identical file:
`to_json` sorts keys, every list is sorted by a stable key, nothing about the
build itself (no `built_at`, no hostname, no absolute path where a relative one
will do) reaches the output, and no dict ordering leaks out of the writer.

**A token budget of 60 000, and only `evidence` is trimmed.** When the encoded
bundle is over budget, evidence items are dropped largest and least-informative
first and `meta.truncated` is set with the count dropped. `numbers`, `inventory`
and `history` are never trimmed: a wrong aggregate is worse than a missing one,
and a file missing from `inventory` looks like a file that does not exist.

Read-only by construction: it opens a file only to hash it (`mode="rb"`).
"""
from __future__ import annotations

import hashlib
import json
import math
import os

from harness.telemetry.bundle_evidence import (
    RETRY_LEVELS,
    build_evidence,
    span_retry_levels,
)

# Requirement 10.2: the five parts, in the order the bundle lists them.
PARTS = ("scope", "numbers", "evidence", "inventory", "history")

# The token budget, and the divisor that estimates tokens from characters.
# Deterministic on purpose: a real tokeniser is a model call, and this module
# makes none. Four characters per token errs high, the safe direction for a cap.
BUDGET_TOKENS = 60000
CHARS_PER_TOKEN = 4

# The seven `error_class` keys the numbers block always prints, so a missing key
# is never read as "not asked"; the flat list of four without the trailing
# `unknown` is what `sources/logclass` names, and `unknown` is its honest add.
ERROR_CLASSES = (
    "provider-5xx", "usage-limit", "timeout", "transport", "mcp", "catalog",
    "unknown",
)


def build_bundle(agent=None, window=None, repos=None, spec=None, session_facts=None,
                 spans=None, log_report=None, history=None, inventory_files=None,
                 budget=BUDGET_TOKENS):
    """Assemble the five-part bundle from the local data handed in.

    Every input is optional, so an empty window produces a valid bundle with
    empty parts rather than an exception (task 17). The inputs:

    * `agent` - the agent the slice is about; `None` is "every agent";
    * `window` - `{"start": iso, "end": iso}` (ISO-8601 text, kept verbatim);
    * `repos` - the repositories in scope, as the caller knows them;
    * `spec` - the spec the window belongs to (a repo-relative path or a name);
    * `session_facts` - `sources/session_facts`-shaped rows (`id`, `runtime`,
      `agent`, `repo`, `turn_count`, `tool_calls`, `started_at`, `ended_at`,
      `cost_rub`, `cost_kind`, `tokens_*`, ...); only the in-window rows are used;
    * `spans` - journal `spans`-shaped rows (`session_id`, `kind`, `status`,
      `error_class`, `tool_name`, `tool_ok`, `duration_ms`, `tokens_*`);
    * `log_report` - the merged `sources/logs.collect` result, or its `data`;
    * `history` - the rule registry rows (`harness-rules.jsonl`);
    * `inventory_files` - an iterable of `(label, path, base)` triples or
      `(label, path)` pairs; `base` makes the stored path relative.

    Returns `{scope, numbers, evidence, inventory, history, meta}`.
    """
    scoped = _in_window(session_facts or [], window)
    bundle = {
        "scope": _scope(agent, window, repos, spec, scoped, spans or []),
        "numbers": _numbers(scoped, spans or [], log_report),
        "evidence": build_evidence(agent, scoped, spans or []),
        "inventory": _inventory(inventory_files or []),
        "history": _history(history or []),
    }
    return _apply_budget(bundle, budget)


def to_json(bundle):
    """The bundle as the deterministic text the analyst file holds.

    One line of JSON with sorted keys, no ASCII escaping (window and repo names
    are UTF-8) and no trailing whitespace, so the same dict encodes to the same
    bytes on any run and any host.
    """
    return json.dumps(bundle, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), default=str)


def token_estimate(text):
    """The deterministic token estimate of `text` (`ceil` of chars / 4)."""
    if not text:
        return 0
    return int(math.ceil(len(text) / float(CHARS_PER_TOKEN)))


def size_of(bundle):
    """`(tokens, chars)` of the bundle's encoded form."""
    text = to_json(bundle)
    return token_estimate(text), len(text)


def _apply_budget(bundle, budget):
    """Trim `evidence` until the encoded bundle fits `budget` tokens.

    `build_evidence` hands the items back least-informative-last, so a tail pop
    drops the largest work row first. `numbers`, `inventory` and `history` are
    never touched. `meta.truncated` says whether anything was dropped, and
    `meta.dropped` how many items.
    """
    tokens, chars = size_of(bundle)
    if tokens <= budget:
        bundle["meta"] = _meta(tokens, chars, budget, False, 0,
                               len(bundle["evidence"].get("items", [])))
        return bundle
    items = bundle["evidence"].get("items", [])
    dropped = 0
    while tokens > budget and items:
        items.pop()
        dropped += 1
        tokens, chars = size_of(bundle)
    bundle["meta"] = _meta(tokens, chars, budget, True, dropped, len(items))
    return bundle


def _meta(tokens, chars, budget, truncated, dropped, kept):
    """The one block that describes the build: size, cost, and what was cut.

    `overBudget` is True only when the **fixed** parts (`numbers`, `inventory`,
    `history`, `scope`) alone exceed the budget: the evidence is empty by then
    and there is nothing left the module is allowed to trim. It is reported, not
    silently accepted, because the fix belongs to the caller's inventory
    selection and not to a rule that would hide a file.
    """
    return {
        "tokens": tokens,
        "chars": chars,
        "budget": budget,
        "truncated": truncated,
        "dropped": dropped,
        "evidenceKept": kept,
        "overBudget": bool(tokens > budget),
        "tokenEstimator": "ceil(chars/%d)" % CHARS_PER_TOKEN,
    }


def _in_window(rows, window):
    """The session rows whose start falls in `window` (`None` admits all).

    `window` is `{"start": iso, "end": iso}`; a missing bound is open on that
    side. Rows are kept as given and never mutated.
    """
    if not window:
        return list(rows)
    start = window.get("start")
    end = window.get("end")
    out = []
    for row in rows:
        stamp = row.get("started_at") or row.get("last_event_at")
        if start and (stamp is None or str(stamp) < str(start)):
            continue
        if end and (stamp is None or str(stamp) > str(end)):
            continue
        out.append(row)
    return out


def _scope(agent, window, repos, spec, scoped, spans):
    """What the bundle is about: agent, window, repos, spec, and two counts."""
    session_ids = {row.get("id") for row in scoped if row.get("id")}
    dispatches = {row.get("dispatch_id") for row in scoped if row.get("dispatch_id")}
    for span in spans:
        if span.get("dispatch_id"):
            dispatches.add(span["dispatch_id"])
    repo_names = sorted({_repo_name(name) for name in (repos or []) if name})
    if not repo_names:
        repo_names = sorted({_repo_name(row.get("repo")) for row in scoped
                             if row.get("repo")})
    return {
        "agent": agent,
        "window": _clean_window(window),
        "repos": repo_names,
        "spec": spec,
        "sessions": len(session_ids),
        "dispatches": len(dispatches),
    }


def _clean_window(window):
    """The window as its two bounds, verbatim, or `None` when none was given."""
    if not window:
        return None
    return {"start": window.get("start"), "end": window.get("end")}


def _repo_name(name):
    """A repo path as its last part, so no absolute path is stored."""
    text = str(name).replace("\\", "/").rstrip("/")
    return text.split("/")[-1] or text


def _numbers(scoped, spans, log_report):
    """The aggregates: tokens, time, tools, errors, retries, money - never rows."""
    totals = {"tokens_in": 0, "tokens_out": 0, "cache_read": 0, "reasoning_tokens": 0,
              "cost_rub": 0.0, "duration_ms": 0, "ttft_ms": 0}
    cost_kinds = {}
    for row in scoped:
        for key in ("tokens_in", "tokens_out", "cache_read", "reasoning_tokens"):
            totals[key] += _num(row.get(key))
        totals["cost_rub"] += _num(row.get("cost_rub"))
        kind = row.get("cost_kind")
        if kind:
            cost_kinds[kind] = cost_kinds.get(kind, 0) + 1
    turns = tool_calls = tool_errors = 0
    tool_names = {}
    error_class = {name: 0 for name in ERROR_CLASSES}
    for span in spans:
        kind = span.get("kind")
        if kind == "turn":
            turns += 1
        elif kind == "tool":
            tool_calls += 1
            name = span.get("tool_name") or "unknown"
            tool_names[name] = tool_names.get(name, 0) + 1
            if span.get("tool_ok") in (0, False):
                tool_errors += 1
        totals["duration_ms"] += _num(span.get("duration_ms"))
        totals["ttft_ms"] += _num(span.get("ttft_ms"))
        cls = span.get("error_class")
        if cls:
            error_class[cls] = error_class.get(cls, 0) + 1
    # A provider retry has no turn span, and a class the log named is a class
    # the numbers carry: the log report is folded in where it exists.
    for cls, count in _log_counts(log_report).items():
        error_class[cls] = error_class.get(cls, 0) + count
    log_retries = _log_retries(log_report)
    span_retries = span_retry_levels(spans)
    retries = {level: span_retries[level] + int(log_retries.get(level) or 0)
               for level in RETRY_LEVELS}
    return {
        "sessions": len({row.get("id") for row in scoped if row.get("id")}),
        "turns": turns,
        "toolCalls": tool_calls,
        "toolErrors": tool_errors,
        "toolErrorRate": _rate(tool_errors, tool_calls),
        "tools": {name: tool_names[name] for name in sorted(tool_names)},
        "errorClass": {name: error_class[name] for name in ERROR_CLASSES},
        "retries": retries,
        "tokens": {key: totals[key] for key in
                   ("tokens_in", "tokens_out", "cache_read", "reasoning_tokens")},
        "time": {"durationMs": totals["duration_ms"], "ttftMs": totals["ttft_ms"]},
        "money": {"rub": round(totals["cost_rub"], 6),
                  "kinds": {kind: cost_kinds[kind] for kind in sorted(cost_kinds)}},
    }


def _num(value):
    """A number as a number, anything else (a bool, a string, None) as zero."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return 0


def _rate(part, whole):
    """`part/whole` as a percentage rounded to four places, or None without a whole."""
    if not whole:
        return None
    return round(100.0 * part / whole, 4)


def _inventory(inventory_files):
    """Paths with `sha256` for each file, never its contents, sorted by path.

    `inventory_files` is a sequence of `(label, path, base)` triples or
    `(label, path)` pairs; `base` makes the stored path relative so two runs
    from two checkouts agree. A file that cannot be read is listed with no hash
    and `missing: true` - an absent file is a fact, not an exception.
    """
    rows = []
    for entry in inventory_files:
        label, path, base = _triple(entry)
        relative = _relative(path, base)
        rows.append({
            "kind": label,
            "path": relative,
            "sha256": _sha256(path),
            "missing": not (path and os.path.isfile(path)),
        })
    rows.sort(key=lambda row: (str(row["kind"] or ""), str(row["path"] or "")))
    return rows


def _triple(entry):
    """`(label, path, base)` of one inventory entry, tolerating a two-tuple."""
    if len(entry) == 3:
        return entry[0], entry[1], entry[2]
    return entry[0], entry[1], None


def _relative(path, base):
    """The path as given, or relative to `base` (see `_repo_name` for why)."""
    if not path or not base:
        return path
    try:
        return os.path.relpath(path, base).replace(os.sep, "/")
    except ValueError:
        return path


def _sha256(path):
    """The hex `sha256` of a file, or None when it cannot be read."""
    if not path:
        return None
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, TypeError):
        return None


def _history(history):
    """The registry rows: what was already tried, by status and date."""
    rows = []
    for row in history:
        if not isinstance(row, dict):
            continue
        rows.append({
            "id": row.get("id"),
            "status": row.get("status"),
            "metric": row.get("metric"),
            "text": row.get("text"),
            "adopted": row.get("adopted") or row.get("adopted_at") or row.get("since"),
            "reverted": row.get("reverted") or row.get("reverted_at"),
            "verdict": row.get("verdict"),
        })
    rows.sort(key=lambda row: (str(row["id"]), str(row["status"])))
    return rows


def _log_counts(log_report):
    """The non-zero per-class error counts of a `logs` report."""
    counts = _log_data(log_report).get("counts") or {}
    return {name: int(counts.get(name) or 0) for name in ERROR_CLASSES
            if counts.get(name)}


def _log_data(log_report):
    """The report's data block: a `SourceResult`, its dict form, or the bare report."""
    data = getattr(log_report, "data", None)
    if isinstance(data, dict):
        return data
    if not isinstance(log_report, dict):
        return {}
    if isinstance(log_report.get("data"), dict):
        return log_report["data"]
    return log_report


def _log_retries(log_report):
    """The log's retry counts folded per level.

    The log names the provider level (a retried request); the dispatch and turn
    levels come from the spans. A `retries` block the caller already split per
    level wins; a plain count lands on `provider`, the level the log speaks to.
    """
    retries = _log_data(log_report).get("retries")
    if isinstance(retries, dict):
        return {level: int(retries.get(level) or 0) for level in RETRY_LEVELS}
    return {"provider": int(retries or 0)}


__all__ = ["BUDGET_TOKENS", "PARTS", "RETRY_LEVELS", "build_bundle", "size_of",
           "to_json", "token_estimate"]
