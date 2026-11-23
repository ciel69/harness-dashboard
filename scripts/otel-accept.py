#!/usr/bin/env python3
"""otel-accept.py - the acceptance harness for the OTel stack (`otel-metrics` task 5).

The stack is four containers (`ops/otel/compose.yaml`): the collector on :4318, Prometheus
on :9090, Tempo on :3200, Grafana on :3000. Every claim this harness checks is read from
those three stores or from the committed data files - nothing is restated in code:

* `ops/otel/predicates.json` says what an "LLM span" and a "tool span" are and which
  attributes carry tokens, model, provider, session, cost and tool outcome. The harness
  reads them and reports what is missing; it never spells `llm.token_count.*` itself.
* `ops/otel/dispatch-span.template.json` is the only body shape of a dispatch span, both
  for Orca and for `--root-span` here, so the two cannot drift.
* `ops/otel/link-kinds.json` is the proven `{runtime: nested|attribute|alone}` map.
* `docs/telemetry-plane.md` section 4 is the capability matrix: every `-` cell there is a
  series the stack must NOT have.

Modes (exactly these; exit codes are the contract - 0 pass, 1 a failed assertion,
2 unavailable - a store down or auth missing):

  --session <id> --runtime <rt>   tokens by type, cost, TTFT, durations, tool success,
                                  retry count, `link_kind`, the redaction, the `-` matrix
                                  cells, `lost-dispatch-span`, and the id disjointness
  --dispatch <id> --runtime <rt>  the same, with the session id looked up in Tempo
  --claim nested|attribute|alone  the R4.4 predicate for the *claimed* link of a runtime
  --root-span --runtime <rt>      one POST of a task's root span via the Orca template;
                                  prints the `traceparent` and waits for it in Tempo
  --panel <uid>                   the dashboard's own queries, run through Grafana
  --print-matrix                  the matrix as measured: runtime x field -> source|missing
  --reconcile                     stub: exit 2 until task 10

Stdlib only. Nothing here writes to a store; the only write is one span POST in
`--root-span`, which is that mode's whole purpose.

    py -3 scripts/otel-accept.py --runtime opencode --session ses_...
    py -3 scripts/otel-accept.py --runtime opencode --print-matrix
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OTEL_DIR = ROOT / "ops" / "otel"
DASHBOARDS = ROOT / "ops" / "grafana" / "dashboards"
PREDICATES = OTEL_DIR / "predicates.json"
TEMPLATE = OTEL_DIR / "dispatch-span.template.json"
LINK_KINDS = OTEL_DIR / "link-kinds.json"
MATRIX_DOC = ROOT / "docs" / "telemetry-plane.md"
COLLECTOR_CONFIG = OTEL_DIR / "otelcol.yaml"

PROM = "http://127.0.0.1:9090"
TEMPO = "http://127.0.0.1:3200"
GRAFANA = "http://127.0.0.1:3000"
COLLECTOR = "http://127.0.0.1:4318"

# The producer's metric names are part of its contract, not of the predicates: Prometheus
# joins `claude_code.` + `token.usage` + the `tokens` unit + `_total` on a monotonic sum
# (measured; docs/otel-stack.md "Имена, которые плагин реально шлёт"). One constant each.
TOKEN_SERIES = "claude_code_token_usage_tokens_total"
MESSAGE_SERIES = "claude_code_message_count_total"
COST_SERIES = "claude_code_cost_usage_USD_total"
TOOL_SERIES = "claude_code_tool_duration_milliseconds_count"
SESSION_SERIES = "claude_code_session_duration_milliseconds_count"
RETRY_SERIES = "claude_code_retry_count_total"

# The five token types the producer sends, and the two it does not send when the runtime
# asks it to combine reasoning into the completion count.
TOKEN_TYPES = ["input", "output", "cacheRead", "cacheCreation", "reasoning"]

DISPATCH_OPERATION = "invoke_agent"
# The resource attribute only Orca's dispatch span carries: `service.name` from
# dispatch-span.template.json. A probe span can share the operation, never this tag.
DISPATCH_SERVICE = "orca-orch"
LINK_KIND_VALUES = ("nested", "attribute", "alone")

# The matrix rows of docs/telemetry-plane.md section 4, in the order the doc prints them.
MATRIX_FIELDS = ["envelope", "turns", "ttft", "tokens_in_out", "cache", "reasoning",
                 "cost_rub", "credits", "tools", "tool_duration", "tool_error",
                 "interventions", "subagents", "finish_reason", "idle_outcome", "skills"]

# What proves each row per runtime, without querying anything (`--print-matrix`). `None`
# is the doc's `-` and the value is the surface that would carry it; a `DD:` prefix marks
# a cell that is dashboard-derived (the transcript or ledger, not the producer's series).
MATRIX: dict[str, dict[str, str | None]] = {
    "opencode": {
        "envelope": "resource:harness.dispatch_id / harness.task_key",
        "turns": "metric:" + MESSAGE_SERIES,
        "ttft": None,
        "tokens_in_out": "metric:" + TOKEN_SERIES + "{type=input|output}",
        "cache": "metric:" + TOKEN_SERIES + "{type=cacheRead|cacheCreation}",
        "reasoning": "metric:" + TOKEN_SERIES + "{type=reasoning}",
        "cost_rub": None,  # DD: the plugin's series is USD; rubles come from the ledger
        "credits": None,
        "tools": "span:" + DISPATCH_OPERATION,
        "tool_duration": "metric:" + TOOL_SERIES,
        "tool_error": "metric:" + TOOL_SERIES + "{success=false}",
        "interventions": "DD:transcript:session_inbox/permission",
        "subagents": "DD:transcript:session.parent_id",
        "finish_reason": "DD:span:finish_reason",
        "idle_outcome": "DD:transcript:session_v2.idle_outcome",
        "skills": "DD:transcript:skill (no producer: 8 of 400 dispatches, P4)",
    },
    "kiro": {
        "envelope": "resource:harness.dispatch_id / harness.task_key",
        "turns": "transcript:turn_start",
        "ttft": "estimated:turn_start->assistant",
        "tokens_in_out": None,
        "cache": None,
        "reasoning": None,
        "cost_rub": "DD:ledger:cost_rub",
        "credits": "transcript:usage_summary (final value, not the sum)",
        "tools": "transcript:tool_call/tool_result",
        "tool_duration": "transcript:tool_result.durationMs",
        "tool_error": "transcript:tool_result.success=false",
        "interventions": "transcript:pending_interaction",
        "subagents": "transcript:sub_agent_start",
        "finish_reason": "transcript:turn_end.stopReason",
        "idle_outcome": "transcript:turn_end.stopReason",
        "skills": None,
    },
    "claude": {
        "envelope": "resource:harness.dispatch_id / harness.task_key",
        "turns": "transcript:assistant",
        "ttft": "estimated:api-request->assistant",
        "tokens_in_out": "transcript:usage.*",
        "cache": "transcript:usage.cache_*",
        "reasoning": "transcript:thinking_tokens",
        "cost_rub": "DD:ledger:cost_rub",
        "credits": None,
        "tools": "transcript:content[].tool_use",
        "tool_duration": None,
        "tool_error": "transcript:tool_result.is_error (partial)",
        "interventions": "transcript:queue-operation/permission-mode (partial)",
        "subagents": "transcript:isSidechain",
        "finish_reason": "transcript:stop_reason",
        "idle_outcome": None,
        "skills": None,
    },
    "codex": {
        "envelope": "resource:harness.dispatch_id / harness.task_key",
        "turns": "transcript:token_count",
        "ttft": "transcript:time_to_first_token_ms",
        "tokens_in_out": "transcript:token_count.info",
        "cache": "transcript:token_count.info.cached",
        "reasoning": "transcript:token_count.info.reasoning",
        "cost_rub": "DD:ledger:cost_rub",
        "credits": None,
        "tools": "transcript:custom_tool_call",
        "tool_duration": None,
        "tool_error": "transcript:task_complete.error (partial)",
        "interventions": "transcript:approvals (partial)",
        "subagents": None,
        "finish_reason": "transcript:task_complete.error",
        "idle_outcome": None,
        "skills": None,
    },
    "hermes": {field: None for field in MATRIX_FIELDS},
}

# The `-` cells that must have NO series, as a label set each. A cell absent from this map
# is proven by the absence of the series that would carry it (see `negative_cells`), except
# `cost_rub`, which `cost_rub_of` checks for every runtime: the row is "стоимость в рублях"
# and the producers export USD, so a `currency="RUB"` on a cost series is a failed cell.
NEGATIVE_CELLS: dict[str, list[tuple[str, str]]] = {
    "opencode": [
        ("ttft", "a TTFT series (predicates.json carries ttft_ms = null)"),
        ("credits", "a credits series (opencode bills tokens, not credits)"),
    ],
    "kiro": [
        ("tokens_in_out", "a token series (Kiro reports credits only)"),
        ("cache", "a cache series"),
        ("reasoning", "a reasoning series"),
        ("cost_rub", "a ruble cost series: Kiro's rubles live in the ledger"),
        ("skills", "a skill series"),
    ],
    "claude": [
        ("cost_rub", "a ruble cost series: Claude reports USD usage only"),
        ("credits", "a credits series"),
        ("tool_duration", "a tool duration series"),
        ("idle_outcome", "an idle-outcome series"),
        ("skills", "a skill series"),
    ],
    "codex": [
        ("cost_rub", "a ruble cost series"),
        ("credits", "a credits series"),
        ("tool_duration", "a tool duration series"),
        ("subagents", "a subagent series"),
        ("idle_outcome", "an idle-outcome series"),
        ("skills", "a skill series"),
    ],
}


class Unavailable(Exception):
    """A store is down or auth is missing: exit 2."""


class Failed(Exception):
    """An assertion did not hold: exit 1."""


# ------------------------------------------------------------------------------- io


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Unavailable("missing data file: %s" % path)
    except json.JSONDecodeError as exc:
        raise Failed("%s is not valid JSON: %s" % (path, exc))


def http(url: str, method: str = "GET", body: bytes | None = None,
         headers: dict[str, str] | None = None, timeout: float = 20.0) -> tuple[int, bytes]:
    """One request. A refused connection is `Unavailable`; an HTTP error is just a code."""
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        host = urllib.parse.urlsplit(url).netloc
        raise Unavailable("%s is not answering: %s" % (host, exc))


def prom_get(path: str, params: dict[str, str] | None = None) -> dict:
    query = ("?" + urllib.parse.urlencode(params)) if params else ""
    code, payload = http(PROM + path + query)
    if code != 200:
        raise Unavailable("Prometheus answered %d for %s" % (code, path))
    return json.loads(payload.decode("utf-8"))


def prom_series(expr: str) -> list[dict]:
    """The current samples of `expr`. A rejected query is a failure, not an empty result."""
    data = prom_get("/api/v1/query", {"query": expr})
    if data.get("status") != "success":
        raise Failed("PromQL rejected: %s -> %s" % (expr, data.get("error")))
    result = data["data"]["result"]
    if result:
        return result
    # Nothing at the evaluation instant. The producer stops repeating a session's point
    # once the runtime goes quiet, and a stale sample only answers a range query, so a
    # single instant is not enough to say "never happened" (measured: a series present at
    # t-1m disappeared from `/query` while all 12 sessions were idle).
    window = prom_get("/api/v1/query", {"query": "last_over_time(%s[30m])" % expr})
    if window.get("status") != "success":
        return []
    return window["data"]["result"]


def prom_value(expr: str) -> float | None:
    result = prom_series(expr)
    return float(result[0]["value"][1]) if result else None


def prom_probe_values(label: str) -> set:
    """Values of `label` carried only by this harness's own synthetic probes.

    Read from the series selector rather than the label index, because the label index cannot be
    filtered: everything with `job="otel-accept-probe"` is test residue, never producer data.
    """
    try:
        data = prom_get('/api/v1/series', {'match[]': '{job="otel-accept-probe"}'})
    except Exception:
        return set()
    return {(row or {}).get(label) for row in (data.get("data") or []) if (row or {}).get(label)}


def prom_label_values(label: str) -> list[str]:
    data = prom_get("/api/v1/label/%s/values" % label)
    if data.get("status") != "success":
        raise Unavailable("Prometheus refused label %s: %s" % (label, data.get("error")))
    return data["data"]


def prom_metric_names() -> list[str]:
    return prom_label_values("__name__")


def tempo_get(path: str) -> dict:
    code, payload = http(TEMPO + path)
    if code != 200:
        raise Unavailable("Tempo answered %d for %s" % (code, path))
    return json.loads(payload.decode("utf-8"))


def tempo_search(traceql: str, limit: int = 20, lookback_s: int = 3600) -> list[dict]:
    """TraceQL over a time window. `start`/`end` are required: Tempo's default window
    is two hours, which hides the only smoke span on a quiet stack."""
    now = int(time.time())
    params = {"q": traceql, "limit": str(limit), "start": str(now - lookback_s), "end": str(now)}
    return tempo_get("/api/search?" + urllib.parse.urlencode(params)).get("traces") or []


def grafana_auth() -> str:
    """Basic auth for Grafana (anonymous access is off, so every call needs it).

    The password lives in `ops/otel/.env` (written by `ops/otel/install.ps1` from
    `~/.config/opencode/secrets/grafana.key`). `.env` is gitignored and absent on a fresh
    worktree, so the key file is the fallback - a missing password is `Unavailable`
    (exit 2), never a failed assertion: the stack cannot be judged without it.
    """
    user = "admin"
    password = ""
    env_file = OTEL_DIR / ".env"
    if env_file.exists():
        values: dict[str, str] = {}
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
        user = values.get("GF_SECURITY_ADMIN_USER") or user
        password = values.get("GF_SECURITY_ADMIN_PASSWORD") or ""
    if not password:
        key_file = Path(os.path.expanduser(os.environ.get("USERPROFILE", "~"))) \
            / ".config" / "opencode" / "secrets" / "grafana.key"
        if key_file.exists():
            password = key_file.read_text(encoding="utf-8-sig").strip()
    if not password:
        raise Unavailable("no Grafana password: neither ops/otel/.env nor "
                          "~/.config/opencode/secrets/grafana.key has one")
    return "Basic " + base64.b64encode(("%s:%s" % (user, password)).encode()).decode()


def predicates() -> dict:
    return load_json(PREDICATES)


def tool_carries() -> dict:
    return predicates()["tool_span"].get("carries") or {}


# ----------------------------------------------------------------------- predicates


def link_kind_of(runtime: str) -> str:
    """R4.7: the value comes only from link-kinds.json; an unlisted runtime is `alone`."""
    data = load_json(LINK_KINDS)
    value = data.get(runtime) if isinstance(data, dict) else None
    return value if value in LINK_KIND_VALUES else "alone"


def redaction_patterns() -> list[re.Pattern]:
    """Every `delete_matching_keys` regex in the collector config, compiled."""
    if not COLLECTOR_CONFIG.exists():
        raise Unavailable("missing %s" % COLLECTOR_CONFIG)
    patterns = []
    for line in COLLECTOR_CONFIG.read_text(encoding="utf-8").splitlines():
        if "delete_matching_keys" not in line:
            continue
        match = re.search(r'delete_matching_keys\(attributes,\s*"(.+?)"\)', line)
        if match:
            patterns.append(re.compile(match.group(1).replace("\\\\", "\\")))
    return patterns


def attrs_of(node: dict) -> dict:
    """OTLP/JSON attributes (or a whole `span`) flattened to `key -> value`."""
    out = {}
    for attr in node.get("attributes") or []:
        value = attr.get("value") or {}
        for kind in ("stringValue", "intValue", "boolValue", "doubleValue"):
            if kind in value:
                out[attr.get("key")] = value[kind]
                break
    return out


def spans_of(detail: dict) -> list[dict]:
    """Every span of a Tempo trace: the span's own attributes, plus its resource tags
    under `resource`, which is where the dispatch span keeps its identity."""
    out = []
    for batch in detail.get("batches") or detail.get("resourceSpans") or []:
        resource = attrs_of(batch.get("resource") or {})
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                merged = dict(span)
                merged["attributes"] = list(span.get("attributes") or [])
                merged["resource"] = resource
                out.append(merged)
    return out


def span_attrs(span: dict) -> dict:
    return attrs_of(span)


def is_dispatch_span(span: dict) -> bool:
    return span_attrs(span).get("gen_ai.operation.name") == DISPATCH_OPERATION


def trace_detail(trace_id: str) -> dict:
    return tempo_get("/api/traces/" + trace_id)


def dispatch_spans(lookback_s: int = 86400 * 7) -> list[tuple[str, dict]]:
    """Orca's dispatch spans: `{ service.name = "orca-orch" }`, the one thing only Orca's
    template sets. `gen_ai.operation.name = invoke_agent` alone is not enough - a probe
    span from another producer uses the same operation (measured on this stack)."""
    out = []
    for trace in tempo_search('{ resource.service.name = "%s" }' % DISPATCH_SERVICE,
                              limit=200, lookback_s=lookback_s):
        for span in spans_of(trace_detail(trace["traceID"])):
            if is_dispatch_span(span):
                out.append((trace["traceID"], span))
    return out


def child_session_of(trace_id: str) -> set[str]:
    """The session ids of a dispatch trace's children: what `nested` would nest under it."""
    session_attr = predicates()["session_attr"]
    found = set()
    for span in spans_of(trace_detail(trace_id)):
        if is_dispatch_span(span):
            continue
        value = span_attrs(span).get(session_attr)
        if value:
            found.add(value)
    return found


