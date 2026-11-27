#!/usr/bin/env python3
"""Owner test for the caller resolver and `byCaller` (metrics-caller 1 + 2).

    py -3 tests/test_views_sessions.py

`.opencode/specs/metrics-caller/design.md` is the contract: "Индекс" (a full id
always wins, a short id is a `set` and only from the facts), "Резолв" (a
subagent names its parent's agent, `owner (via <agent>)` when that parent was
interactive and `<agent> (role call)` otherwise; a parent with no agent, a
missing one and a collided short id are all `unknown`) and "Форма" (`byCaller`
additive beside `byOrigin`, every origin printed, the sum equal to `count`).

Every case is hermetic: `build_sessions_block` takes plain dicts, so nothing
opens a store, a journal or a file. `tests/test_sessions_origin.py` owns the
block's `byOrigin`/liveness/repo numbers; this file owns the caller keys, so it
builds the smallest fact list each case needs and nothing else.

Stdlib only, no network, no writes.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views.sessions import (  # noqa: E402
    ORIGINS, build_sessions_block, caller_of)


def fact(id, origin, agent=None, parent=None):
    """One session fact as `sources/sessions.read_session_facts` shapes it.

    Only the four fields the resolver reads are filled: an id, an origin, the
    session's own agent, and the parent id (the fact's field is
    `parent_session_id` - there is no `parent` key).
    """
    return {"id": id, "origin": origin, "agent": agent,
            "parent_session_id": parent}


def facts(*rows):
    """The read's own shape: `{"sessions": [...], "warnings": []}`."""
    return {"sessions": list(rows), "warnings": []}


class ResolverTests(unittest.TestCase):
    """The five fixtures of the design, one behaviour each."""

    def block(self, rows, journal=None):
        return build_sessions_block(facts(*rows), journal or {"sessions": []})

    def test_an_interactive_parent_says_owner_via_its_agent(self):
        """The design's first case: parent `interactive`, agent `build`."""
        block = self.block([
            fact("opencode:ses_a", "subagent", "build", parent="opencode:ses_b"),
            fact("opencode:ses_b", "interactive", "build"),
        ])
        self.assertEqual(block["byCaller"]["owner (via build)"], 1)
        self.assertEqual(block["callerStats"], {"missing": 0, "ambiguous": 0})

    def test_a_dispatch_parent_says_role_call(self):
        """Parent `dispatch`: the agent's work is a role call, not the owner."""
        block = self.block([
            fact("opencode:ses_a", "subagent", "conductor", parent="opencode:ses_b"),
            fact("opencode:ses_b", "dispatch", "conductor"),
        ])
        self.assertEqual(block["byCaller"]["conductor (role call)"], 1)

    def test_a_missing_parent_is_unknown_and_counted(self):
        """No parent at all: `unknown`, and `callerStats.missing` is one."""
        block = self.block([fact("opencode:ses_a", "subagent", "build",
                                 parent="opencode:ses_gone")])
        self.assertEqual(block["byCaller"]["unknown"], 1)
        self.assertEqual(block["callerStats"]["missing"], 1)

    def test_a_collided_short_id_is_unknown_and_counted(self):
        """Two runtimes share a short id: never "the first one", `ambiguous`."""
        block = self.block([
            fact("opencode:ses_a", "subagent", "build", parent="ses_x"),
            fact("opencode:ses_x", "interactive", "build"),
            fact("kiro:ses_x", "interactive", "kiro-pilot"),
        ])
        self.assertEqual(block["byCaller"]["unknown"], 1)
        self.assertEqual(block["callerStats"]["ambiguous"], 1)

    def test_a_parent_with_no_agent_is_unknown(self):
        """`agent is None` is `unknown`, never the string `None (role call)`."""
        block = self.block([
            fact("opencode:ses_a", "subagent", "build", parent="opencode:ses_b"),
            fact("opencode:ses_b", "interactive", None),
        ])
        self.assertEqual(block["byCaller"]["unknown"], 1)
        self.assertNotIn("None (role call)", block["byCaller"])
        self.assertNotIn("owner (via None)", block["byCaller"])

    def test_a_full_id_wins_over_a_short_collision(self):
        """A parent given in full form resolves even when its short id collides."""
        block = self.block([
            fact("opencode:ses_a", "subagent", "build", parent="opencode:ses_x"),
            fact("opencode:ses_x", "interactive", "build"),
            fact("kiro:ses_x", "interactive", "kiro-pilot"),
        ])
        self.assertEqual(block["byCaller"]["owner (via build)"], 1)
        self.assertEqual(block["callerStats"]["ambiguous"], 0)

    def test_a_journal_row_resolves_a_runtime_outside_the_store(self):
        """Kiro's parent lives only in the journal: its full id resolves."""
        journal = {"sessions": [{"id": "kiro:ses_k", "agent": "kiro-pilot",
                                 "origin": "interactive"}]}
        block = self.block([fact("opencode:ses_a", "subagent", "build",
                                 parent="kiro:ses_k")], journal)
        self.assertEqual(block["byCaller"]["owner (via kiro-pilot)"], 1)

    def test_the_facts_win_over_the_journal_row(self):
        """A key the facts own is not overwritten by the journal (`setdefault`)."""
        journal = {"sessions": [{"id": "opencode:ses_b", "agent": "kiro-pilot",
                                 "origin": "dispatch"}]}
        block = self.block([
            fact("opencode:ses_a", "subagent", "build", parent="ses_b"),
            fact("opencode:ses_b", "interactive", "build"),
        ], journal)
        self.assertEqual(block["byCaller"]["owner (via build)"], 1)
        self.assertNotIn("kiro-pilot (role call)", block["byCaller"])

    def test_the_four_origins_that_name_themselves(self):
        """`interactive`/`dispatch`/`automation`/`probe`, and anything else unknown."""
        stats = {"missing": 0, "ambiguous": 0}
        self.assertEqual(caller_of(fact("a", "interactive"), {}, {}, stats), "owner")
        self.assertEqual(caller_of(fact("a", "dispatch"), {}, {}, stats), "conductor")
        self.assertEqual(caller_of(fact("a", "automation"), {}, {}, stats), "automation")
        self.assertEqual(caller_of(fact("a", "probe"), {}, {}, stats), "probe")
        self.assertEqual(caller_of(fact("a", "mystery"), {}, {}, stats), "unknown")
        self.assertEqual(stats, {"missing": 0, "ambiguous": 0})


