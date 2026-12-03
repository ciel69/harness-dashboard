#!/usr/bin/env python3
"""otel-accept.py - the acceptance harness for the OTel stack (`otel-metrics` task 5).

The stack is four containers (`ops/harness/compose.yaml`): the collector on :4318, Prometheus
on :9090, Tempo on :3200, Grafana on :3300 (3000 belongs to another project on this host).
Those are the *published* ports; the addresses this harness dials are `harness/config.py`'s
(`PROMETHEUS_BASE`, `TEMPO_BASE`, `GRAFANA_BASE`, `COLLECTOR_BASE`), built from one port table,
so nothing here spells `127.0.0.1:<port>`. Every claim this harness checks is read from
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
  --reconcile --since <d> --until <d>  tokens and cost against the `money-truth` account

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

# The four addresses are configuration, not literals: `harness/config.py` owns the one port
# table (`STACK_PORTS`, `STACK_PORT_ENV`, `STACK_HOST`) and builds each `*_BASE` from it, so a
# moved port is one variable and no caller restates 9090/3200/3300/4318. `ROOT` is put on
# `sys.path` here because a script run as `py -3 scripts/otel-accept.py` has `scripts/` as
# `sys.path[0]`, not the repository root the `harness` package lives under.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from harness.config import (COLLECTOR_BASE, GRAFANA_BASE,  # noqa: E402
                            PROMETHEUS_BASE, TEMPO_BASE)

PROM = PROMETHEUS_BASE
TEMPO = TEMPO_BASE
# `None` when `HARNESS_GRAFANA_BASE=""`: Grafana is not shipped here, which `--panel` reports
# as "unavailable" (2) - "there is no panel to ask" is not "the panel's queries failed" (1).
GRAFANA = GRAFANA_BASE
COLLECTOR = COLLECTOR_BASE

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

# The redaction contract: keys that must not survive the collector, in any store. The
# regexes in `transform/redact` are the mechanism; this list is what the mechanism is
# judged by, and it is checked against *real* spans and label sets, never against itself.
# Bare `text`/`content` are only violations on a span or a label whose value is body text,
# otherwise a legitimate `text.type` or a log line would be today's only redaction failure;
# `sample_has_body_key` carries that rule.
REDACT_BODY_KEYS = [
    "gen_ai.prompt", "gen_ai.completion", "llm.input_messages", "llm.output_messages",
    "llm.prompt", "llm.completion", "input.value", "output.value", "tool.parameters",
    "content", "text", "prompt", "messages",
]
# The prefix forms R8.2 names separately: `llm.input_messages.0.content` is the prompt.
REDACT_BODY_PREFIXES = ("llm.input_messages.", "llm.output_messages.", "gen_ai.prompt.",
                        "gen_ai.completion.")
# Keys that carry body text only when they are the whole key (a sub-key such as `text.type`
# is a shape, not the text). `content`/`text` also fail when their *value* is long prose.
REDACT_EXACT_KEYS = ("content", "text", "prompt", "messages")
REDACT_VALUE_MIN_CHARS = 80
# The escape hatch the label-set side needs: these labels are names of things, not body text.
REDACT_LABEL_ALLOW = ("type", "status", "state", "job", "unit", "kind", "outcome", "level",
                      "reason", "mode", "agent", "model", "provider")

DISPATCH_OPERATION = "invoke_agent"
# The resource attribute only Orca's dispatch span carries: `service.name` from
# dispatch-span.template.json. A probe span can share the operation, never this tag.
DISPATCH_SERVICE = "orca-orch"
# Every `harness.*` name the harness reads lives in `ops/otel/predicates.json`; these two
# constants are the file's own fallback spellings, used only when the file does not carry the
# key (`attr_of` asks the file first, so nothing here is a second source of truth).
DEFAULT_DISPATCH_ID_ATTR = "harness.dispatch_id"
DEFAULT_EXIT_CODE_ATTR = "harness.exit_code"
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
    """The latest sample per series of `expr`, however long ago it was written.

    An instant query is not enough: the producer repeats a session's cumulative point only
    while that runtime is working, so an idle session's series is *stale* and a bare
    selector returns an empty vector (measured on this stand: 13 sessions, every value
    predicate false while the series existed). The rule is therefore: an empty answer is
    asked again with a range selector, widening from one hour to a day before it becomes
    "there is no series". A rejected query is a failure, not an empty result.
    """
    data = prom_get("/api/v1/query", {"query": expr})
    if data.get("status") != "success":
        raise Failed("PromQL rejected: %s -> %s" % (expr, data.get("error")))
    if data["data"]["result"]:
        return data["data"]["result"]
    for seconds in (3600, 21600, 86400):
        window = prom_get("/api/v1/query",
                          {"query": "last_over_time(%s[%ds])" % (expr, seconds)})
        if window.get("status") != "success":
            raise Failed("PromQL rejected: last_over_time(%s) -> %s"
                         % (expr, window.get("error")))
        if window["data"]["result"]:
            return window["data"]["result"]
    return []


def prom_value(expr: str) -> float | None:
    result = prom_series(expr)
    return float(result[0]["value"][1]) if result else None


# The one job this harness's synthetic series carry (`docs/otel-stack.md`, "Проба харнесса и её
# след"). Named once: the probe reader and the positive selectors that exclude it both use it.
PROBE_JOB = "otel-accept-probe"


def prom_probe_values(label: str) -> set:
    """Values of `label` carried only by this harness's own synthetic probes.

    Read from the series selector rather than the label index, because the label index cannot be
    filtered: everything with `job="otel-accept-probe"` is test residue, never producer data.

    THE RULE (measured 2026-11-23, documented in `docs/otel-stack.md` under "Проба харнесса и
    её след"): every synthetic series this harness writes carries `job="otel-accept-probe"`, and
    a positive assertion always excludes that job; the residue is never cleaned (this stack has
    no admin API and none will be enabled) and never counts as producer data. A probe series is
    therefore invisible to `--session`'s disjointness check on purpose - if it were visible, the
    harness would fail on its own negative test.

    The exclusion is a **selector** (`prom_label_values(..., exclude_probe=True)`), never a
    subtraction on the values: subtracting a set removed a real collision too (blocker 3).

    Only a dead Prometheus is swallowed: `Unavailable` means "cannot tell", and a check that
    cannot read the probe set is reportable to the caller as unavailable rather than as an
    empty set - so it is re-raised. A rejected selector is a failed assertion.
    """
    data = prom_get('/api/v1/series', {'match[]': '{job="%s"}' % PROBE_JOB})
    if data.get("status") != "success":
        raise Failed("/api/v1/series rejected the probe selector -> %s" % data.get("error"))
    return {(row or {}).get(label) for row in (data.get("data") or []) if (row or {}).get(label)}


def prom_probe_values_or_unavailable(label: str, caller: str) -> set:
    """`prom_probe_values` for the positive path: a dead store is `Unavailable`, never `set()`.

    The exclusion is load-bearing (it decides whether a collision is real), so "Prometheus
    did not answer" may not silently turn into "there is no probe residue" - that would make
    a positive assertion pass on a store that never answered.
    """
    try:
        return prom_probe_values(label)
    except Unavailable as exc:
        raise Unavailable("%s: cannot read the probe set for %r: %s" % (caller, label, exc))


def prom_label_values(label: str, exclude_probe: bool = False) -> list[str]:
    """Values of `label`, read from the series that carry it.

    Blocker 3 of the 4th round of otel-5: the probe exclusion belongs in the **selector**, not
    on the result. `set(values) - probe_values` deletes a value from *both* sides, so a real
    series and a probe series that happened to share a value removed a genuine collision - the
    harness's own negative test could hide the defect it was written to find. Here the probe
    job is dropped by the query itself (`{__name__=~".+", job!="otel-accept-probe"}`), and the
    probe series stays exactly as it is: residue, never cleaned, no admin API.

    Blocker 4: an empty answer is not a pass - zero values on both sides of a comparison prove
    nothing, the same rule as the empty-Tempo fix below. `Unavailable` (a store that did not
    answer) is raised by `prom_get` and propagates; the empty-answer verdict belongs to the
    caller (`check_dispatch_invariants`), so this reader stays a reader.
    """
    if not exclude_probe:
        data = prom_get("/api/v1/label/%s/values" % label)
        if data.get("status") != "success":
            raise Unavailable("Prometheus refused label %s: %s" % (label, data.get("error")))
        return data["data"]
    data = prom_get("/api/v1/series", {"match[]": '{__name__=~".+", job!="%s"}' % PROBE_JOB})
    if data.get("status") != "success":
        # A store that refuses the request is "cannot tell" (2), the same code the label
        # branch above returns for the same failure - not a failed assertion about the data.
        raise Unavailable("/api/v1/series refused the %s selector -> %s" % (label, data.get("error")))
    values = {(row or {}).get(label) for row in (data.get("data") or [])}
    return sorted(value for value in values if value)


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


def attr_of(*names: str) -> str:
    """The spelling of a shared attribute name, read from `predicates.json`.

    Blocker 2: a name used in more than one place is restated nowhere. `dispatch_id_attr`
    (`compute_link_kind`, the dispatch lookup of `--dispatch`, the two id-family readers) and
    `exit_code_attr` (`check_dispatch_invariants`) are file entries; an entry the file does not
    carry falls back to the name the Orca template writes, so a predicates file that loses the
    key degrades to today's behaviour instead of raising `KeyError` mid-check.
    """
    table = predicates()
    for name in names:
        value = table.get(name)
        if value:
            return value
    fallbacks = {"dispatch_id_attr": DEFAULT_DISPATCH_ID_ATTR,
                 "exit_code_attr": DEFAULT_EXIT_CODE_ATTR}
    return fallbacks.get(names[0] if names else "", DEFAULT_DISPATCH_ID_ATTR)


# ----------------------------------------------------------------------- predicates


def compute_link_kind(trace_spans: list[dict], dispatch_span_id: str,
                      preds: dict | None = None,
                      foreign_attrs: dict[str, list[str]] | None = None) -> str:
    """R4.4: the link of one dispatch trace, computed from its spans.

    The predicate is the spec's, and every part of it is read, never restated:

    * `nested`    - at least one LLM span **and** at least one tool span, each whose
      `parentSpanId` is the dispatch span's id. "LLM span" and "tool span" are the
      `llm_span` / `tool_span` predicates of `ops/otel/predicates.json`, loaded here at run
      time and evaluated by `span_matches`; this function spells none of their attributes.
    * `attribute` - **another** span of the trace carries the dispatch id as a **resource**
      attribute, i.e. a runtime joined the dispatch by attribute. The dispatch span itself and
      every span emitted under Orca's own resource (`service.name = orca-orch`, read from
      `dispatch-span.template.json` into `DISPATCH_SERVICE`) are excluded: Orca's template writes
      `harness.dispatch_id` into the dispatch span's own resource block, so counting that span
      would make this the answer for **every** trace and `nested` unreachable (blocker 1 of the
      4th round of otel-5 - the reason `PASS task6 nested` could never be produced).
    * `alone`     - neither, so the dispatch trace is a container with nothing in it.

    The order is `nested` first: a trace that has both the children and a foreign attribute is
    `nested`, the stronger statement - the children prove the dispatch's own work sat in the
    trace, while a foreign attribute only proves someone else named the pairing.

    The resource block is consulted for `attribute` and the span's own attributes are not:
    `harness.dispatch_id` on a span body would be a copy, while the container link is a
    property of the resource the span was emitted under. A `resource` that is present but
    `None` (OTLP sends it) reads as an empty one, never as an `AttributeError`.

    `foreign_attrs` pins the trace context in a test: `{spanId: [resource attribute names
    carried by the spans of that batch]}` replaces what `spans_of` attaches, because a raw span
    list has no resource to read. It is a test seam, absent in a live run - one rule, one path.
    """
    rules = preds or predicates()
    dispatch_id_attr = attr_of("dispatch_id_attr")
    foreign_id = dispatch_span_id and _foreign_dispatch_id(trace_spans, dispatch_span_id,
                                                           dispatch_id_attr, foreign_attrs)
    declared = {"llm_span": rules["llm_span"], "tool_span": rules["tool_span"]}
    for rule in declared.values():
        check_rule(rule)
    matched = {name: False for name in declared}
    for span in trace_spans:
        if span.get("parentSpanId") != dispatch_span_id:
            continue
        for name, rule in declared.items():
            if not matched[name] and span_matches(span, rule):
                matched[name] = True
        if all(matched.values()):
            return "nested"
    return "attribute" if foreign_id else "alone"


def _resource_tags(span: dict, foreign_attrs: dict[str, list[str]] | None) -> dict:
    """The resource attributes of `span`: its batch's, or a test's pinned replacement."""
    if foreign_attrs is None:
        resource = span.get("resource")
    else:
        resource = {name: True for name in foreign_attrs.get(span.get("spanId") or "") or []}
    if resource is None:
        return {}
    if isinstance(resource, dict):
        return resource
    return attrs_of(resource)


def _foreign_dispatch_id(trace_spans: list[dict], dispatch_span_id: str, dispatch_id_attr: str,
                         foreign_attrs: dict[str, list[str]] | None) -> bool:
    """True when a span other than the dispatch span (or Orca's resource) names the dispatch id."""
    for span in trace_spans:
        if span.get("spanId") == dispatch_span_id:
            continue
        resource = _resource_tags(span, foreign_attrs)
        if resource.get("service.name") == DISPATCH_SERVICE:
            continue
        if resource.get(dispatch_id_attr):
            return True
    return False


def check_rule(rule: dict) -> None:
    """Refuse a predicate the harness cannot evaluate, before any span is compared to it.

    Validated up front on purpose: `span_matches` only ever sees the spans that have a child
    relationship to the dispatch, so a clause nobody hits would otherwise pass unnoticed and
    a `nested` link would quietly degrade to `alone`.
    """
    for clause in rule.get("all") or []:
        if "in" not in clause and "equals" not in clause:
            raise Failed("predicates.json clause the harness cannot evaluate: %s"
                         % sorted(clause))


def span_matches(span: dict, rule: dict) -> bool:
    """One predicate of `predicates.json` against one span.

    The shape is the file's own: `all` is a list of `{attr, in|equals}` clauses, so `in` is
    membership of the attribute's value and `equals` is equality. An unknown clause keyword
    is a fact the file promised and the harness does not implement - it fails loudly instead
    of reading as "no match", which would silently turn every `nested` into `alone`.
    """
    attrs = span_attrs(span)
    for clause in rule.get("all") or []:
        value = attrs.get(clause.get("attr"))
        if "in" in clause:
            if value not in clause["in"]:
                return False
        elif value != clause["equals"]:
            return False
    return True


def link_kind_of_trace(trace_id: str) -> str:
    """`compute_link_kind` for a trace id: the spans and the dispatch span, read from Tempo."""
    spans = spans_of(trace_detail(trace_id))
    dispatch = [span for span in spans if is_dispatch_span(span)]
    if not dispatch:
        raise Failed("trace %s has no dispatch span, so it has no link kind" % trace_id)
    return compute_link_kind(spans, dispatch[0].get("spanId") or "")


def link_kind_of(runtime: str) -> str:
    """R4.7: the *recorded* value comes only from link-kinds.json; an unlisted runtime is
    `alone`. This is the expectation, never the computed kind - the trace decides that."""
    data = load_json(LINK_KINDS)
    value = data.get(runtime) if isinstance(data, dict) else None
    return value if value in LINK_KIND_VALUES else "alone"


# Body keys that must never reach Tempo (`transform/redact` in `ops/otel/otelcol.yaml`).
# A second list is not needed: `REDACT_BODY_KEYS` above is the contract, and
# `redaction_gaps` checks every entry of it against the config's own regexes.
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


def redaction_gaps() -> list[str]:
    """The body keys the collector config does not delete."""
    patterns = redaction_patterns()
    return [key for key in REDACT_BODY_KEYS if not any(p.search(key) for p in patterns)]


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
    under `resource`, which is where the dispatch span keeps its identity.

    A resource reaches this function in one of two shapes: OTLP attribute lists (what Tempo
    returns) or a plain mapping (what a hand-built trace carries). Both flatten to the same
    `key -> value` dict, because `compute_link_kind` reads a resource by key and nothing else.
    """
    out = []
    for batch in detail.get("batches") or detail.get("resourceSpans") or []:
        resource = _flatten(batch.get("resource") or {})
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                merged = dict(span)
                merged["attributes"] = list(span.get("attributes") or [])
                merged["resource"] = resource
                out.append(merged)
    return out


def _flatten(node: dict) -> dict:
    """`attrs_of`, except a mapping is taken as it is: an OTLP list flattens, a dict passes."""
    if isinstance(node.get("attributes"), list):
        return attrs_of(node)
    return dict(node)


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

    # 7. `link_kind` per R4.4: the recorded expectation and the kind the traces compute.
    trace_kind, note = computed_session_link(runtime)
    if trace_kind is None:
        lines.append("LINK_KIND file=%s trace=%s" % (kind, note))
    else:
        lines.append("LINK_KIND file=%s trace=%s%s"
                     % (kind, trace_kind, "" if trace_kind == kind else " DISAGREE"))
    lines.append(_check_redaction_of(trace_kind))

    # 9. The matrix cells marked `-` must carry no series at all.
    for cell, note in negative_cells(runtime, session_id):
        lines.append("NO_SERIES %s: %s" % (cell, note))
    lines.append(cost_rub_of(session_id))

    # 10. Dispatch invariants: a lost dispatch span, and the two id families.
    dispatch_check = lookups or check_dispatch_invariants
    lines.extend(dispatch_check(runtime, session_id, verbose))
    return lines


def computed_session_link(runtime: str) -> tuple[str | None, str]:
    """The kind the dispatch traces compute, for `--session`: `(kind, why not)`.

    The session path reports rather than asserts the kind - `--claim` is where a claim is a
    contract - but it names the file value and the trace value side by side so a stale
    `link-kinds.json` is visible in the session report. An empty Tempo is left to
    `check_dispatch_invariants`, which fails on it.
    """
    traces = dispatch_spans()
    if not traces:
        return None, "no dispatch span in Tempo"
    kinds = sorted({compute_link_kind(spans_of(trace_detail(trace_id)),
                                      span.get("spanId") or "")
                    for trace_id, span in traces})
    return "|".join(kinds), ""


def redaction_mechanism_of(config_text: str) -> str:
    """The patterns `ops/otel/otelcol.yaml` declares, checked against the body keys.

    Read from the config text so the check is also a statement about the file the collector
    actually loads. A prefix form is probed on a real expansion
    (`llm.input_messages.0.content`): matching the bare list name is exactly what looked green
    while the prompt itself walked into Tempo.

    `REDACT_EXACT_KEYS` are bare words the two message lists already match, and the config
    carries a statement for `llm.prompt`/`llm.completion` of its own; what the collector cannot
    decide from a key alone (`content`, `text`, `prompt`, `messages` on their own) is not
    demanded here - `sample_has_body_key` carries that rule on real data.
    """
    patterns = []
    for line in config_text.splitlines():
        if "delete_matching_keys" not in line:
            continue
        match = re.search(r'delete_matching_keys\(attributes,\s*"(.+?)"\)', line)
        if match:
            patterns.append(re.compile(match.group(1).replace("\\\\", "\\")))
    if not patterns:
        raise Failed("ops/otel/otelcol.yaml declares no delete_matching_keys statement")
    demanded = [key for key in REDACT_BODY_KEYS if key not in REDACT_EXACT_KEYS]
    demanded += [prefix + "0.content" for prefix in REDACT_BODY_PREFIXES]
    missing = [key for key in demanded if not any(p.search(key) for p in patterns)]
    if missing:
        raise Failed("no redact pattern deletes %s" % ", ".join(missing))
    return "REDACT mechanism: %d pattern(s) cover %d body key(s)" % (len(patterns), len(demanded))


def _check_redaction_of(trace_kind: str | None) -> str:
    """REDACT on real data: no body key may survive into a span, an event or a label.

    Two halves, and the second is the contract. The mechanism is the `delete_matching_keys`
    statements of `ops/otel/otelcol.yaml`; the evidence is what the stores actually hold -
    every attribute key of every dispatch-trace span (span events and resource attributes
    included) and every Prometheus label name. A pattern that reads right while a real span
    carries `gen_ai.prompt` is the defect this half exists to catch.

    `trace_kind` is unused here; it is taken so a caller cannot forget that the data half needs
    a trace that reached Tempo, and an empty Tempo is left to `check_dispatch_invariants`.
    """
    del trace_kind  # only a reminder for the caller; the check reads the stores itself
    if not COLLECTOR_CONFIG.exists():
        raise Unavailable("missing %s" % COLLECTOR_CONFIG)
    mechanism = redaction_mechanism_of(COLLECTOR_CONFIG.read_text(encoding="utf-8"))
    spans = [span for trace_id, _ in dispatch_spans()
             for span in spans_of(trace_detail(trace_id))]
    violations = redaction_violations(spans, prom_metric_names())
    if violations:
        raise Failed("redaction: %d body key(s) survived into the stores: %s"
                     % (len(violations), "; ".join(violations[:5])))
    return "%s; %d key(s) clean on %d span(s), %d label name(s)" % (
        mechanism, len(REDACT_BODY_KEYS), len(spans), len(prom_metric_names()))


def redaction_violations(spans: list[dict], label_names: list[str]) -> list[str]:
    """Every `REDACT_BODY_KEYS` occurrence in the keys a store holds, prefix forms included.

    A span is checked on its own attribute keys and on the attribute keys of its events (an
    event is where a producer most often puts the payload); a resource attribute is checked
    too, because it is the same key space. Labels are checked by name. `sample_has_body_key`
    carries the two exceptions the contract allows - a shape key such as `text.type`, and a
    short value under a bare `text`/`content` - so a legitimate key is not reported.
    """
    found: list[str] = []
    for span in spans:
        nodes = [span, span.get("resource") or {}]
        nodes.extend(span.get("events") or [])
        for node in nodes:
            for key in _attr_keys(node):
                if sample_has_body_key(key, _attr_value(node, key)):
                    found.append("span %s key %s" % (span.get("name") or "?", key))
    for name in label_names:
        if sample_has_body_key(name, None):
            found.append("label %s" % name)
    return found


def _attr_keys(node: dict) -> list[str]:
    attributes = node.get("attributes")
    if isinstance(attributes, dict):
        return list(attributes)
    return [attr.get("key") for attr in attributes or [] if attr.get("key")]


def _attr_value(node: dict, key: str) -> str | None:
    attributes = node.get("attributes")
    if isinstance(attributes, dict):
        return attributes.get(key)
    for attr in attributes or []:
        if attr.get("key") == key:
            value = attr.get("value") or {}
            for kind in ("stringValue", "intValue", "boolValue", "doubleValue"):
                if kind in value:
                    return value[kind]
    return None


def sample_has_body_key(key: str, value: str | None = None) -> bool:
    """`key` is a body key the redaction contract forbids, whatever its value.

    Two exceptions keep the rule honest rather than blunt: a sub-key of a body key that is a
    *shape* (`text.type`, `content.mime_type`) is the shape of the payload, not the payload,
    and a bare `text`/`content` with a short value is usually a status string. A whole body
    key (`gen_ai.prompt`, `llm.input_messages`) and any dotted expansion of the prefix forms
    (`llm.input_messages.0.content`) are violations either way.
    """
    low = (key or "").lower()
    for prefix in REDACT_BODY_PREFIXES:
        if low.startswith(prefix):
            return True
    for declared in REDACT_BODY_KEYS:
        declared_low = declared.lower()
        if low == declared_low:
            if declared_low in REDACT_EXACT_KEYS and value is not None \
                    and len(str(value)) < REDACT_VALUE_MIN_CHARS:
                return False
            return True
        if low.startswith(declared_low + "."):
            tail = low[len(declared_low) + 1:]
            # A sub-key that is a shape, not text: `text.type`, `content.mime_type`.
            first = tail.split(".")[0]
            if first in REDACT_LABEL_ALLOW:
                continue
            return True
    return False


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
    leaves no span at all, so the missing exit-code attribute (its name from
    `predicates.json`) is the observable defect here. The two-dispatch rule is only asserted
    where evidence can prove it (`nested` links, or a session attribute on the dispatch span);
    while `link-kinds.json` is `{}` the count of dispatch spans is reported instead of an
    invented pairing.

    An empty Tempo is a **failed assertion**, not a quiet pass: every dispatch span of this
    stack is missing, which is exactly the `lost-dispatch-span` defect the check exists for,
    and reporting it as a note let `--session` exit 0 while its own message said the spans
    were lost. A store that does not answer is `Unavailable` (exit 2) - the caller must be
    able to tell "nothing was sent" from "I cannot look".

    The id families are compared **as series** (blocker 3 of the 4th round): the probe series
    is excluded by its selector, never by subtracting value sets. A subtraction would delete a
    real `session_id == harness_task_key` collision whenever the probe happened to carry the
    same value, i.e. exactly when the negative check fired - the collision went unreported.

    Comparing nothing is not a pass (blocker 4): Prometheus answering with no values at all on
    either side is `Failed` (nothing was proved), and a Prometheus that does not answer is
    `Unavailable` - the same rule as the empty-Tempo case above, applied to the label store.
    """
    lines: list[str] = []
    preds = predicates()
    task_attr = preds["task_attr"]
    session_attr = preds["session_attr"]
    exit_code_attr = attr_of("exit_code_attr")
    spans = dispatch_spans()
    if not spans:
        raise Failed("lost-dispatch-span: no dispatch span in Tempo - every dispatch of this "
                     "stack lost its span, and the id-disjointness check cannot be judged "
                     "from Tempo")
    dispatch_count = len(spans)

    lost: list[str] = []
    by_task: dict[str, set[str]] = {}
    for trace_id, span in spans:
        attrs = span_attrs(span)
        resource = span.get("resource") or {}
        task_key = resource.get(task_attr) or attrs.get(task_attr) or ""
        if exit_code_attr not in attrs:
            lost.append("trace %s (task %s) has no %s" % (trace_id, task_key or "?", exit_code_attr))
            continue
        joined = resource.get(session_attr) or attrs.get(session_attr)
        children = child_session_of(trace_id)
        if joined:
            by_task.setdefault(task_key, set()).add(joined)
        if children:
            by_task.setdefault(task_key, set()).update(children)
    if lost:
        raise Failed("lost-dispatch-span: " + "; ".join(lost[:5]))
    lines.append("DISPATCH_SPANS %d, each with %s" % (dispatch_count, exit_code_attr))

    # Disjointness: no value may be both a session id and a task key.
    # The negative test in this same file injects a synthetic series whose `session_id` deliberately
    # equals a task key; it carries `job="otel-accept-probe"` (measured 23 Nov: that is exactly what
    # made the positive assertion fail on the harness's own residue, and the probe stays in the
    # store). The probe is removed in the *selector*, so no real value can hide behind it.
    session_values = prom_label_values(session_attr, exclude_probe=True)
    task_values = prom_label_values(task_attr, exclude_probe=True)
    if not session_values and not task_values:
        raise Failed("disjointness unproven: %s has no value for %s and none for %s - an empty "
                     "label store proves nothing" % ("Prometheus", session_attr, task_attr))
    shared = set(session_values) & set(task_values)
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
    """R4.4: the claim is judged against the kind **computed from the trace**.

    `link-kinds.json` is the expectation, never the source of the value: the recorded entry
    is printed beside the computed one and a disagreement names both, so a stale file cannot
    make the claim pass and a missing entry cannot make it fail on its own. With no dispatch
    span in Tempo there is nothing to compute from, which is `Unavailable` - the claim is
    about the stack's traces, and a store that does not answer cannot judge it.
    """
    if claimed not in LINK_KIND_VALUES:
        raise Failed("unknown claim %s (one of %s)" % (claimed, "|".join(LINK_KIND_VALUES)))
    recorded = link_kind_of(runtime)
    traces = dispatch_spans()
    if not traces:
        raise Unavailable("no dispatch span in Tempo: the link kind of %s cannot be computed "
                          "(link-kinds.json records `%s`)" % (runtime, recorded))
    computed = {trace_id: compute_link_kind(spans_of(trace_detail(trace_id)), span.get("spanId") or "")
                for trace_id, span in traces}
    kinds = sorted(set(computed.values()))
    lines = ["CLAIM %s runtime=%s file=%s trace=%s (%d dispatch span(s))"
             % (claimed, runtime, recorded, "|".join(kinds), len(traces))]
    if claimed not in kinds:
        raise Failed("cell runtime=%s field=link_kind claim=%s: the trace computes `%s` "
                     "(known kinds: %s); link-kinds.json records `%s`"
                     % (runtime, claimed, "|".join(kinds), ", ".join("%s=%s" % (t[:8], k)
                                                                    for t, k in computed.items()),
                        recorded))
    disagreement = [t for t, kind in computed.items() if kind != recorded]
    if disagreement:
        lines.append("FILE_DISAGREES link-kinds.json says `%s` for %s, the trace computes `%s` "
                     "on %d of %d trace(s); the trace is the evidence"
                     % (recorded, runtime, "|".join(kinds), len(disagreement), len(traces)))
    lines.append("%s holds: %d dispatch trace(s) compute it" % (claimed.upper(), len(kinds)))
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
    if GRAFANA is None:
        raise Unavailable("Grafana is not shipped here (HARNESS_GRAFANA_BASE is empty): "
                          "there is no panel to ask, so --panel answers unavailable (2)")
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
                        help="reconcile telemetry against the money-truth account "
                             "(needs --since and --until)")
    parser.add_argument("--since", help="--reconcile: the window's first day (YYYY-MM-DD)")
    parser.add_argument("--until", help="--reconcile: the window's end day, exclusive")
    parser.add_argument("--gates", metavar="MODE",
                        help="forward to scripts/otel_gates.py (check-proof, golden-diff, "
                             "scenario redaction, require-tag, deletion-baseline <g>, "
                             "deletion-proof <g>); exit codes are the same")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def dispatch_id_of(span: dict) -> str | None:
    """The dispatch id a dispatch span names: its resource's, else its body's.

    One reader for every lookup, and the attribute's spelling comes from `predicates.json`
    (`dispatch_id_attr`), so the two callers below cannot disagree about it.
    """
    name = attr_of("dispatch_id_attr")
    resource = span.get("resource") or {}
    return resource.get(name) or span_attrs(span).get(name)