# --------------------------------------------------------------------------- checks


def check_session(runtime: str, session_id: str, verbose: bool = False,
                  lookups: dict | None = None) -> list[str]:
    """Every value predicate of `--session`. Each block either appends a report line or
    raises `Failed`; nothing is skipped silently.

    `lookups` is the dispatch half of the check (an expensive Tempo read), so a caller can
    judge the per-store values on their own; it defaults to the real one.
    """
    lines: list[str] = []
    preds = predicates()
    llm_carries = preds["llm_span"].get("carries") or {}
    kind = link_kind_of(runtime)
    lines.append("SESSION %s  runtime=%s  link_kind=%s" % (session_id, runtime, kind))

    # 1. Tokens by type: five types are the producer's contract.
    token_series = prom_series('%s{session_id="%s"}' % (TOKEN_SERIES, session_id))
    types = {s["metric"].get("type"): float(s["value"][1]) for s in token_series}
    missing = [t for t in TOKEN_TYPES if t not in types]
    if missing:
        raise Failed("token types missing for %s: %s (has %s)"
                     % (session_id, ", ".join(missing), ", ".join(sorted(types)) or "none"))
    lines.append("TOKENS " + " ".join("%s=%d" % (t, types[t]) for t in TOKEN_TYPES))
    _check_token_attribute_names(preds["llm_span"], lines)

    # 2. Cost: the series exists for the session; the unit is USD by the series name and
    #    is never summed with rubles (docs/otel-stack.md).
    cost_series = prom_series('%s{session_id="%s"}' % (COST_SERIES, session_id))
    if not cost_series:
        raise Failed("no cost series %s for %s" % (COST_SERIES, session_id))
    currency = cost_series[0]["metric"].get("currency") or "none"
    lines.append("COST %.6f currency=%s unit=USD (series name)" % (
        float(cost_series[0]["value"][1]), currency))
    if currency not in ("unknown", "USD"):
        raise Failed("cost series for %s carries currency=%s, contradicting its USD name"
                     % (session_id, currency))

    # 3. Durations: the session histogram exists for this session.
    session_hist = prom_series('%s{session_id="%s"}' % (SESSION_SERIES, session_id))
    if not session_hist:
        raise Failed("no session duration series for %s" % session_id)
    lines.append("DURATION occurrences=%d" % float(session_hist[0]["value"][1]))

    # 4. TTFT: the predicate says the producer emits none; a series would contradict it.
    ttft_key = llm_carries.get("ttft_ms")
    if ttft_key is None:
        named = [n for n in prom_metric_names() if "ttft" in n.lower()]
        if named:
            raise Failed("predicates.json says there is no TTFT, a TTFT series exists: %s"
                         % ", ".join(named))
        lines.append("TTFT absent, as predicates.json declares (ttft_ms = null)")
    else:
        ttft_series = prom_series('%s{session_id="%s"}' % (ttft_key, session_id))
        if not ttft_series:
            raise Failed("predicates.json declares TTFT %s, no series for %s" % (ttft_key, session_id))
        lines.append("TTFT %s" % ttft_series[0]["value"][1])

    # 5. Tool success: the outcome label the predicate names. Prometheus strips the `tool.`
    #    prefix off a metric datapoint attribute and keeps `success` (measured), so the
    #    predicate spelling is tried, then its suffix, then the flattened form.
    lines.append(_check_tool_outcomes(session_id))

    # 6. Retries: the counter is registered and the series may legitimately be absent
    #    (no retry happened). Reported as a number, never as an absence.
    retry = prom_value('%s{session_id="%s"}' % (RETRY_SERIES, session_id))
    lines.append("RETRY %s" % ("%g" % retry if retry is not None else "0 (no series: no retry)"))

    # 7. `link_kind` per R4.4: the recorded value, and the container it would imply.
    if kind != "alone" and not dispatch_spans():
        lines.append("WARN link_kinds says %s for %s, but no dispatch span is in Tempo yet"
                     % (kind, runtime))

    # 8. Redaction: no prompt or response key may survive the collector.
    redacted = redaction_patterns()
    for key in ("gen_ai.prompt", "gen_ai.completion", "tool.parameters", "tool.result",
                "llm.input_messages.0.content", "content", "text"):
        if not any(p.search(key) for p in redacted):
            raise Failed("no redact pattern deletes %s" % key)
    lines.append("REDACT covers prompt, completion, tool.parameters and the message sub-keys")

    # 9. The matrix cells marked `-` must carry no series at all.
    for cell, note in negative_cells(runtime, session_id):
        lines.append("NO_SERIES %s: %s" % (cell, note))
    lines.append(cost_rub_of(session_id))

    # 10. Dispatch invariants: a lost dispatch span, and the two id families.
    dispatch_check = lookups or check_dispatch_invariants
    lines.extend(dispatch_check(runtime, session_id, verbose))
    return lines


