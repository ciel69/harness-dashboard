#!/usr/bin/env python3
"""otel-ttft-probe.py - read the opencode store once and measure time-to-first-token.

    py -3 scripts/otel-ttft-probe.py            # summary on stdout, nothing written
    py -3 scripts/otel-ttft-probe.py --write    # also write ops/otel/ttft-measured.json

Requirement 1 (ttft-measured). `session_message` already carries the store's own
`time.created` and `time.firstToken` stamps on every assistant message, so the
distance between them is a **client observation** of the first token - not a
number the provider reported. The panel reads that number from the artifact this
script writes; no HTTP route, registry block or span field is introduced.

Three existing helpers are reused rather than re-implemented, and none of them
reads a row: `sessions.resolve_store` finds the store, `transcript.message_times`
decodes the two stamps of an already-decoded `data` value, `util.numbers.percentile`
computes the quantile. The one row reader that exists, `transcript.read_transcript`,
reads the whole table without ordering or a limit, so the probe does its own
**single** query instead of adding a second reader module:

    SELECT data FROM session_message WHERE type = 'assistant'
    ORDER BY rowid DESC LIMIT ?

The connection is `mode=ro` (the same URI `read_transcript` uses): the store is
read, never touched. The only file this script can write is the artifact itself,
and only under `--write`.

Measurement, in the order the spec states it:

* a delay is `firstToken - created` in milliseconds, only for a message that has
  both stamps;
* a delay `<= 0` is dropped as a recording defect, never printed as a value;
* `p50`/`p90` are integer milliseconds (`round`), and `sample.kept` is the number
  of messages that carried both stamps and entered the percentiles;
* a runtime with no kept message gets **no row**: an absent sample is the absence
  of a row, never `p50: 0`.

The artifact shape is `TtftMeasured` from `design.md` ("Артефакт TTFT") and is the
contract the panel imports; `provenance` is only `measured` or `estimated` -- the
adapter-capability words (`direct`/`estimated`/`none`) belong to another
vocabulary and never appear here.

Exit codes:

    0   the summary (and the artifact, with --write) is complete
    1   the store is missing or unreadable - the path is named and no file is written
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from harness.sources.sessions import resolve_store  # noqa: E402
from harness.sources.transcript import message_times  # noqa: E402
from harness.util.numbers import percentile  # noqa: E402

DEFAULT_OUT = os.path.join(REPO, "ops", "otel", "ttft-measured.json")
DEFAULT_LIMIT = 400

# The row of the artifact: the runtime is the identity of the source (the store is
# opencode's own), not a label value.
RUNTIME = "opencode"
PROVENANCE = "measured"
MECHANISM = "firstToken-created"
SOURCE = "store:opencode.db/session_message"
SAMPLE_KIND = "newest-assistant-messages"

# `session_message.type` of an assistant turn; the store's own spelling.
ASSISTANT = "assistant"

QUERY = ("SELECT data FROM session_message WHERE type = '%s' "
         "ORDER BY rowid DESC LIMIT ?" % ASSISTANT)


def read_rows(store, limit):
    """The `data` values of the `limit` newest assistant messages, read-only."""
    uri = "file:%s?mode=ro" % str(store).replace("\\", "/").replace("?", "%3f")
    connection = sqlite3.connect(uri, uri=True)
    try:
        return [row[0] for row in connection.execute(QUERY, (int(limit),))]
    finally:
        connection.close()


def delays(rows):
    """`firstToken - created` in ms for every message with both stamps and a positive gap."""
    out = []
    for data in rows:
        try:
            entry = json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data
        except (TypeError, ValueError):
            continue
        created, _completed, first = message_times(entry)
        if created is None or first is None:
            continue
        gap = first - created
        if gap <= 0:
            continue
        out.append(gap)
    return out


def artifact(values, limit, measured_at=None):
    """The `TtftMeasured` document for `values`, measured now unless a moment is given."""
    moment = measured_at or dt.datetime.now(dt.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")
    rows = []
    if values:
        rows.append({
            "runtime": RUNTIME,
            "provenance": PROVENANCE,
            "mechanism": MECHANISM,
            "source": SOURCE,
            "n": len(values),
            "p50": round(percentile(values, 0.5)),
            "p90": round(percentile(values, 0.9)),
        })
    return {
        "measuredAt": moment,
        "sample": {"kind": SAMPLE_KIND, "limit": int(limit), "kept": len(values)},
        "runtimes": rows,
    }


def summary(document):
    """One stdout line that names the sample and the numbers (empty sample included)."""
    sample = document["sample"]
    head = "TTFT sample: %d of %d newest assistant messages" % (
        sample["kept"], sample["limit"])
    for row in document["runtimes"]:
        return "%s; %s p50 %d ms, p90 %d ms" % (
            head, row["runtime"], row["p50"], row["p90"])
    return head + "; no message carried both stamps"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Measure opencode time-to-first-token from its own store.")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help="how many newest assistant messages to measure (default 400)")
    parser.add_argument("--store", default=None,
                        help="opencode.db to read (default: sessions.resolve_store)")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help="artifact path (default: ops/otel/ttft-measured.json)")
    parser.add_argument("--write", action="store_true",
                        help="write the artifact; without it only the summary is printed")
    args = parser.parse_args(argv)

    store = resolve_store(args.store)
    if not store or not os.path.isfile(store):
        print("TTFT probe: store not found: %s" % (store or args.store), file=sys.stderr)
        return 1
    try:
        values = delays(read_rows(store, args.limit))
    except sqlite3.Error as exc:
        print("TTFT probe: store unreadable: %s (%s)" % (store, exc), file=sys.stderr)
        return 1

    document = artifact(values, args.limit)
    print(summary(document))
    if args.write:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
