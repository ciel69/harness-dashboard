#!/usr/bin/env python3
"""otel-series-probe.py - check the series catalog against its measured sources.

    py -3 scripts/otel-series-probe.py --check      # static: names only, no network
    py -3 scripts/otel-series-probe.py --live       # compare against Prometheus
    py -3 scripts/otel-series-probe.py --live --write   # also record measured labels

Requirement 6.1-6.3 (frontend-vue). `ops/otel/series-map.json` is the only place a
query in `web/src` takes a metric name from, so a name that nothing measured is a bug
that has to fail a build - and a name that Prometheus does not actually carry is the
same bug one layer down. Two checks, deliberately separate:

**`--check` is static and free.** It reads `docs/otel-stack.md` (the section "Имена,
которые плагин реально шлёт" names the post-collector spellings), `ops/otel/predicates.json`
and the spanmetrics connector list from the same doc, and requires every non-empty
catalog name to appear in one of them. The doc covers histogram suffixes with a `_*`
template (`claude_code_tool_duration_milliseconds_*`), so a catalog entry stored without
its suffix matches its own template.

**`--live` is the measurement.** It asks Prometheus for `GET /api/v1/label/__name__/values`
once, then `GET /api/v1/labels?match[]=<name>` per series, and compares:

* a `present` series that Prometheus does not carry is exit 1 - a lie in the catalog,
  not something to downgrade away;
* an `absent-until-event` series with no points is exit 0 - the counter exists and simply
  has not fired yet, which is a different thing from a name that is wrong;
* an `absent-by-design` series (`name: null`) never touches the network at all; a query
  is not built for it, so probing it would be inventing a series.

`--write` (only with `--live`) appends the measured `labels` and `runtimeLabel` of every
series Prometheus answered, and bumps `measuredAt`; it NEVER changes `state`, because a
probe records what it saw, not what the spec claims. Labels are a measurement of the
Prometheus label namespace, and the ones Prometheus adds itself (`__name__`, `job`,
`instance`, `le`, and the `quantile`/`bucket`-family helpers) are not catalog labels.

Exit codes (requirement 6.2, 6.3):

    0   agree (or nothing to compare)
    1   disagreement: an unmeasured name (--check), or a `present` series Prometheus lacks
    2   Prometheus unreachable - only from `--live`, never from `--check`

No third-party imports: this runs on the same `py -3` the rest of `scripts/` does.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

DEFAULT_CATALOG = os.path.join(REPO, "ops", "otel", "series-map.json")
STACK_DOC = os.path.join(REPO, "docs", "otel-stack.md")
PREDICATES = os.path.join(REPO, "ops", "otel", "predicates.json")
OTELCOL = os.path.join(REPO, "ops", "otel", "otelcol.yaml")
DEFAULT_PROMETHEUS = "http://127.0.0.1:9090"

DOC_SECTION = "Имена, которые плагин реально шлёт"
SPAN_METRICS_SECTION = "Корреляция"

# Prometheus' own label namespace: added by the scraper or by the histogram shape, never
# something the catalog may claim as a producer label.
SYNTHETIC_LABELS = frozenset(
    {"__name__", "job", "instance", "le", "quantile", "bucket", "service_name",
     "span_kind", "span_name", "status_code", "collector_instance_id",
     "gen_ai_operation_name", "gen_ai_request_model"}
)

CODE_OK = 0
CODE_DISAGREE = 1
CODE_UNREACHABLE = 2


# --------------------------------------------------------------------------- catalog


def load_catalog(path):
    """The catalog as a dict; a missing or broken file is a caller error (exit 2)."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise SystemExit(f"catalog: cannot read {path}: {exc}")
    except ValueError as exc:
        raise SystemExit(f"catalog: {path} is not JSON: {exc}")


def catalog_series(catalog):
    """`{field: entry}` for every series entry, in file order."""
    series = catalog.get("series")
    if not isinstance(series, dict):
        raise SystemExit("catalog: no `series` object")
    return series


def entry_name(entry):
    """The metric name of one entry, or None for `absent-by-design`/a missing name."""
    name = entry.get("name") if isinstance(entry, dict) else None
    return name if isinstance(name, str) and name else None


# -------------------------------------------------------------------------- sources


