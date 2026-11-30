#!/usr/bin/env python3
"""Owner test for the TTFT probe and the artifact it writes (spec R1).

    py -3 tests/test_ttft_probe.py

The live store is never opened here: each test builds a synthetic
`session_message` table (`tests/fixtures/opencode_store.py`) and points the
probe at it. Four properties: the `TtftMeasured` shape with an untouched
catalog and `--write` as the only writer, the arithmetic and the sample, and the
two honest empty states (no stamped message, no store at all).
Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
for path in (str(ROOT), str(FIXTURES)):
    if path not in sys.path:
        sys.path.insert(0, path)

import opencode_store  # noqa: E402

PROBE = ROOT / "scripts" / "otel-ttft-probe.py"
SERIES_MAP = ROOT / "ops" / "otel" / "series-map.json"
PROVENANCE = {"measured", "estimated"}


def probe_module():
    """The probe as a fresh module, so `main` takes the fixture store."""
    spec = importlib.util.spec_from_file_location("otel_ttft_probe", PROBE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def messages(delays, created=1794000000000):
    """Assistant rows whose `firstToken - created` is each delay.

    `None` leaves the stamp out; a negative delay writes `firstToken` before
    `created`, which the probe drops as a recording defect.
    """
    rows = []
    for index, delay in enumerate(delays):
        first = None if delay is None else created + index * 10000 + delay
        rows.append(opencode_store.assistant(
            "m-%d" % index, opencode_store.tokens(out=1), created + index * 10000,
            first_token=first))
    return rows


class ProbeCase(unittest.TestCase):
    """A temp store and a temp artifact path per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "opencode.db"
        self.out = self.root / "ttft-measured.json"

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, delays):
        return opencode_store.build(
            self.store, [{"id": "ses_a", "directory": None, "messages": messages(delays)}])

    def run_probe(self, *extra):
        """`main` on the fixture store; returns (exit code, stdout)."""
        argv = ["--store", str(self.store), "--out", str(self.out)] + list(extra)
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(io.StringIO()):
            code = probe_module().main(argv)
        return code, captured.getvalue()

    def artifact(self):
        return json.loads(self.out.read_text(encoding="utf-8"))


class ArtifactShapeTests(ProbeCase):
    def test_write_gives_the_measured_shape_and_leaves_the_catalog_alone(self):
        """One `opencode` row, P2 provenance, integer numbers, untouched catalog."""
        self.build([1000, 2000, 3000])
        before = SERIES_MAP.read_bytes()
        self.assertEqual(self.run_probe("--write")[0], 0)
        document = self.artifact()
        self.assertTrue(document["measuredAt"].endswith("Z"))
        self.assertEqual(document["sample"],
                         {"kind": "newest-assistant-messages", "limit": 400, "kept": 3})
        self.assertEqual(len(document["runtimes"]), 1)
        row = document["runtimes"][0]
        self.assertEqual((row["runtime"], row["mechanism"], row["source"]),
                         ("opencode", "firstToken-created",
                          "store:opencode.db/session_message"))
        self.assertIn(row["provenance"], PROVENANCE)
        self.assertEqual((row["n"], row["p50"], row["p90"]), (3, 2000, 2800))
        self.assertIsInstance(row["p50"], int)
        self.assertIsInstance(row["p90"], int)
        self.assertEqual(SERIES_MAP.read_bytes(), before)

    def test_without_write_nothing_reaches_the_disk(self):
        """A run without `--write` prints a summary and creates no file."""
        self.build([1000])
        code, summary = self.run_probe()
        self.assertEqual(code, 0)
        self.assertIn("opencode", summary)
        self.assertFalse(self.out.exists())


class ArithmeticTests(ProbeCase):
    def test_gaps_are_integer_milliseconds_and_defects_are_dropped(self):
        """`<= 0` gaps and missing stamps are dropped; `kept` counts what entered."""
        self.build([1000, 2000, 3000, 0, -500, None])
        self.assertEqual(self.run_probe("--write")[0], 0)
        document = self.artifact()
        self.assertEqual(document["sample"]["kept"], 3)
        self.assertEqual((document["runtimes"][0]["n"], document["runtimes"][0]["p50"],
                          document["runtimes"][0]["p90"]), (3, 2000, 2800))

    def test_limit_takes_the_newest_messages(self):
        """`--limit` narrows the sample to the newest rows and stamps both fields."""
        self.build([1000, 2000, 3000, 4000, 5000])
        self.assertEqual(self.run_probe("--write", "--limit", "2")[0], 0)
        document = self.artifact()
        self.assertEqual(document["sample"],
                         {"kind": "newest-assistant-messages", "limit": 2, "kept": 2})
        self.assertEqual(document["runtimes"][0]["p50"], 4500)


class EmptyAndMissingStoreTests(ProbeCase):
    def test_no_stamped_message_gives_no_row_rather_than_zero(self):
        """`runtimes` is empty: no sample is the absence of a row, never `p50: 0`."""
        self.build([None, None])
        self.assertEqual(self.run_probe("--write")[0], 0)
        document = self.artifact()
        self.assertEqual((document["sample"]["kept"], document["runtimes"]), (0, []))

    def test_missing_store_exits_one_and_writes_nothing(self):
        """The path is named on stderr, the exit code is 1, no artifact appears."""
        missing = self.root / "absent.db"
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            code = probe_module().main(
                ["--store", str(missing), "--out", str(self.out), "--write"])
        self.assertEqual(code, 1)
        self.assertIn(str(missing), stderr.getvalue())
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