def _check_token_attribute_names(llm_span: dict, lines: list[str]) -> None:
    """The token attribute names the predicates declare must be the measured ones."""
    names = (llm_span.get("carries") or {}).get("tokens") or []
    if not names:
        raise Failed("predicates.json declares no token attributes")
    for needed in ("llm.token_count.prompt", "llm.token_count.completion"):
        if needed not in names:
            raise Failed("predicates.json does not list %s among its token attributes" % needed)
    lines.append("TOKEN_ATTRS %d names, prompt/completion present" % len(names))


def _check_tool_outcomes(session_id: str) -> str:
    rows = prom_series('%s{session_id="%s"}' % (TOOL_SERIES, session_id))
    if not rows:
        raise Failed("no tool calls recorded for %s (%s)" % (session_id, TOOL_SERIES))
    declared = tool_carries().get("success") or "success"
    candidates = [declared]
    if "." in declared:
        candidates.append(declared.rsplit(".", 1)[1])
    candidates.append(re.sub(r"[^0-9A-Za-z_]", "_", declared))
    outcomes: dict[str, int] = {}
    for row in rows:
        found = next((row["metric"][k] for k in candidates if k in row["metric"]), None)
        if found is None:
            raise Failed("a tool row carries none of the labels %s" % ", ".join(candidates))
        outcomes[found] = outcomes.get(found, 0) + 1
    return "TOOLS " + " ".join("%s=%d" % (k, v) for k, v in sorted(outcomes.items()))


