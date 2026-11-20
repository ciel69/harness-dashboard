"""The command line: `--dump-state` and the reference clock, then the carrier's own main.

Until W4 the server itself is still `_legacy/serve_core.main`, so every flag it has
today keeps its today's meaning. The only additions are `--dump-state`, which prints
one JSON object for a state directory and exits without opening a port, and `--now`,
the reference clock that makes that dump repeatable.
"""
import argparse
import datetime as dt
import json
import os
import sys

from harness.config import DEFAULT_EVALS, DEFAULT_STATE_DIR, PRICING_FILE
from _legacy import serve_core


def parse_now(value):
    """`2026-11-20T12:00:00Z`, a naive ISO-8601 stamp or `None` -> aware UTC datetime.

    The carrier's builders already accept a `datetime` or a `date`; this returns an
    aware UTC `datetime` (or `None` for "use the real clock"), so a naive input is read
    as UTC rather than as local time.
    """
    if not value:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    moment = dt.datetime.fromisoformat(text)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def dump_state(state_dir, evals, pricing, now):
    """One JSON object for `state_dir`, on stdout, and never a port."""
    paths = serve_core.resolve_paths(os.path.abspath(state_dir), os.path.abspath(evals),
                                     pricing)
    # The CLI is not a server: `allowRun` must not come from whatever the handler
    # global happens to hold (design.md, "Паритет").
    serve_core.DashboardHandler.allow_run = False
    state = serve_core.build_state(paths, now=parse_now(now))
    payload = json.dumps(state, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    # UTF-8 whatever the console codepage is: the board carries `→` and Cyrillic, and
    # the contract says UTF-8, not "whatever this terminal happens to be".
    stream = getattr(sys.stdout, "buffer", None)
    if stream is None:
        sys.stdout.write(payload)
    else:
        stream.write(payload.encode("utf-8"))
        stream.flush()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="serve.py",
        description="Read-only dashboard for the harness feedback loop (stdlib only).")
    parser.add_argument("--port", type=int, default=8787, help="port (default 8787)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--state-dir", default=DEFAULT_STATE_DIR,
                        help="directory holding harness-ledger.jsonl, harness-rules.jsonl "
                             "and harness-reviews/ (default %s)" % DEFAULT_STATE_DIR)
    parser.add_argument("--evals", default=DEFAULT_EVALS,
                        help="eval runs JSONL (default %s)" % DEFAULT_EVALS)
    parser.add_argument("--credits-pricing", metavar="PATH",
                        help="Kiro price file to value credits with "
                             "(default <state-dir>/%s)" % PRICING_FILE)
    parser.add_argument("--no-run", action="store_true",
                        help="disable eval runs from the page (POST /api/eval-run)")
    parser.add_argument("--selftest", action="store_true",
                        help="parse every source, print counts, exit non-zero on a problem")
    parser.add_argument("--selftest-overhead", metavar="FIXTURE",
                        help="check the overhead contract against a JSONL fixture "
                             "(one line per property, exit non-zero on a failure)")
    parser.add_argument("--dump-state", metavar="DIR",
                        help="print the /api/state payload for DIR as one JSON object and exit")
    parser.add_argument("--now", metavar="ISO8601",
                        help="reference clock for --dump-state (default: the real UTC clock)")
    args = parser.parse_args(argv)

    if args.dump_state:
        return dump_state(args.dump_state, args.evals, args.credits_pricing, args.now)

    # Everything else - the server, --selftest, --selftest-overhead, --no-run - is the
    # carrier's untouched main, given the very argv this parser already accepted.
    return serve_core.main(argv)
