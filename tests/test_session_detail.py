"""Owner test for `views/session_detail.py` (telemetry-plane 15): `py -3 tests/test_session_detail.py`."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from harness.views.session_detail import build_detail  # noqa: E402


def span(sid, kind, n, parent=None, **extra):
    return dict({"span_id": sid, "session_id": "s1", "kind": kind, "ordinal": n,
                 "parent_span_id": parent}, **extra)


FACT = {"id": "s1", "started_at": "2026-11-01T00:00:00Z", "dispatch_id": "d1", "liveness": "stale"}
SPANS = [span("t1", "turn", 1, tokens_in=10, ttft_ms=None, ttft_kind="none"),
         span("x1", "tool", 2, "t1", tool_name="edit", tool_ok=0, status="error", duration_ms=7),
         span("x2", "tool", 3, "t1", tool_name="read", tool_ok=1, duration_ms=None)]


class SessionDetailTests(unittest.TestCase):
    def build(self, spans, dispatches=()):
        return build_detail([FACT], spans, list(dispatches))["items"][0]

    def test_tree_copies_span_numbers_and_names_failures(self):
        item = self.build(SPANS)
        turn = item["turns"][0]
        self.assertEqual([t["span_id"] for t in turn["tools"]], ["x1", "x2"])
        self.assertEqual(turn["tokens_in"], 10)
        self.assertIsNone(turn["tokens_out"])      # missing stays None, never 0
        self.assertIsNone(turn["tools"][1]["duration_ms"])
        self.assertEqual(item["tool_errors_spans"], {"count": 1, "names": [{"tool_name": "edit", "count": 1}]})
        self.assertEqual(item["absent_kinds"], ["interaction"])

    def test_no_tool_spans_is_not_zero_errors(self):
        item = self.build([])
        self.assertIsNone(item["tool_errors_spans"]["count"])
        self.assertEqual(item["absent_kinds"], ["turn", "tool", "interaction"])

    def test_claim_is_separate_and_only_when_claimed(self):
        claim = {"capability": "claimed", "values": {"files_changed": 4}}
        self.assertEqual(self.build([], [{"id": "d1", "claim": claim}])["claimed"], claim)
        self.assertEqual(self.build([], [{"id": "d1", "claim": None}])["claim_state"], "no-claim")
        self.assertEqual(self.build([])["claim_state"], "dispatch-unknown")


if __name__ == "__main__":
    unittest.main()