def negative_cells(runtime: str, session_id: str | None = None) -> list[tuple[str, str]]:
    """The `-` cells of the matrix: each must carry no series, whatever its source."""
    cells = NEGATIVE_CELLS.get(runtime, [])
    names = prom_metric_names()
    if any(cell == "ttft" for cell, _ in cells) and [n for n in names if "ttft" in n.lower()]:
        raise Failed("matrix cell ttft is `-`, but a TTFT series exists")
    if any(cell == "skills" for cell, _ in cells) and \
            [n for n in names if "skill" in n.lower() and "claude_code" in n.lower()]:
        raise Failed("matrix cell skills is `-`, but a skill series exists")
    series_with_session = [n for n in names
                           if session_id and "claude_code" in n
                           and prom_series('%s{session_id="%s"}' % (n, session_id))]
    for cell, _ in cells:
        if cell in ("tokens_in_out", "cache", "reasoning"):
            carried = [n for n in series_with_session if n.startswith("claude_code_token")
                       or n.startswith("claude_code_cache")]
            if carried:
                raise Failed("matrix cell %s is `-` for %s, but %s exists"
                             % (cell, runtime, carried[0]))
        elif cell == "credits":
            carried = [n for n in series_with_session if "credit" in n.lower()]
            if carried:
                raise Failed("matrix cell credits is `-` for %s, but %s exists"
                             % (runtime, carried[0]))
        elif cell == "cost_rub":
            # The row is "стоимость в рублях": a cost series labelled RUB would prove it.
            carried = [n for n in series_with_session
                       if "cost" in n.lower() and any(
                           row["metric"].get("currency") == "RUB"
                           for row in prom_series('%s{session_id="%s"}' % (n, session_id)))]
            if carried:
                raise Failed("matrix cell cost_rub is `-` for %s, but %s carries currency=RUB"
                             % (runtime, carried[0]))
        elif cell == "tool_duration":
            if [n for n in series_with_session if "tool_duration" in n]:
                raise Failed("matrix cell tool_duration is `-` for %s, but a tool duration "
                             "series carries the session" % runtime)
        elif cell == "subagents":
            if [n for n in series_with_session if "subagent" in n.lower()]:
                raise Failed("matrix cell subagents is `-` for %s, but a subagent series exists"
                             % runtime)
        elif cell == "idle_outcome":
            if [n for n in series_with_session if "idle" in n.lower()]:
                raise Failed("matrix cell idle_outcome is `-` for %s, but an idle series exists"
                             % runtime)
    return cells


