#!/usr/bin/env python3
"""Owner test for the analyst's proposals: `sources/proposals.py` and `views/proposals.py`.

    py -3 tests/test_proposals.py

Requirement 10.6-10.8 of `telemetry-plane`: a proposal carries numbers, and one
without a number is **rejected** - visibly, not dropped. Stdlib only, no network.
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources import proposals  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.views import proposals as proposals_view  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "state-dir"
SECTION = "## %s\nObservation: %s\nFile: agents/x.md\nChange: edit it\nEffect: better\n"


def load(directory):
    return proposals.load_proposals(SourceCache(), str(directory))


class ProposalTests(unittest.TestCase):
    def test_a_proposal_with_numbers_is_proposed_and_keeps_its_fields(self):
        row = [p for p in load(FIXTURE).data if p["hasNumbers"]][0]
        self.assertEqual((row["status"], row["date"], row["agent"]), ("proposed", "2026-11-18", "analyst"))
        self.assertEqual(row["file"], "agents/reviewer.md")
        self.assertEqual(len(row["numbers"]), 2)
        self.assertIn("5%", row["effect"])

    def test_a_proposal_without_a_number_is_rejected_not_hidden(self):
        rows = load(FIXTURE).data
        bad = [p for p in rows if not p["hasNumbers"]]
        self.assertEqual(len(bad), 1)
        self.assertEqual((bad[0]["status"], bad[0]["rejected"]), ("rejected", "no-numbers"))
        block = proposals_view.build_proposals_block(rows)
        self.assertEqual(block["counts"], {"proposed": 1, "active": 1, "rejected": 1})
        self.assertEqual(block["numberless"], 1)

    def test_an_identifier_is_not_a_figure_and_a_declared_status_cannot_override(self):
        for text in ("rp-12-2e is slow", "model v4 is slow", "tp-19"):
            self.assertFalse(proposals.has_figure(text), text)
        for text in ("34% of 12 sessions", "7,8 min", "p90 8.5"):
            self.assertTrue(proposals.has_figure(text), text)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / proposals.PROPOSALS_DIR
            folder.mkdir()
            (folder / "2026-11-20-a.md").write_text(
                (SECTION % ("no figure", "it is slow")) + "Status: active\n", encoding="utf-8")
            self.assertEqual(load(tmp).data[0]["status"], "rejected")

    def test_a_proposal_carries_its_window_and_advances_to_active_with_the_acceptance_date(self):
        by_status = {p["status"]: p for p in load(FIXTURE).data}
        self.assertEqual(by_status["proposed"]["window"], {"from": "2026-11-04", "to": "2026-11-18"})
        self.assertIsNone(by_status["proposed"]["acceptedAt"], "a proposal not accepted has no date")
        self.assertIsNone(by_status["rejected"]["window"], "a window is never guessed from the file's date")
        self.assertEqual((by_status["active"]["acceptedAt"], by_status["active"]["window"]["to"]),
                         ("2026-11-18", "2026-11-17"))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / proposals.PROPOSALS_DIR
            folder.mkdir()
            body = (SECTION % ("34% slower", "34% of 12 sessions")) + "Window: 2026-11-20\n"
            (folder / "2026-11-21-a.md").write_text(body + "Accepted: 2026-11-21\n", encoding="utf-8")
            (folder / "2026-11-20-a.md").write_text(body + "Status: active\n", encoding="utf-8")
            rows = {p["date"]: p for p in load(tmp).data}
        self.assertEqual((rows["2026-11-21"]["status"], rows["2026-11-21"]["acceptedAt"]), ("active", "2026-11-21"))
        self.assertEqual((rows["2026-11-20"]["status"], rows["2026-11-20"]["acceptedAt"]), ("active", None))
        self.assertEqual(rows["2026-11-20"]["window"], {"from": "2026-11-20", "to": "2026-11-20"})
    def test_the_older_ledger_file_is_read_and_an_absent_one_is_an_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = load(tmp)
            self.assertEqual((empty.data, empty.present), ([], False))
            (Path(tmp) / proposals.PROPOSALS_LEGACY_FILE).write_text(
                "# t\n\n## task-over-30min - 30 case(s)\n\nEvidence:\n  - `a/b` - 107,8 min\n\n"
                "Proposal: add a stop rule\n\nProbe: rerun\n", encoding="utf-8")
            row = load(tmp).data[0]
        self.assertTrue(row["hasNumbers"])
        self.assertEqual((row["change"], row["measure"], row["file"]), ("add a stop rule", "rerun", None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