def resolve_session(args) -> str:
    """`--session` as given, else the session a `--dispatch` span's children name."""
    if args.session:
        return args.session
    if not args.dispatch:
        return ""
    for trace_id, span in dispatch_spans():
        if dispatch_id_of(span) == args.dispatch:
            children = child_session_of(trace_id)
            if children:
                return sorted(children)[0]
    raise Failed("dispatch %s has no span in Tempo whose children carry a session id" % args.dispatch)


def dispatch_trace_of(dispatch_id: str) -> str | None:
    """The trace id of the dispatch span whose `dispatch_id_attr` is `dispatch_id`."""
    for trace_id, span in dispatch_spans():
        if dispatch_id_of(span) == dispatch_id:
            return trace_id
    return None


def check_dispatch(dispatch_id: str, runtime: str, verbose: bool) -> list[str]:
    """`--dispatch`: the session check plus the link kind **computed** for that dispatch.

    `--session` judges the runtime as a whole (every dispatch trace it has); `--dispatch` is
    about one trace, so its computed kind is the one that trace yields, printed beside the
    `link-kinds.json` value.
    """
    trace_id = dispatch_trace_of(dispatch_id)
    if trace_id is None:
        raise Failed("dispatch %s has no span in Tempo" % dispatch_id)
    session = resolve_session(argparse.Namespace(session=None, dispatch=dispatch_id))
    lines = check_session(runtime, session, verbose)
    kind = link_kind_of_trace(trace_id)
    recorded = link_kind_of(runtime)
    lines.append("DISPATCH_LINK %s trace=%s file=%s%s"
                 % (dispatch_id, kind, recorded, "" if kind == recorded else " DISAGREE"))
    return lines