def cost_rub_of(session_id: str) -> str:
    """The `стоимость в рублях` cell for every runtime: no cost series may say RUB.

    The producers bill in USD (`claude_code_cost_usage_USD_total`) and the ledger holds the
    ruble truth, so a RUB-labelled cost series would mean the two are being mixed - the
    exact mistake `money-rules` forbids. The check is runtime-agnostic on purpose: every
    runtime's cell is `-` in that row, only the reason differs.
    """
    for name in prom_metric_names():
        if "cost" not in name.lower():
            continue
        for row in prom_series('%s{session_id="%s"}' % (name, session_id)):
            currency = row["metric"].get("currency")
            if currency == "RUB":
                raise Failed("matrix cell cost_rub is `-`, but %s for %s carries currency=RUB"
                             % (name, session_id))
    return "NO_SERIES cost_rub: no cost series carries currency=RUB for %s" % session_id


def check_dispatch_invariants(runtime: str, session_id: str, verbose: bool) -> list[str]:
    """`lost-dispatch-span`, the disjointness of `session_id` / `harness_task_key`, and
    "two dispatches of one task -> at least two session ids".

    A dispatch span reaches Tempo only when Orca's POST succeeded: `spanStatus != sent`
    leaves no span at all, so the missing `harness.exit_code` is the observable defect
    here. The two-dispatch rule is only asserted where evidence can prove it (`nested`
    links, or a session attribute on the dispatch span); while `link-kinds.json` is `{}`
    the count of dispatch spans is reported instead of an invented pairing.
    """
    lines: list[str] = []
    task_attr = predicates()["task_attr"]
    session_attr = predicates()["session_attr"]
    spans = dispatch_spans()
    if not spans:
        lines.append("DISPATCH_SPANS none in Tempo: every dispatch of this stack lost its span")
        return lines
    dispatch_count = len(spans)

    lost: list[str] = []
    by_task: dict[str, set[str]] = {}
    for trace_id, span in spans:
        attrs = span_attrs(span)
        resource = span.get("resource") or {}
        task_key = resource.get(task_attr) or attrs.get(task_attr) or ""
        if "harness.exit_code" not in attrs:
            lost.append("trace %s (task %s) has no harness.exit_code"
                        % (trace_id, task_key or "?"))
            continue
        joined = resource.get(session_attr) or attrs.get(session_attr)
        children = child_session_of(trace_id)
        if joined:
            by_task.setdefault(task_key, set()).add(joined)
        if children:
            by_task.setdefault(task_key, set()).update(children)
    if lost:
        raise Failed("lost-dispatch-span: " + "; ".join(lost[:5]))
    lines.append("DISPATCH_SPANS %d, each with harness.exit_code" % dispatch_count)

    # Disjointness: no value may be both a session id and a task key.
    # The negative test in this same file injects a synthetic series whose `session_id` deliberately
    # equals a task key; it carries `job="otel-accept-probe"` and must not count as a real collision,
    # or the positive assertion fails on the harness's own residue (measured: that is exactly what
    # happened on 23 Nov, and the probe was left in the live store).
    session_values = set(prom_label_values("session_id")) - prom_probe_values("session_id")
    task_values = set(prom_label_values("harness_task_key")) - prom_probe_values("harness_task_key")
    shared = session_values & task_values
    if shared:
        raise Failed("session_id and harness_task_key share values: %s" % sorted(shared)[:5])
    lines.append("DISJOINT session_ids=%d task_keys=%d shared=0"
                 % (len(session_values), len(task_values)))

    doubled = {k: v for k, v in by_task.items() if len(v) >= 2}
    if doubled:
        lines.append("TWO_DISPATCHES " + ", ".join(
            "%s -> %d session ids" % (k, len(v)) for k, v in sorted(doubled.items())))
    else:
        dispatch_per_task: dict[str, int] = {}
        for _, span in spans:
            resource = span.get("resource") or {}
            key = resource.get(task_attr) or ""
            dispatch_per_task[key] = dispatch_per_task.get(key, 0) + 1
        repeated = {k: v for k, v in dispatch_per_task.items() if v >= 2}
        lines.append("TWO_DISPATCHES assertable for %d task(s) (%d repeated); none carries two "
                     "session ids yet, so the rule is reported, not asserted"
                     % (len(by_task), len(repeated)))
    if verbose:
        lines.append("LINKED " + ", ".join("%s=%d" % (k, len(v)) for k, v in sorted(by_task.items())))
    return lines