def _section(text, heading, level=2, include_children=True):
    """The body of the `## heading` section of a Markdown document.

    With `include_children` the body runs to the next heading of the same or a higher
    level, so a name documented in a `###` sub-section of the section still counts."""
    lines = text.splitlines()
    prefix = "#" * level + " " + heading
    start = None
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix):
            start = index + 1
            break
    if start is None:
        return ""
    body = []
    for line in lines[start:]:
        if re.match(r"^#{1,%d} " % level, line):
            break
        if not include_children and re.match(r"^#{1,%d} " % (level + 1), line):
            break
        body.append(line)
    return "\n".join(body)


def measured_names():
    """Every metric name the plugin section of the stack doc actually ships."""
    try:
        with open(STACK_DOC, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise SystemExit(f"stack doc: cannot read {STACK_DOC}: {exc}")
    body = _section(text, DOC_SECTION, level=2)
    if not body:
        raise SystemExit(f"stack doc: no section '{DOC_SECTION}' in {STACK_DOC}")
    names = set()
    for line in body.splitlines():
        # The names appear in table cells and prose, always in backticks. A histogram is
        # written `claude_code_tool_duration_milliseconds_*`; the template's stem is the
        # name a catalog entry stores.
        for token in re.findall(r"`([A-Za-z_][A-Za-z0-9_.]*\*?)`", line):
            token = token.strip("`")
            if token.endswith("_*"):
                names.add(token[:-2])
            names.add(token)
    return names


def predicate_names():
    """Every attribute/key name and every literal value the predicates file names.

    A catalog name is not expected to be an attribute (they are metrics), but the
    predicates file is one of the three sources requirement 6.2 accepts, so its names
    are collected verbatim and compared as-is."""
    try:
        with open(PREDICATES, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"predicates: cannot read {PREDICATES}: {exc}")
    found = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                found.add(key)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str):
            found.add(node)

    walk(data)
    return found


def span_metrics_names():
    """The spanmetrics connector's metric names, as the doc names them.

    The collector's `spanmetrics` connector emits `calls` and `duration`; Prometheus
    receives them as `traces_span_metrics_calls_total` and
    `traces_span_metrics_duration_milliseconds_*`. The doc names the first one in the
    "Корреляция" section (and its sub-sections), so the whole `#`-tree from that heading
    down is scanned rather than the section body alone: the connector's list sits in a
    `###` sub-section here, and stopping at the first heading silently found nothing."""
    try:
        with open(STACK_DOC, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise SystemExit(f"stack doc: cannot read {STACK_DOC}: {exc}")
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip().startswith("## " + SPAN_METRICS_SECTION):
            start = index + 1
            break
    if start is None:
        raise SystemExit(f"stack doc: no section '{SPAN_METRICS_SECTION}' in {STACK_DOC}")
    names = set()
    for line in lines[start:]:
        if line.startswith("## "):
            break
        for token in re.findall(r"(traces_span_metrics_[A-Za-z0-9_]+)", line):
            names.add(token[:-2] if token.endswith("_*") else token)
    if not names:
        raise SystemExit(
            f"stack doc: section '{SPAN_METRICS_SECTION}' names no spanmetrics metric"
        )
    return names


# --------------------------------------------------------------------------- --check


def check_static(catalog, sources=None):
    """Unmeasured names in the catalog. Returns a list of human-readable findings."""
    known = sources or (measured_names() | predicate_names() | span_metrics_names())
    findings = []
    for field, entry in catalog_series(catalog).items():
        name = entry_name(entry)
        if name is None:
            continue  # absent-by-design: no name to measure, nothing to check
        if name not in known:
            findings.append(f"{field}: {name} is not in {DOC_SECTION!r}, predicates.json or spanmetrics")
    return findings


# ---------------------------------------------------------------------------- --live


class Unreachable(Exception):
    """Prometheus did not answer at all - exit 2, not a disagreement."""


def _get(url, timeout):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError) as exc:
        raise Unreachable(f"{url}: {exc}") from exc
    except ValueError as exc:
        raise Unreachable(f"{url}: not JSON: {exc}") from exc
    if payload.get("status") != "success":
        raise Unreachable(f"{url}: {payload.get('status')!r}")
    return payload.get("data")


def prometheus_names(base, timeout=5.0):
    data = _get(base + "/api/v1/label/__name__/values", timeout)
    return set(data or [])


def prometheus_labels(base, name, timeout=5.0):
    query = urllib.parse.quote(name, safe="")
    data = _get(f"{base}/api/v1/labels?match[]={query}", timeout)
    return set(data or [])


