#!/usr/bin/env python3
"""otel-gen-currency.py - the collector's currency fragment, generated from the domain map.

    py -3 scripts/otel-gen-currency.py            # write ops/otel/currency.generated.yaml
    py -3 scripts/otel-gen-currency.py --check    # exit 1 when the file is stale

Why a generator and not a hand-written file. `harness.domain.currency.PROVIDER_CURRENCY`
is the single source of requirement 1.1 (money-truth): a provider enters only with its
currency, its counter and a test row. The collector has to *name* a currency for every
datapoint it passes to Grafana, and a second hand-kept copy of that map would drift the
moment somebody adds a provider - the exact failure `tests/test_money_currency.py`
exists to prevent. So the map is read here, once, and written into a collector fragment:
`transform/currency` sets the `currency` attribute of every metric datapoint from the
provider it came from, so a dashboard never has to know which provider bills in what.

Two shapes to keep in step:

* the whole `PROVIDER_CURRENCY` map, as a `context: datapoint` statement switching on
  the `provider` attribute (aliases the plugin sends: `llm.provider`, `provider.name`);
* the providers whose currency is `None` (`opencode`) are named explicitly as
  `unknown`: an absent provider is a gap, not a default (requirement 1.2), and the
  fragment must say the same thing the map says.

`--check` compares the bytes it would write with the file on disk and exits 1 on any
difference, so a stale fragment fails acceptance instead of shipping quietly. The output
is deterministic (sorted keys, LF endings, no timestamps), so the check is a byte compare
and a re-run never shows a false difference.

`domain` may not import `os`/`json` (requirement 2.2); this script is the reader and is
allowed both. It writes nothing else and needs no network.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT_FILE = os.path.join(REPO, "ops", "otel", "currency.generated.yaml")

HEADER = """\
# GENERATED - do not edit. Source of truth: harness/domain/currency.py PROVIDER_CURRENCY.
# Regenerate with: py -3 scripts/otel-gen-currency.py
# Staleness is an acceptance failure: py -3 scripts/otel-gen-currency.py --check
#
# Passed to the collector as a second --config file (ops/harness/compose.yaml), so this
# fragment can be regenerated without touching the hand-written otelcol.yaml.
"""

# The attribute names the producer actually sends for a provider. Measured from the
# live plugin's spans (docs/otel-stack.md, "Имена, которые плагин реально шлёт"):
# metric datapoints carry the bare `provider` when they have one at all; the GenAI
# spans carry `gen_ai.provider.name` and `llm.provider`. The transform reads in that
# order and stops at the first non-empty value.
PROVIDER_KEYS = ("provider", "gen_ai.provider.name", "llm.provider")


def _load_map():
    """`PROVIDER_CURRENCY` as a dict, imported the way the server imports it."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from harness.domain.currency import PROVIDER_CURRENCY  # noqa: E402

    return dict(PROVIDER_CURRENCY)


def _statements(provider_map):
    """One OTTL statement per provider, plus the unknown default.

    OTTL has no `if/else`: a statement list is evaluated in order and a `where`
    clause guards each `set`, so the last statement (guarded on the attribute
    still being absent) is the default branch. Each provider is its own statement,
    because OTTL does not accept a comma-separated statement inside a list item.
    """
    out = []
    for provider in sorted(provider_map):
        currency = provider_map[provider]
        # A `None` currency is not "no currency": it is a provider the harness
        # explicitly declines to price (`opencode`), and the fragment says so.
        label = currency if currency else "unknown"
        out.append(
            'set(attributes["currency"], "%s") where %s'
            % (label, _match(provider))
        )
    # Names absent from the map are unknown, never a silent default (requirement 1.2).
    out.append(
        'set(attributes["currency"], "unknown") where attributes["currency"] == nil'
    )
    return out


def _match(provider):
    """`attributes["provider"] == "x" or attributes["gen_ai..."] == "x" ...`."""
    return " or ".join(
        'attributes["%s"] == "%s"' % (key, provider) for key in PROVIDER_KEYS
    )


def render(provider_map=None):
    """The whole fragment as bytes, deterministic, LF endings."""
    provider_map = _load_map() if provider_map is None else dict(provider_map)
    known = ", ".join(sorted(provider_map))
    lines = [
        HEADER,
        "# Providers in the map: %s" % known,
        "# nil currency (declined price): %s"
        % (", ".join(sorted(p for p in provider_map if provider_map[p] is None)) or "-"),
        "processors:",
        "  transform/currency:",
        "    metric_statements:",
        "      - context: datapoint",
        "        statements:",
    ]
    lines += ["          - '%s'" % statement for statement in _statements(provider_map)]
    lines.append("")
    return "\n".join(lines).replace("\r\n", "\n").encode("utf-8")


def main(argv):
    check = "--check" in argv
    data = render()
    current = None
    if os.path.exists(OUT_FILE):
        with open(OUT_FILE, "rb") as handle:
            current = handle.read()
    if check:
        if current == data:
            print("currency.generated.yaml is up to date")
            return 0
        print(
            "currency.generated.yaml is STALE - run: py -3 scripts/otel-gen-currency.py",
            file=sys.stderr,
        )
        return 1
    if current == data:
        print("currency.generated.yaml unchanged")
        return 0
    tmp = OUT_FILE + ".tmp"
    with open(tmp, "wb") as handle:
        handle.write(data)
    os.replace(tmp, OUT_FILE)
    print("wrote %s" % OUT_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