# ---------------------------------------------------------------------------- claim


def check_claim(runtime: str, claimed: str) -> list[str]:
    """R4.4: `nested`/`attribute` is a claim about a container span. `alone` is the
    default and is proven by the absence of a container. The other two fail for every
    runtime whose `link-kinds.json` entry says otherwise, naming the cell - which is what
    task 6 needs while that file is still `{}`.
    """
    if claimed not in LINK_KIND_VALUES:
        raise Failed("unknown claim %s (one of %s)" % (claimed, "|".join(LINK_KIND_VALUES)))
    actual = link_kind_of(runtime)
    lines = ["CLAIM %s runtime=%s recorded=%s" % (claimed, runtime, actual)]
    containers = [trace_id for trace_id, _ in dispatch_spans()]
    if claimed == "alone":
        if actual != "alone":
            raise Failed("cell runtime=%s field=link_kind: the claim `alone` contradicts "
                         "link-kinds.json, which records `%s`" % (runtime, actual))
        lines.append("ALONE holds: link-kinds.json records alone (%d dispatch spans in Tempo)"
                     % len(containers))
        return lines
    if actual != claimed:
        raise Failed("cell runtime=%s field=link_kind claim=%s: link-kinds.json records `%s`, "
                     "so the claim has no evidence" % (runtime, claimed, actual))
    if claimed == "nested":
        nested = [t for t in containers if child_session_of(t)]
        if not nested:
            raise Failed("cell runtime=%s field=link_kind claim=nested: no child span carries "
                         "a session id under any dispatch span" % runtime)
        lines.append("NESTED holds: %d dispatch span(s) have a child naming its session"
                     % len(nested))
    else:
        # `attribute`: the dispatch span itself names the session it joined.
        session_attr = predicates()["session_attr"]
        joined = []
        for trace_id, span in dispatch_spans():
            resource = span.get("resource") or {}
            if resource.get(session_attr) or span_attrs(span).get(session_attr):
                joined.append(trace_id)
        if not joined:
            raise Failed("cell runtime=%s field=link_kind claim=attribute: no dispatch span "
                         "carries %s" % (runtime, session_attr))
        lines.append("ATTRIBUTE holds: %d dispatch span(s) carry %s" % (len(joined), session_attr))
    return lines


# ------------------------------------------------------------------- root span


def check_root_span(runtime: str) -> list[str]:
    """One POST through `dispatch-span.template.json`, then wait for it in Tempo."""
    if not TEMPLATE.exists():
        raise Unavailable("missing %s" % TEMPLATE)
    template = TEMPLATE.read_text(encoding="utf-8")
    task_key = os.environ.get("OTEL_ACCEPT_TASK_KEY") or discover_task_key()
    agent = os.environ.get("OTEL_ACCEPT_AGENT", "backend")
    model = os.environ.get("OTEL_ACCEPT_MODEL", "")
    repo = os.environ.get("OTEL_ACCEPT_REPO") or ROOT.name
    dispatch_id = "otel-accept-" + "%08x" % random.getrandbits(32)
    trace_id = "%032x" % random.getrandbits(128)
    span_id = "%016x" % random.getrandbits(64)
    now_ns = int(time.time() * 1_000_000_000)
    values = {
        "trace_id": trace_id, "span_id": span_id, "parent_span_id": "",
        "span_name": "%s:%s:%s" % (runtime, agent, task_key),
        "runtime": runtime, "task_key": task_key, "dispatch_id": dispatch_id, "agent": agent,
        "repo": repo, "start_ns": str(now_ns), "end_ns": str(now_ns + 1_000_000),
        "exit_code": "0", "duration_ms": "1", "link_kind": link_kind_of(runtime),
        "provider_name": model.split("/")[0] if "/" in model else "", "model": model,
    }
    body = substitute(template, values)
    code, payload = http(COLLECTOR + "/v1/traces", method="POST", body=body.encode("utf-8"),
                         headers={"Content-Type": "application/json"})
    if code < 200 or code >= 300:
        raise Unavailable("collector answered %d: %s" % (code, payload[:200].decode("utf-8", "replace")))
    traceparent = "00-%s-%s-01" % (trace_id, span_id)
    print(traceparent)
    deadline = time.time() + 60
    while time.time() < deadline:
        for trace in tempo_search('{ resource.service.name = "%s" }' % DISPATCH_SERVICE,
                                  limit=50, lookback_s=3600):
            if trace["traceID"] == trace_id:
                print("FOUND trace %s in Tempo" % trace_id)
                return ["root span %s reached Tempo" % trace_id]
        time.sleep(3)
    raise Failed("root span %s not in Tempo within 60 s" % trace_id)