def forward_gates(mode: str) -> int:
    """`--gates <mode>`: hand the mode to `scripts/otel_gates.py` unchanged (task 23).

    One dispatch line, not a second copy of the gate machine: the sibling script owns the
    six modes, their exit codes and their reports. `deletion-baseline <group>` is one
    argument value with a space in it, so the group travels as `<mode>:<group>`.
    """
    name, _, argument = mode.partition(":")
    # The sibling script, found from the module's own source (`otel_accept_file` below), not
    # from `__file__`: under `exec(compile(<text>))` that is the caller's path.
    gates = Path(otel_accept_file()).parent / "otel_gates.py"
    if not gates.is_file():
        raise Unavailable("missing %s" % gates)
    argv = [sys.executable, str(gates), "--" + name]
    if argument:
        argv.append(argument)
    result = subprocess.run(argv, cwd=str(ROOT))
    return result.returncode


def otel_accept_file() -> Path:
    """The path this module was loaded from (`inspect`, so a by-path load still knows)."""
    import inspect  # noqa: PLC0415 - only the forwarder needs it

    return Path(inspect.getfile(otel_accept_file))


def reconcile_window(since: str, until: str):
    """`scripts/otel_reconcile.py`'s report for a window, with the store **probed** first.

    The store's path only tells whether a file exists: a SQLite file in `delete`/`wal` mode
    whose store process is gone still has a path, and reading it is what fails, halfway
    through a report. One `select 1` on it turns that into `Unavailable` (exit 2) before a
    single row is compared, which is what R7.10 asks of an unreachable backend.
    """
    import sqlite3

    reconcile = reconcile_module()
    path = reconcile.store_path()
    connection = reconcile.open_store(path)
    if connection is None:
        raise Unavailable("the OpenCode store is not readable: %s" % path)
    try:
        connection.execute("select 1").fetchall()
    except sqlite3.Error as exc:
        raise Unavailable("the OpenCode store %s does not answer: %s" % (path, exc))
    finally:
        connection.close()
    return reconcile.reconcile_window(
        since, until, prom_series=reconcile.prom_series_reader,
        ledger_path=os.path.join(reconcile.state_dir(), "harness-ledger.jsonl"),
        account_path=os.path.join(reconcile.state_dir(), "harness-account.jsonl"),
        store=path)


