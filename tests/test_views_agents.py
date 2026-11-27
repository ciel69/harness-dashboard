#!/usr/bin/env python3
"""Owner test for the `summary.agents` section (metrics-sections task 2).

    py -3 tests/test_views_agents.py

`.opencode/specs/metrics-sections/design.md` «`summary.agents`» is the contract:
one row per role, its profile files, its dispatches, the percentiles of a real
finish, its gates and the flags of requirement 1.5 - and the design's «Проверка»
1 is the fixture below: three roles, the expected flags (`G` unset at `total=0`,
`D` absent on a built-in `agent` entry and present on a profile file), and
`calls` with no store row.

`build_block` takes plain dicts - a snapshot-shaped object, the journal read and
the clock - so nothing here opens a store, a journal or a file. The live shape
(`--dump-state`) is pinned by `test_state_parity`; this file owns the rules.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import agents as agents_view  # noqa: E402
from harness.views import agents_flags as flags_view  # noqa: E402

NOW = "2026-11-27T12:00:00Z"


def profile(path, model=None, description=None, source="opencode", bytes_=900):
    """One `sources/profiles` row, as the reader shapes it."""
    return {"source": source, "path": path, "model": model, "bytes": bytes_,
            "skills": [], "description": description}


def dispatch(role, started, finished=None, exit_code=0, status="exited",
             task="repo/1", model=None, cost_rub=None, credits=None, dispatch_role="work"):
    """One journal `dispatches` row: a dispatch of `role` from `started` to `finished`.

    `role` is the section's role, which the journal keeps as the row's `agent`
    (a dispatch's own `role` column is only how the process was started).
    """
    return {"id": "%s-%s" % (role, started), "task_key": task, "role": dispatch_role,
            "agent": role, "runtime": None, "model": model, "started_at": started,
            "finished_at": finished, "exit_code": exit_code, "status": status,
            "credits": credits, "cost_rub": cost_rub}


def fact(session_id, agent, origin="interactive", cost_rub=None, tool_errors=0,
         last_event_at=None, model=None, parent=None):
    """One session fact, the four fields this section reads plus the resolver's."""
    return {"id": "opencode:%s" % session_id, "session_id": session_id,
            "agent": agent, "origin": origin, "parent_session_id": parent,
            "cost_rub": cost_rub, "tool_errors": tool_errors,
            "last_event_at": last_event_at or "2026-11-26T09:00:00Z",
            "model": model, "models": [model] if model else [],
            "liveness": "stale"}


def task(key, status):
    """One journal `tasks` row, as `load_db_state` hands it over."""
    return {"key": key, "status": status}


def gate(task_key, verdict, role="reviewer", started="2026-11-26T10:00:00Z",
         finished="2026-11-26T10:30:00Z"):
    """One journal `gates` row: no role column, only the task it judged."""
    return {"id": "g-%s-%s" % (task_key, verdict), "task_key": task_key,
            "role": role, "kind": "routine", "verdict": verdict,
            "started_at": started, "finished_at": finished}


def block(profiles=(), dispatches=(), gates=(), facts=(), journal_rows=(),
          tasks=(), now=NOW):
    """The section over the plain inputs, with the three roles of the design."""
    snapshot = SimpleNamespace(profiles={"profiles": list(profiles), "warnings": []},
                               session_facts={"sessions": list(facts), "warnings": []},
                               journal_sessions={"sessions": list(journal_rows),
                                                 "warnings": []})
    journal = {"dispatches": list(dispatches), "gates": list(gates),
               "tasks": list(tasks)}
    return agents_view.build_block(snapshot, journal, now)


def role(section, name):
    """One role's row of a section, or `None`."""
    return next((row for row in section["roles"] if row["name"] == name), None)


class ThreeRolesTests(unittest.TestCase):
    """The design's «Проверка» 1: three roles, their flags and an empty `calls`."""

    def section(self):
        profiles = [
            # A built-in `agent` entry: no description, and it is not a file.
            profile("opencode.jsonc:agent.backend", "plusvibe/deepseek-v4.1-flash-1017",
                    description=None),
            # A profile file: `agents/*.md` with one. `D` must not be raised for this.
            profile("agents/git-master.md:git-master", None, "git master"),
            # A `~/.kiro/agents/*.json` file with neither a model nor a description.
            profile("ui-polisher.json:ui-polisher", None, None, source="kiro"),
        ]
        return block(profiles, facts=[fact("ses_a", "backend")])

    def test_the_three_profiles_are_three_roles(self):
        section = self.section()
        self.assertEqual(section["windowDays"], 30)
        self.assertEqual([row["name"] for row in section["roles"]],
                         ["backend", "git-master", "ui-polisher"])

    def test_a_profile_row_carries_its_own_fields(self):
        backend = role(self.section(), "backend")
        self.assertEqual(backend["profiles"][0]["path"], "opencode.jsonc:agent.backend")
        self.assertEqual(backend["models"]["profile"],
                         "plusvibe/deepseek-v4.1-flash-1017")
        self.assertEqual(backend["models"]["used"], "plusvibe/deepseek-v4.1-flash-1017",
                         "no dispatches of the backend: the profile's model stands in")

    def test_g_is_never_set_at_zero_gates(self):
        for name in ("backend", "git-master", "ui-polisher"):
            with self.subTest(role=name):
                row = role(self.section(), name)
                self.assertEqual(row["gates"], {"approved": 0, "total": 0, "verdicts": {}})
                self.assertNotIn("G", row["flags"])

    def test_d_is_absent_on_a_built_in_agent_and_present_on_a_file(self):
        built_in = role(self.section(), "backend")
        self.assertNotIn("D", built_in["flags"],
                         "an `agent` block entry has no description by definition")
        kiro_file = role(self.section(), "ui-polisher")
        self.assertIn("D", kiro_file["flags"], "a `.json` profile file with no prose")
        self.assertIn("a profile file carries no description", kiro_file["reasons"])

    def test_m_is_raised_for_a_kiro_profile_with_no_model(self):
        kiro_file = role(self.section(), "ui-polisher")
        self.assertIn("M", kiro_file["flags"])

    def test_calls_are_empty_without_a_store_row(self):
        """No fact of a role means no `(model, caller)` pair, and never an error."""
        self.assertEqual(role(self.section(), "git-master")["calls"], [])


class DispatchTests(unittest.TestCase):
    """Requirement 1.3/1.4: the counts, the percentiles and the explicit failures."""

    def rows(self):
        return [
            # Two real finishes: 10 and 20 minutes, both a success.
            dispatch("backend", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z"),
            dispatch("backend", "2026-11-26T11:00:00Z", "2026-11-26T11:20:00Z"),
            # A real finish with a non-zero exit: an explicit failure.
            dispatch("backend", "2026-11-26T12:00:00Z", "2026-11-26T12:30:00Z",
                     exit_code=1, status="exited"),
            # A reconcile estimate: counted as a dispatch, never in a percentile.
            dispatch("backend", "2026-11-26T13:00:00Z", "2026-11-26T23:00:00Z",
                     exit_code=None, status="unknown"),
            # A crashed row whose exit code is unknown: a failure by its status.
            dispatch("backend", "2026-11-26T14:00:00Z", "2026-11-26T14:05:00Z",
                     exit_code=None, status="crashed"),
        ]

    def set_up(self):
        """The five rows, shared by the tests below."""
        return self.rows()

    def test_an_unknown_row_is_a_dispatch_but_not_a_percentile(self):
        row = role(block(dispatches=self.rows()), "backend")
        self.assertEqual(row["dispatches"], 5, "the `unknown` row is still a dispatch")
        self.assertEqual(row["p50Minutes"], 15.0,
                         "the median of 10, 20 and 30 minutes, never the estimate")
        self.assertEqual(row["p90Minutes"], 27.0,
                         "the three real finishes only, never the 10-hour estimate")

    def test_failed_counts_only_explicit_failures(self):
        row = role(block(dispatches=self.rows()), "backend")
        self.assertEqual(row["failed"], 2, "the non-zero exit and the crashed row")

    def test_a_null_exit_code_on_a_reconciled_row_is_not_a_failure(self):
        rows = [dispatch("backend", "2026-11-26T13:00:00Z", "2026-11-26T23:00:00Z",
                         exit_code=None, status="unknown")]
        self.assertEqual(role(block(dispatches=rows), "backend")["failed"], 0,
                         "`None != 0` is true in Python, so the test names it")

    def test_tasks_and_merged_are_counted_once_per_task(self):
        """`merged` is the journal's task status, never a dispatch's own status."""
        rows = self.rows() + [dispatch("backend", "2026-11-26T15:00:00Z",
                                       "2026-11-26T15:01:00Z", task="repo/2")]
        row = role(block(dispatches=rows, tasks=[task("repo/1", "merged")]), "backend")
        self.assertEqual(row["tasks"], 2)
        self.assertEqual(row["merged"], 1)

    def test_a_second_dispatch_on_the_same_task_does_not_double_merged(self):
        rows = [dispatch("backend", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z"),
                dispatch("backend", "2026-11-26T11:00:00Z", "2026-11-26T11:10:00Z"),
                dispatch("backend", "2026-11-26T12:00:00Z", "2026-11-26T12:10:00Z",
                         task="repo/2")]
        row = role(block(dispatches=rows,
                         tasks=[task("repo/1", "merged"), task("repo/2", "active")]),
                   "backend")
        self.assertEqual(row["tasks"], 2)
        self.assertEqual(row["merged"], 1)

    def test_an_exited_dispatch_never_counts_as_merged(self):
        rows = [dict(dispatch("backend", "2026-11-26T10:00:00Z",
                              "2026-11-26T10:10:00Z"), status="merged")]
        row = role(block(dispatches=rows), "backend")
        self.assertEqual(row["merged"], 0, "a dispatch's status is how the process ended")

    def test_rub_and_credits_are_summed_where_a_row_carries_one(self):
        rows = [dispatch("backend", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z",
                         task="repo/1", cost_rub=1.5, credits=2.0),
                dispatch("backend", "2026-11-26T11:00:00Z", "2026-11-26T11:10:00Z",
                         task="repo/2", cost_rub=2.25, credits=None),
                dispatch("backend", "2026-11-26T12:00:00Z", "2026-11-26T12:10:00Z",
                         task="repo/3", cost_rub=None, credits=None)]
        row = role(block(dispatches=rows), "backend")
        self.assertEqual(row["rub"], 3.75, "the sum of the rows that carry a cost_rub")
        self.assertEqual(row["credits"], 2.0, "the sum of the rows that carry credits")

    def test_rub_and_credits_are_null_when_no_row_carries_one(self):
        row = role(block(dispatches=self.rows()), "backend")
        self.assertIsNone(row["rub"], "an unpriced dispatch is null RUB, never 0")
        self.assertIsNone(row["credits"], "no credits row is null, never 0")

    def test_the_flags_f_and_s_need_the_sample(self):
        four = self.rows()[:4]
        row = role(block(dispatches=four), "backend")
        self.assertNotIn("F", row["flags"], "four dispatches are below the sample")

    def test_the_flags_f_and_s_fire_on_a_large_sample(self):
        # 8 dispatches: 5 share an identical 35-minute real finish, so the p90 is
        # 35 min, and 3 are failures (3/8 = 37.5%).
        rows = [dispatch("backend", "2026-11-2%dT10:00:00Z" % day,
                         "2026-11-2%dT10:35:00Z" % day) for day in range(1, 6)]
        rows += [dispatch("backend", "2026-11-26T1%d:00:00Z" % hour,
                          exit_code=1, status="exited") for hour in range(3)]
        row = role(block(dispatches=rows), "backend")
        self.assertEqual(row["p90Minutes"], 35.0)
        self.assertIn("F", row["flags"])
        self.assertIn("S", row["flags"])
        self.assertTrue(all(reason for reason in row["reasons"]),
                        "every flag names itself in words")
        self.assertEqual([flag for flag in row["flags"] if flag in ("F", "S")], ["F", "S"],
                         "the flags are printed in the `FLAGS` order")

    def test_dispatches_outside_the_window_are_not_the_role_s(self):
        old = dispatch("backend", "2026-09-01T10:00:00Z", "2026-09-01T10:10:00Z")
        row = role(block(dispatches=[old]), "backend")
        self.assertIsNone(row, "a profile-less, out-of-window role is not a role")


class GateTests(unittest.TestCase):
    """Requirement 1.5, `G`: approvals below half, and only above one gate.

    A gate is attributed through the task it judged: `gates.task_key` joins the
    dispatch that worked the task, and its `agent` is the role.
    """

    def rows(self):
        return [dispatch("reviewer", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z",
                         task="repo/1")]

    def test_g_fires_below_half_approvals(self):
        row = role(block(dispatches=self.rows(),
                         gates=[gate("repo/1", "APPROVED"),
                                gate("repo/1", "CHANGES REQUESTED"),
                                gate("repo/1", "CHANGES REQUESTED")]), "reviewer")
        self.assertEqual(row["gates"]["approved"], 1)
        self.assertEqual(row["gates"]["total"], 3)
        self.assertEqual(row["gates"]["verdicts"],
                         {"APPROVED": 1, "CHANGES REQUESTED": 2})
        self.assertIn("G", row["flags"])

    def test_g_stays_off_when_every_gate_approves(self):
        row = role(block(dispatches=self.rows(),
                         gates=[gate("repo/1", "APPROVED")]), "reviewer")
        self.assertEqual(row["gates"]["total"], 1)
        self.assertNotIn("G", row["flags"])

    def test_no_gate_means_no_g(self):
        row = role(block(dispatches=self.rows()), "reviewer")
        self.assertEqual(row["gates"], {"approved": 0, "total": 0, "verdicts": {}})
        self.assertNotIn("G", row["flags"])

    def test_a_work_dispatch_outweighs_the_gate_s_own_reviewer_row(self):
        """A `gate:routine` dispatch names the reviewer; the `work` one names the role."""
        rows = [dispatch("backend", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z",
                         task="repo/1", dispatch_role="work"),
                dispatch("reviewer", "2026-11-26T10:20:00Z", "2026-11-26T10:30:00Z",
                         task="repo/1", dispatch_role="gate:routine")]
        section = block(dispatches=rows, gates=[gate("repo/1", "CHANGES REQUESTED")])
        self.assertEqual(role(section, "backend")["gates"]["total"], 1)
        self.assertEqual(role(section, "reviewer")["gates"]["total"], 0)

    def test_a_gate_outside_the_window_is_not_evidence(self):
        """A gate is evidence about work in the window, so it is cut the same way."""
        rows = [dispatch("reviewer", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z",
                         task="repo/1")]
        row = role(block(dispatches=rows,
                         gates=[gate("repo/1", "CHANGES REQUESTED",
                                     started="2026-01-01T10:00:00Z",
                                     finished="2026-01-01T10:30:00Z")]), "reviewer")
        self.assertEqual(row["gates"]["total"], 0)
        self.assertNotIn("G", row["flags"])


class SessionTests(unittest.TestCase):
    """Requirement 1.6 and `calls[]`: one row per `(model, caller)`."""

    def test_calls_group_by_model_and_caller(self):
        facts = [
            fact("ses_a", "backend", cost_rub=2.0, model="m-1"),
            fact("ses_b", "backend", cost_rub=1.5, model="m-1"),
            fact("ses_c", "backend", origin="dispatch", cost_rub=None, model="m-1"),
        ]
        calls = role(block(facts=facts), "backend")["calls"]
        by_caller = {row["caller"]: row for row in calls}
        self.assertEqual(by_caller["owner"]["calls"], 2)
        self.assertEqual(by_caller["owner"]["rub"], 3.5)
        self.assertEqual(by_caller["conductor"]["calls"], 1)
        self.assertIsNone(by_caller["conductor"]["rub"], "an unpriced fact is null RUB")
        self.assertIsNone(by_caller["owner"]["credits"], "no credits row: null")

    def test_a_subagent_names_its_parent_s_agent(self):
        facts = [
            fact("ses_parent", "build"),
            fact("ses_child", "reviewer", origin="subagent", parent="opencode:ses_parent"),
        ]
        callers = {row["caller"] for row in role(block(facts=facts), "reviewer")["calls"]}
        self.assertEqual(callers, {"owner (via build)"})

    def test_a_failed_dispatch_counts_a_failed_call(self):
        """Requirement 1.4's failure rule, per `(model, caller)` pair."""
        crash = dispatch("backend", "2026-11-26T10:00:00Z", "2026-11-26T10:05:00Z",
                         exit_code=1, status="exited")
        crash["id"] = "d-1"
        rows = [fact("ses_a", "backend", origin="dispatch", model="m-1"),
                fact("ses_b", "backend", model="m-1")]
        rows[0]["dispatch_id"] = "d-1"
        calls = role(block(dispatches=[crash], facts=rows), "backend")["calls"]
        by_caller = {row["caller"]: row for row in calls}
        self.assertEqual(by_caller["conductor"]["failed"], 1)
        self.assertEqual(by_caller["owner"]["failed"], 0,
                         "an interactive session has no dispatch to fail")

    def test_tool_errors_per_session_is_the_measured_average(self):
        facts = [fact("ses_a", "backend", tool_errors=2),
                 fact("ses_b", "backend", tool_errors=0),
                 fact("ses_c", "backend", tool_errors=1)]
        self.assertEqual(role(block(facts=facts), "backend")["toolErrorsPerSession"], 1.0)

    def test_t_fires_at_half_a_tool_error_per_session(self):
        facts = [fact("ses_a", "backend", tool_errors=3), fact("ses_b", "backend", tool_errors=0)]
        row = role(block(facts=facts), "backend")
        self.assertIn("T", row["flags"])
        self.assertEqual(row["toolErrorsPerSession"], 1.5)

    def test_last_used_is_the_newest_session_stamp(self):
        facts = [fact("ses_a", "backend", last_event_at="2026-11-20T09:00:00Z"),
                 fact("ses_b", "backend", last_event_at="2026-11-26T09:00:00Z")]
        self.assertEqual(role(block(facts=facts), "backend")["lastUsed"],
                         "2026-11-26T09:00:00Z")

    def test_a_dispatch_with_no_session_row_is_still_use(self):
        """Kiro, or a launcher without a transcript: the dispatch's start is use."""
        rows = [dispatch("kiro-worker", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z")]
        row = role(block(dispatches=rows), "kiro-worker")
        self.assertEqual(row["lastUsed"], "2026-11-26T10:00:00Z")
        self.assertNotIn("U", row["flags"], "a used role is never flagged unused")

    def test_last_used_is_the_later_of_the_session_and_the_dispatch(self):
        facts = [fact("ses_a", "backend", last_event_at="2026-11-20T09:00:00Z")]
        rows = [dispatch("backend", "2026-11-25T10:00:00Z", "2026-11-25T10:10:00Z")]
        self.assertEqual(role(block(dispatches=rows, facts=facts), "backend")["lastUsed"],
                         "2026-11-25T10:00:00Z")

    def test_u_fires_when_the_role_was_not_used_in_the_window(self):
        facts = [fact("ses_a", "backend", last_event_at="2026-10-01T09:00:00Z")]
        row = role(block(facts=facts), "backend")
        self.assertIsNone(row, "an old, profile-less role is outside the window")
        row = role(block([profile("agents/backend.md:backend", None, "backend")],
                         facts=facts), "backend")
        self.assertIn("U", row["flags"])


class ProfileFlagTests(unittest.TestCase):
    """`H` over the prompt bytes, and `D` only on a profile *file*."""

    def test_h_fires_above_24_kib(self):
        big = profile("agents/big.md:big", None, "big", bytes_=24 * 1024 + 1)
        self.assertIn("H", role(block([big]), "big")["flags"])
        small = profile("agents/small.md:small", None, "small", bytes_=24 * 1024)
        self.assertNotIn("H", role(block([small]), "small")["flags"])

    def test_a_built_in_agent_with_a_model_has_no_message_flag(self):
        built_in = profile("opencode.jsonc:agent.worker", "m-1", None)
        flags = role(block([built_in]), "worker")["flags"]
        self.assertNotIn("M", flags, "`M` is the Kiro profile's flag")

    def test_an_opencode_config_file_key_is_not_a_profile_file(self):
        """`opencode.jsonc:agents.x` is a config entry, not a file: no `D`."""
        self.assertFalse(flags_view.is_profile_file({"path": "opencode.jsonc:agents.x"}))
        self.assertTrue(flags_view.is_profile_file({"path": "agents/x.md:x"}))
        self.assertTrue(flags_view.is_profile_file({"path": "x.json:x"}))


class EmptyTests(unittest.TestCase):
    """A build with no profiles, dispatches or facts is the documented empty state."""

    def test_an_empty_build_is_an_empty_role_list(self):
        self.assertEqual(block(), {"windowDays": 30, "roles": []})


if __name__ == "__main__":
    unittest.main(verbosity=2)