def discover_task_key() -> str:
    """`<repo>/<branch>`: the branch name is the task key Orca dispatches under, and the
    repository is the checkout's own directory without its worktree suffix."""
    try:
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unavailable("cannot read the branch: %s" % exc)
    if branch.returncode != 0:
        raise Unavailable("not a git checkout: set OTEL_ACCEPT_TASK_KEY")
    return "%s/%s" % (os.environ.get("OTEL_ACCEPT_REPO") or repo_of(ROOT), branch.stdout.strip())


def repo_of(path: Path) -> str:
    """The repository name behind a worktree: `harness-dashboard-otel-5` -> `harness-dashboard`.

    Worktrees are named `<repo>-<task>`, so the suffix after the last dash is the task. A
    checkout that is not a worktree keeps its own name.
    """
    name = path.name
    parent = path.parent
    if parent.name and name.startswith(parent.name.split("-")[0]) and name.count("-") > 1:
        return "-".join(name.split("-")[:-1])
    return name


def substitute(template: str, values: dict[str, str]) -> str:
    """Substitute placeholders the way `Send-DispatchSpan` does: values in, optional lines out.

    Line endings are read from the template itself (it may be CRLF or LF), because a drop
    rule written against the wrong ending silently keeps the line - and OTLP then sees
    `parentSpanId: ""` instead of no parent at all.
    """
    body = template
    end = "\r\n" if "\r\n" in template else "\n"
    provider_entry = '{ "key": "gen_ai.provider.name", "value": { "stringValue": "{{provider_name}}" } },'
    model_entry = '{ "key": "gen_ai.request.model", "value": { "stringValue": "{{model}}" } },'
    if not values.get("provider_name"):
        body = body.replace(provider_entry + end, "")
    if not values.get("model"):
        body = body.replace(model_entry + end, "")
    for key, value in values.items():
        body = body.replace("{{" + key + "}}", json.dumps(value, ensure_ascii=False)[1:-1])
    if values.get("parent_span_id"):
        return body
    parent_line = '              "parentSpanId": "",' + end
    return body.replace(parent_line, "")


# ---------------------------------------------------------------------------- panel