def _has_series(present, entry):
    """Whether Prometheus carries the entry's series.

    A counter is stored under its own name. A histogram is stored WITHOUT its unit
    suffix in the catalog (requirement 6.1: "Имя гистограммы хранится без суффикса,
    запросы добавляют `_bucket`"), while Prometheus exposes it as `<stem>_bucket`,
    `<stem>_sum`, `<stem>_count`. So a histogram is present when any of its three
    suffixes is - otherwise a correct catalog would be reported as a lie."""
    name = entry_name(entry)
    if not name:
        return False
    if entry.get("type") == "histogram":
        return any(f"{name}{suffix}" in present for suffix in ("_bucket", "_sum", "_count"))
    return name in present


def _match_name(entry, present):
    """The concrete series name to ask `/api/v1/labels?match[]=` about.

    A histogram's labels are its bucket series' labels; asking for the bare stem of a
    histogram returns nothing, so the `_bucket` spelling is the one to measure."""
    name = entry_name(entry)
    if entry.get("type") == "histogram":
        for suffix in ("_bucket", "_count", "_sum"):
            if f"{name}{suffix}" in present:
                return f"{name}{suffix}"
    return name


def check_live(catalog, base, timeout=5.0, write=False):
    """Compare the catalog against Prometheus. Returns (code, findings, measured)."""
    present = prometheus_names(base, timeout)
    findings = []
    measured = {}
    for field, entry in catalog_series(catalog).items():
        name = entry_name(entry)
        state = entry.get("state")
        if name is None:
            continue  # absent-by-design: never builds a query, never touches the network
        if not _has_series(present, entry):
            if state == "present":
                findings.append(f"{field}: present, but Prometheus has no series {name}")
            # `absent-until-event` is allowed to be absent; nothing to measure.
            continue
        labels = prometheus_labels(base, _match_name(entry, present), timeout)
        measured[field] = labels
    if write:
        apply_measurement(catalog, measured)
    return (CODE_DISAGREE if findings else CODE_OK), findings, measured


def apply_measurement(catalog, measured):
    """Append measured labels/runtimeLabel; never touch `state`."""
    for field, labels in measured.items():
        entry = catalog_series(catalog).get(field)
        if not isinstance(entry, dict):
            continue
        producer_labels = sorted(labels - SYNTHETIC_LABELS)
        entry["labels"] = producer_labels
        runtimes = [label for label in producer_labels if label.endswith("_runtime")
                    or label == "runtime"]
        if len(runtimes) == 1:
            entry["runtimeLabel"] = runtimes[0]
        elif entry.get("runtimeLabel") and entry["runtimeLabel"] not in producer_labels:
            entry["runtimeLabel"] = None
    catalog["measuredAt"] = _now_iso()


def _now_iso():
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


# ------------------------------------------------------------------------------ main


def build_parser():
    parser = argparse.ArgumentParser(
        description="Check the OTel series catalog against its measured sources."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true",
                      help="static: every catalog name must be measured (no network)")
    mode.add_argument("--live", action="store_true",
                      help="compare the catalog against Prometheus")
    parser.add_argument("--catalog", default=DEFAULT_CATALOG,
                        help=f"catalog file (default: {DEFAULT_CATALOG})")
    parser.add_argument("--prometheus", default=DEFAULT_PROMETHEUS,
                        help=f"Prometheus base URL (default: {DEFAULT_PROMETHEUS})")
    parser.add_argument("--write", action="store_true",
                        help="with --live: append measured labels/runtimeLabel to the catalog")
    parser.add_argument("--timeout", type=float, default=5.0,
                        help="per-request timeout in seconds (default: 5)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.write and not args.live:
        parser.error("--write requires --live")
    catalog = load_catalog(args.catalog)

    if args.check:
        findings = check_static(catalog)
        for finding in findings:
            print(f"DISAGREE {finding}")
        print("check: ok" if not findings else f"check: {len(findings)} disagreement(s)")
        return CODE_DISAGREE if findings else CODE_OK

    try:
        code, findings, measured = check_live(
            catalog, args.prometheus.rstrip("/"), timeout=args.timeout, write=args.write
        )
    except Unreachable as exc:
        print(f"UNREACHABLE {exc}", file=sys.stderr)
        return CODE_UNREACHABLE
    for field, labels in measured.items():
        shown = ",".join(sorted(labels - SYNTHETIC_LABELS)) or "-"
        print(f"present {field}: labels={shown}")
    for finding in findings:
        print(f"DISAGREE {finding}")
    if args.write and measured:
        with open(args.catalog, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(catalog, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"write: {len(measured)} series measured into {args.catalog}")
    print("live: ok" if not findings else f"live: {len(findings)} disagreement(s)")
    return code


if __name__ == "__main__":
    sys.exit(main())