def check_reconcile(since: str, until: str) -> dict:
    """`--reconcile` for a window: `{"compared", "disagree"}` of `scripts/otel_reconcile.py`.

    Task 10 owns reconciliation; `--check-proof` re-runs the task10 line's window through
    here, so the proof's numbers are re-derived from the live money source on every check.
    `Unavailable` from the reconcile (a dead Prometheus, a missing account, an unreadable
    store) travels as this function's own `Unavailable` - the exit code 2 of the proof - and
    so does a `Failed`, the same pair `main` maps.
    """
    unavailable, failed = reconcile_module().failure_types()
    try:
        return reconcile_window(since, until).summary()
    except (unavailable, Unavailable) as exc:
        raise Unavailable(str(exc))
    except (failed, Failed) as exc:
        raise Failed(str(exc))


def reconcile_module():
    """`scripts/otel_reconcile.py` as a module: the two names above stay its own."""
    import importlib.util

    if "_otel_reconcile" in sys.modules:
        return sys.modules["_otel_reconcile"]
    path = Path(otel_accept_file()).parent / "otel_reconcile.py"
    if not path.is_file():
        raise Unavailable("missing %s" % path)
    spec = importlib.util.spec_from_file_location("_otel_reconcile", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_otel_reconcile"] = module
    spec.loader.exec_module(module)
    return module


def run_reconcile(since: str, until: str, verbose: bool = False) -> int:
    """`otel-accept.py --reconcile --since <d> --until <d>`: print the table, return the code.

    0 pass, 1 a disagreement, an empty comparison or an unparsable window, 2 unavailable -
    R7.10's three codes. An unreachable backend is classified here, not by the caller: a dead
    Prometheus (`Unavailable` raised mid-run) and an unreadable store are both exit 2.
    """
    reconcile = reconcile_module()
    unavailable, failed = reconcile.failure_types()
    try:
        report = reconcile_window(since, until)
    except (unavailable, Unavailable) as exc:
        print("UNAVAILABLE: %s" % exc, file=sys.stderr)
        return 2
    except (failed, Failed) as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1
    for line in report.lines() + report.detail_lines(verbose):
        print(line)
    return reconcile.exit_code(report)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        if args.gates:
            return forward_gates(args.gates)
        if args.reconcile:
            if not (args.since and args.until):
                print("--reconcile needs --since <date> --until <date>", file=sys.stderr)
                return 1
            return run_reconcile(args.since, args.until, args.verbose)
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
            if args.dispatch and not args.session:
                for line in check_dispatch(args.dispatch, args.runtime, args.verbose):
                    print(line)
                print("PASS")
                return 0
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