def substitute_variables(expr: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """Only the dashboard's own variables. `$__range`/`$__rate_interval` stay untouched:
    Grafana expands those itself, and a substituted magic value would change the query."""
    missing: list[str] = []

    def repl(match: re.Match) -> str:
        name = match.group(1)
        if name.startswith("__"):
            return match.group(0)
        if name in values:
            return values[name]
        missing.append(name)
        return match.group(0)

    return re.sub(r"\$(\w+)", repl, expr), missing


def dashboard_of(uid: str) -> dict:
    """The dashboard whose `uid` field is `uid`: the export script names the file after the
    dashboard's title (`tokens-by-type.json`), so the filename is not the uid."""
    for path in sorted(DASHBOARDS.glob("*.json")):
        try:
            dash = load_json(path)
        except (Unavailable, Failed) as exc:
            print("skipping %s: %s" % (path.name, exc), file=sys.stderr)
            continue
        if dash.get("uid") == uid:
            return dash
    raise Failed("no dashboard with uid %s in ops/grafana/dashboards" % uid)


def check_panel(uid: str, values: dict[str, str]) -> list[str]:
    """The dashboard's queries, run through Grafana's own `/api/ds/query`."""
    auth = grafana_auth()
    dash = dashboard_of(uid)
    queries = [dict(panel=panel.get("title", ""), target=target)
               for panel in dash.get("panels") or []
               for target in panel.get("targets") or [] if target.get("expr")]
    if not queries:
        raise Failed("%s has no queries" % uid)
    now = int(time.time() * 1000)
    lines = ["PANEL %s (%d queries, %d panels)" % (uid, len(queries), len(dash.get("panels") or []))]
    data_frames = 0
    for query in queries:
        target = query["target"]
        expr, missing = substitute_variables(target["expr"], values)
        if missing:
            raise Failed("panel %s uses unset variable(s) %s: %s"
                         % (uid, ", ".join(sorted(set(missing))), target["expr"]))
        datasource = target.get("datasource") or {}
        body = {
            "queries": [{
                "refId": target.get("refId") or "A",
                "expr": expr,
                "instant": True,
                "range": False,
                "datasource": {"type": datasource.get("type", "prometheus"),
                               "uid": datasource.get("uid", "prom")},
            }],
            "from": str(now - 7 * 24 * 3600 * 1000),
            "to": str(now),
        }
        code, payload = http(GRAFANA + "/api/ds/query", method="POST",
                             body=json.dumps(body).encode("utf-8"),
                             headers={"Content-Type": "application/json", "Authorization": auth})
        if code == 401:
            raise Unavailable("Grafana rejected the credentials in ops/otel/.env")
        if code >= 500:
            raise Unavailable("Grafana answered %d for %s" % (code, uid))
        # Grafana reports a dead datasource as 400 with the same JSON shape as a success
        # (`results.A.error` + `errorSource`), so the body is read before the status.
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError:
            parsed = {}
        for ref, result in (parsed.get("results") or {}).items():
            if result.get("error"):
                # A downstream datasource that is down is `Unavailable`, not a failed
                # assertion: Grafana answered, Prometheus did not.
                if result.get("errorSource") == "downstream" or result.get("status") == 502:
                    raise Unavailable("%s %s: datasource is down: %s"
                                      % (uid, ref, result["error"]))
                raise Failed("%s %s: Grafana error %s" % (uid, ref, result["error"]))
        if code != 200:
            raise Failed("Grafana answered %d for %s: %s"
                         % (code, uid, payload[:200].decode("utf-8", "replace")))
        for ref, result in (parsed.get("results") or {}).items():
            count = len(result.get("frames") or [])
            data_frames += count
            lines.append("  %-24s %-2s series=%d  %s" % (query["panel"], ref, count, expr))
    if not data_frames:
        raise Failed("panel %s returned no data for %s" % (uid, values))
    lines.append("PANEL OK")
    return lines


# --------------------------------------------------------------------------- matrix


def print_matrix() -> list[str]:
    """`runtime x field -> source|missing`, without querying anything.

    The table in this file is what the stack should prove; section 4 of the doc is the
    statement of what was *measured* in the transcript era. Where the two disagree the row
    says so (`missing (doc says ...)` / `source: (doc says ...)`), which is how the
    `DD:` corrections the harness found end up in the documentation.
    """
    documented = documented_matrix()
    lines = ["MATRIX runtime x field -> source|missing"]
    for runtime, fields in MATRIX.items():
        for field in MATRIX_FIELDS:
            source = fields.get(field)
            doc_cell = documented.get(runtime, {}).get(field)
            if source is None:
                value = "missing"
                if doc_cell and doc_cell not in ("—", "-"):
                    value += " (doc says %s)" % doc_cell
            else:
                value = "source:" + source
                if doc_cell in ("—", "-"):
                    value += " (doc says —)"
            lines.append("%-9s %-16s %s" % (runtime, field, value))
    return lines


def documented_matrix() -> dict[str, dict[str, str]]:
    """Section 4's table, read back row by row (the first cell names the metric)."""
    if not MATRIX_DOC.exists():
        return {}
    text = MATRIX_DOC.read_text(encoding="utf-8")
    start = text.find("## 4. Матрица")
    if start < 0:
        return {}
    header: list[str] = []
    out: dict[str, dict[str, str]] = {}
    for row in text[start:].splitlines():
        if row.startswith("###"):
            break
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        if cells[0] == "Метрика":
            header = cells[1:]
            continue
        if not header or not set(row.strip()) - set("|- "):
            continue
        key = field_key(cells[0])
        if key == "?":
            continue
        for index, name in enumerate(header):
            runtime = runtime_name(name)
            if runtime and index + 1 < len(cells):
                out.setdefault(runtime, {})[key] = cells[index + 1]
    return out


def runtime_name(header_cell: str) -> str | None:
    low = header_cell.lower()
    for name in ("opencode", "kiro", "claude", "codex"):
        if low.startswith(name):
            return name
    if "hermes" in low or "новый" in low:
        return "hermes"
    return None


def field_key(doc_row: str) -> str:
    low = doc_row.lower()
    for key, needles in (
        ("envelope", ("конверт", "envelope")),
        ("turns", ("ходов", "turns")),
        ("ttft", ("ttft",)),
        ("tokens_in_out", ("токены in/out", "tokens in/out")),
        ("cache", ("cache",)),
        ("reasoning", ("reasoning",)),
        ("cost_rub", ("стоимость в рублях", "cost")),
        ("credits", ("кредиты", "credits")),
        ("tools", ("инструменты", "tools")),
        ("tool_duration", ("длительность инструмента", "tool duration")),
        ("tool_error", ("ошибка инструмента", "tool error")),
        ("interventions", ("вмешательств", "interventions")),
        ("subagents", ("субагент", "subagent")),
        ("finish_reason", ("finish",)),
        ("idle_outcome", ("idle",)),
        ("skills", ("скилл", "skill")),
    ):
        if any(n in low for n in needles):
            return key
    return "?"


# ----------------------------------------------------------------------------- main


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="otel-accept.py",
        description="Acceptance harness for the local OTel stack (otel-metrics task 5). "
                    "Exit 0 pass, 1 a failed assertion, 2 unavailable (store down).")
    parser.add_argument("--session", help="session id to assert against Prometheus and Tempo")
    parser.add_argument("--dispatch", help="dispatch id whose session id is looked up in Tempo")
    parser.add_argument("--runtime", help="runtime name (opencode, kiro, claude, codex, hermes)")
    parser.add_argument("--claim", choices=LINK_KIND_VALUES,
                        help="assert the R4.4 link-kind predicate for the CLAIMED kind")
    parser.add_argument("--root-span", action="store_true",
                        help="POST one dispatch root span through the Orca template, print the "
                             "traceparent and wait for it in Tempo")
    parser.add_argument("--panel", help="dashboard uid: run its queries through Grafana")
    parser.add_argument("--var", action="append", default=[],
                        help="dashboard variable for --panel, key=value (repeatable)")
    parser.add_argument("--print-matrix", action="store_true",
                        help="print runtime x field -> source|missing without querying anything")
    parser.add_argument("--reconcile", action="store_true",
                        help="STUB: exits 2 until task 10 implements reconciliation")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def resolve_session(args) -> str:
    if args.session:
        return args.session
    if not args.dispatch:
        return ""
    for trace_id, span in dispatch_spans():
        resource = span.get("resource") or {}
        if (resource.get("harness.dispatch_id") or span_attrs(span).get("harness.dispatch_id")) \
                == args.dispatch:
            children = child_session_of(trace_id)
            if children:
                return sorted(children)[0]
    raise Failed("dispatch %s has no span in Tempo whose children carry a session id" % args.dispatch)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        if args.reconcile:
            print("reconcile is a stub until task 10: nothing is reconciled yet", file=sys.stderr)
            return 2
        if args.print_matrix:
            for line in print_matrix():
                print(line)
            return 0
        if args.root_span:
            if not args.runtime:
                raise Failed("--root-span needs --runtime")
            for line in check_root_span(args.runtime):
                print(line)
            return 0
        if args.claim:
            if not args.runtime:
                raise Failed("--claim needs --runtime")
            for line in check_claim(args.runtime, args.claim):
                print(line)
            return 0
        if args.panel:
            values = dict(pair.partition("=")[::2] for pair in args.var)
            for line in check_panel(args.panel, values):
                print(line)
            return 0
        if args.session or args.dispatch:
            if not args.runtime:
                raise Failed("--session/--dispatch need --runtime")
            session = resolve_session(args)
            if not session:
                raise Failed("no session id: pass --session")
            for line in check_session(args.runtime, session, args.verbose):
                print(line)
            print("PASS")
            return 0
        print("nothing to do: pick a mode (see --help)", file=sys.stderr)
        return 1
    except Unavailable as exc:
        print("UNAVAILABLE: %s" % exc, file=sys.stderr)
        return 2
    except Failed as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