class CallerShapeTests(unittest.TestCase):
    """The block's shape (task 2): additive, every origin, the sum is `count`."""

    def setUp(self):
        self.block = build_sessions_block(facts(
            fact("opencode:ses_owner", "interactive", "build"),
            fact("opencode:ses_sub", "subagent", "build",
                 parent="opencode:ses_owner"),
            fact("opencode:ses_disp", "dispatch", "conductor"),
            fact("opencode:ses_auto", "automation", "scheduler"),
            fact("opencode:ses_probe", "probe", "probe"),
            fact("opencode:ses_orphan", "subagent", "build",
                 parent="opencode:ses_gone"),
        ))

    def test_by_caller_sums_to_count(self):
        """Every row names exactly one caller: no double count, no drop."""
        self.assertEqual(sum(self.block["byCaller"].values()), self.block["count"])
        self.assertEqual(self.block["count"], 6)

    def test_every_origin_is_a_key(self):
        """`automation`, `probe` and `unknown` are printed even when they are zero."""
        for name in ("automation", "probe", "unknown"):
            self.assertIn(name, self.block["byCaller"])
        self.assertEqual(self.block["byCaller"]["automation"], 1)
        self.assertEqual(self.block["byCaller"]["probe"], 1)

    def test_an_empty_read_still_prints_the_three_always_keys(self):
        """A run with no sessions answers zero rows, not missing keys."""
        block = build_sessions_block(facts())
        self.assertEqual(block["byCaller"],
                         {"automation": 0, "probe": 0, "unknown": 0})
        self.assertEqual(block["callerStats"], {"missing": 0, "ambiguous": 0})
        self.assertEqual(block["count"], 0)

    def test_by_origin_is_the_old_value(self):
        """`byOrigin` is not recomputed from the callers: it keeps all five keys."""
        self.assertEqual(set(self.block["byOrigin"]), set(ORIGINS))
        self.assertEqual(sum(self.block["byOrigin"].values()), self.block["count"])

    def test_the_keys_print_in_the_origins_order(self):
        """`owner`, then the subagent rows, then dispatch, then the rest."""
        keys = list(self.block["byCaller"])
        self.assertEqual(keys[0], "owner")
        self.assertLess(keys.index("owner (via build)"), keys.index("conductor"))
        self.assertEqual(keys[-1], "unknown")

    def test_the_facts_alone_render_as_before(self):
        """A caller passing only the facts (no journal rows) still works."""
        block = build_sessions_block(facts(fact("opencode:ses_a", "interactive")))
        self.assertEqual(block["byCaller"]["owner"], 1)
        self.assertEqual(block["count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
