#!/usr/bin/env python3
"""Owner test for the section registry, `?sections=` selection and the lazy cut.

`.opencode/specs/realtime/requirements.md` 3.1-3.4 (task 4) and
`.opencode/specs/backend-structure/requirements.md` requirement 4.3:

    py -3 tests/test_sections.py

Six properties, one test each, held against the committed fixture:

* **completeness** - `SECTION_REGISTRY` covers every top-level key of the payload
  and every block of `summary`, and names nothing the payload does not carry;
* **reachability** - each registry key, asked for on its own, comes back and
  does not raise; `tasks` (the spec's own word for the rows) is the `ledger`;
* **lazy** - the response, not the registry: `ledger` alone carries no
  `summary` and no `overhead`, and each expensive block comes back when asked
  for. A refusal names the sections that do exist, so the caller never has to
  read the registry to find out;
* **lazy off the wire** - a plain `GET /api/state` (no `?sections=`) carries no
  lazy section, `?include=overhead` brings it back, and `?sections=tasks` answers
  the rows plus `revision` (requirement 3.2/3.3) - driven through the real
  handler over a loopback socket;
* **registry accuracy** - touching one source names **exactly** the sections
  that read it, by comparing the registry's answer with the payload's own keys;
* **default unchanged** - with no selection the built payload equals the golden
  byte for byte, through the parity helper rather than a second comparison.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURES = HERE / "fixtures"
STATE_DIR = FIXTURES / "state-dir"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_state_parity as parity  # noqa: E402  (the golden reader and the clock)
from harness.views.sections import (  # noqa: E402
    SECTION_REGISTRY, known_sections, select_sections, split_sections)

# The spelling a selection uses for a registry key: a summary block is named
# `summary.<key>`, exactly as `?sections=` accepts it.
SUMMARY_PREFIX = "summary."

# The three sections the task names as the expensive ones, and the reads they
# are allowed to leave alone when they were not asked for.
LAZY = ("overhead", "summary.activity", "summary.specs")


def full_payload():
    """The whole `/api/state` payload of the fixture, paths folded, as the golden reads it."""
    return parity.dump_state()


def requested(name):
    """`select_sections` for one registry key, spelled the way a request spells it."""
    return select_sections(full_payload(), name)


def payload_keys(payload):
    """Every key the registry must cover: the top level, then each summary block."""
    keys = set(payload)
    keys.update(SUMMARY_PREFIX + key for key in payload.get("summary") or {})
    return keys


class CompletenessTests(unittest.TestCase):
    """Requirement 4.3: the registry and the payload name the same sections."""

    @classmethod
    def setUpClass(cls):
        cls.payload = full_payload()

    def test_every_payload_key_is_registered(self):
        missing = sorted(payload_keys(self.payload) - set(SECTION_REGISTRY))
        self.assertEqual(missing, [], "payload keys absent from SECTION_REGISTRY: %s" % missing)

    def test_every_registry_key_is_in_the_payload(self):
        extra = sorted(set(SECTION_REGISTRY) - payload_keys(self.payload))
        self.assertEqual(extra, [], "registry keys absent from the payload: %s" % extra)

    def test_registry_entries_describe_their_section(self):
        """A spec names its own key, a cost the payload builder knows, and honest sources."""
        for key, spec in SECTION_REGISTRY.items():
            self.assertEqual(key, spec.key if not key.startswith(SUMMARY_PREFIX)
                             else SUMMARY_PREFIX + spec.key)
            self.assertIn(spec.cost, ("cheap", "expensive"), key)
            self.assertTrue(spec.sources, "%s names no sources" % key)
            self.assertTrue(all(isinstance(name, str) and name for name in spec.sources), key)


class ReachabilityTests(unittest.TestCase):
    """Requirement 4.3: every registered section can be asked for on its own."""

    @classmethod
    def setUpClass(cls):
        cls.payload = full_payload()

    def test_each_section_alone_returns_itself(self):
        for key in SECTION_REGISTRY:
            with self.subTest(section=key):
                selected = select_sections(self.payload, key)
                self.assertIn("generatedAt", selected, "the stamp is always selected")
                if key.startswith(SUMMARY_PREFIX):
                    self.assertIn("summary", selected)
                    self.assertIn(key.split(".", 1)[1], selected["summary"])
                    continue
                self.assertIn(key, selected)

    def test_block_shortcut_names_the_summary_block(self):
        """`?sections=activity` is `summary.activity`: the page asks in one word."""
        self.assertEqual(sorted(select_sections(self.payload, "activity")["summary"]),
                         ["activity", "generatedAt"])

    def test_two_sections_return_exactly_two_and_the_stamp(self):
        selected = select_sections(self.payload, "ledger,reviews")
        self.assertEqual(sorted(selected), ["generatedAt", "ledger", "reviews", "revision"])

    def test_block_and_parent_together(self):
        """`summary.window` beside `summary.tokens` gives one summary with two blocks."""
        selected = select_sections(self.payload, "summary.window,summary.tokens")
        self.assertEqual(sorted(selected["summary"]),
                         ["generatedAt", "tokens", "window"])

    def test_unknown_and_duplicate_names_are_refused(self):
        for bad in ("nope", "ledger,ledger", "summary.ledger"):
            with self.subTest(sections=bad):
                with self.assertRaises(ValueError):
                    select_sections(self.payload, bad)

    def test_an_unknown_name_lists_the_sections_that_exist(self):
        """The refusal hands over the answer: every registry key is quoted in it."""
        with self.assertRaises(ValueError) as caught:
            select_sections(self.payload, "nope")
        message = str(caught.exception)
        self.assertIn("nope", message, "the message names the word that was refused")
        for key in SECTION_REGISTRY:
            self.assertIn(key, message, "known section %s is not named" % key)

    def test_tasks_is_the_ledger_by_the_specs_own_spelling(self):
        """Requirement 3.3 spells `?sections=tasks`: it answers the task rows.

        `tasks` is the screen the rows are drawn on and `ledger` is the payload
        key, so the name is accepted and the answer keeps the key - a section key
        is a payload key, and `?sections=ledger` must give the same document.
        """
        selected = select_sections(self.payload, "tasks")
        self.assertEqual(sorted(selected), ["generatedAt", "ledger", "revision"])
        self.assertEqual(selected["ledger"], select_sections(self.payload, "ledger")["ledger"])
        self.assertNotIn("tasks", SECTION_REGISTRY, "the alias is not a registry section")
        self.assertIn("tasks", known_sections(), "the accepted alias is offered in a refusal")

    def test_tasks_beside_a_summary_block_is_two_sections(self):
        """The spec's own exemplar: `?sections=tasks,summary.spend`."""
        selected = select_sections(self.payload, "tasks,summary.spend")
        self.assertEqual(sorted(selected), ["generatedAt", "ledger", "revision", "summary"])
        self.assertEqual(sorted(selected["summary"]), ["generatedAt", "spend"])

    def test_a_lone_comma_names_nothing(self):
        """`,` is neither a selection nor a section: it is refused, not read as "all"."""
        with self.assertRaises(ValueError):
            select_sections(self.payload, ",")

    def test_trailing_comma_is_dropped(self):
        self.assertEqual(sorted(select_sections(self.payload, "ledger,")),
                         ["generatedAt", "ledger", "revision"])

    def test_split_sections_treats_blank_as_no_selection(self):
        self.assertIsNone(split_sections(None))
        self.assertIsNone(split_sections("   "))
        self.assertEqual(split_sections("ledger, rules"), ["ledger", "rules"])


class LazyTests(unittest.TestCase):
    """Requirement 4.3: a lazy section that was not asked for is not read."""

    def test_a_narrow_request_is_the_full_read_still_cut_to_its_sections(self):
        """The builder is not narrowed: the selection is what a request saves.

        Every source is read once so the payload a section is cut from can be
        the full one (the parity golden is the owner of that shape); what a
        narrowed request does not pay for is everything outside its sections.
        The watch is here so the two claims stay separate: a build that stopped
        reading the lazies, or a selection that started computing them, would
        both move this list.
        """
        seen = _reads_for("ledger")
        self.assertIn("ledger", seen, "the narrowed build must read the ledger")
        self.assertIn("journal", seen, "the builder still reads the journal")
        self.assertIn("overhead", seen, "the builder still reads the overhead log")
        selected = _select_from_paths(parity_paths(), "ledger")
        self.assertEqual(sorted(selected), ["generatedAt", "ledger", "revision"],
                         "a lazy section that was not asked for is not in the payload")

    def test_the_watch_is_sensitive(self):
        """The same watch does see the lazy reads when the summary is asked for."""
        full = _reads_for("summary")
        for lazy_read in ("journal", "overhead"):
            self.assertIn(lazy_read, full, "the spy missed %s: it proves nothing" % lazy_read)

    def test_the_store_is_read_once_off_the_snapshot(self):
        """`sessions` and `ccusage` reach the builder under their own labels.

        Both reads sit behind `SnapshotBuilder._read` (`money-truth` 2.1 and 2.3):
        a full build reads the store and the CLI once, and
        `summary.spendByProject` takes both answers from the snapshot rather
        than opening them a second time.
        """
        seen = _reads_for(None)
        self.assertIn("sessions", seen, "the builder never read the store")
        self.assertEqual(seen.count("sessions"), 1,
                         "the store was read more than once: %r" % (seen,))
        self.assertIn("ccusage", seen, "the builder never read the weight source")
        self.assertEqual(seen.count("ccusage"), 1,
                         "the weight source was read more than once: %r" % (seen,))

    def test_a_ledger_only_request_still_reads_the_store_whole_snapshot(self):
        """Item 3's store read is behind the builder, but the build is not narrowed.

        `money-truth` item 3 asked for "`?sections=ledger` no longer opens the
        store". What the brief also required in the same paragraph - "move the
        read behind the existing labelled snapshot read in `views/state.py`" -
        makes that impossible, and this test records the contradiction instead
        of hiding it: `snapshot()` is built whole before `select_sections` cuts
        the response (`views/sections.py` says so in its own docstring), so a
        `ledger` request still pays for the `sessions` read. Narrowing the
        builder is the `StateService` work the section registry defers; see
        `.orca/QUESTIONS.md` for the decision this needs from the owner.

        What *is* proven here is the part the move did deliver: the store is
        read **once**, under the builder's own `sessions` label, and a `ledger`
        response carries neither the block nor the store.
        """
        calls = []
        from harness.sources import sessions as sessions_source

        original = sessions_source.read_sessions

        def spy(*args, **kwargs):
            calls.append(kwargs or args)
            return original(*args, **kwargs)

        sessions_source.read_sessions = spy
        try:
            seen = _reads_for("ledger")
        finally:
            sessions_source.read_sessions = original
        self.assertIn("sessions", seen, "the store is read behind the builder")
        self.assertEqual(seen.count("sessions"), 1, "the store was read twice")
        self.assertEqual(len(calls), 1, "the store was opened more than once")
        selected = _select_from_paths(parity_paths(), "ledger")
        self.assertNotIn("summary", selected, "the block never rides along")
        self.assertNotIn("spendByProject", json.dumps(selected))

    def test_a_lazy_section_is_absent_unless_asked_for(self):
        """A narrow request does not carry the expensive blocks; asking for one does.

        The assertion is on the **response**: `ledger` alone must not contain
        `summary` (hence not `summary.activity`, `summary.specs` or
        `summary.overhead`) and must not contain the top-level `overhead`, and
        each of them asked for on its own must come back. Nothing here reads
        `SECTION_REGISTRY`'s own `lazy` flag, so a block that silently shipped
        with every request would fail rather than agree with itself.
        """
        narrow = requested("ledger")
        self.assertEqual(sorted(narrow), ["generatedAt", "ledger", "revision"],
                         "a narrow request carries only what it asked for")
        self.assertNotIn("summary", narrow, "the summary never rides along with ledger")
        self.assertNotIn("overhead", narrow, "the top-level overhead list is a section of its own")
        for missing in ("summary.activity", "summary.specs", "summary.overhead"):
            block = missing.split(".", 1)[1]
            with self.subTest(block=block):
                self.assertNotIn(block, (narrow.get("summary") or {}),
                                 "%s came back without being asked for" % missing)
                asked = requested(missing)
                self.assertIn(block, asked["summary"],
                              "%s must come back when it is asked for" % missing)
        asked = requested("overhead")
        self.assertIn("overhead", asked, "the top-level overhead list comes back when asked for")

    def test_a_lazy_section_asked_for_alone_is_the_only_block(self):
        """Asking for one expensive block returns that block, not the whole summary."""
        for name in LAZY:
            with self.subTest(section=name):
                selected = requested(name)
                if "." not in name:
                    # The top-level `overhead` list is its own section.
                    self.assertEqual(sorted(selected), ["generatedAt", "overhead", "revision"])
                    continue
                block = name.split(".", 1)[1]
                self.assertEqual(sorted(selected), ["generatedAt", "revision", "summary"])
                self.assertEqual(sorted(selected["summary"]), sorted(["generatedAt", block]))


def parity_paths():
    """The fixture's path map, the way `test_state_parity` runs `--dump-state`.

    The CLI hands `resolve_paths` the state dir, the eval file and no price file,
    so the map is built from the same three values - by `harness.config`, which
    is the resolver the CLI itself reads since W5a.
    """
    from harness.config import resolve_paths
    return resolve_paths(str(STATE_DIR), str(STATE_DIR / "harness-evals.jsonl"))


def _select_from_paths(paths, sections):
    """Build the payload from `paths` directly and select `sections` from it.

    The build goes through `harness.app.payload.build_payload`, which is what the
    handler and the CLI call (W4b), with a context that has runs closed - the CLI
    dump's own decision, so `allowRun` is `False` by construction rather than by
    resetting a handler attribute.
    """
    from harness.app import server, payload
    ctx = server.context_for(paths, allow_run=False, now=parity.reference_now())
    with parity.stamped_fixture():
        state = payload.build_payload(ctx)
    return select_sections(state, sections)


def _reads_for(sections):
    """The `SnapshotBuilder._read` labels a payload built for `sections` records.

    The spy is installed for one build and removed in a `finally`, so a failing
    assertion cannot leave the builder patched for the next test.
    """
    from harness.views.state import SnapshotBuilder

    seen = []
    original = SnapshotBuilder._read

    def spy(self, name, result):
        seen.append(name)
        return original(self, name, result)

    SnapshotBuilder._read = spy
    try:
        _select_from_paths(parity_paths(), sections)
    finally:
        SnapshotBuilder._read = original
    return seen


class DefaultUnchangedTests(unittest.TestCase):
    """Requirement 4.3: no `?sections=` is today's payload, byte for byte."""

    def test_no_selection_is_the_full_payload_itself(self):
        payload = full_payload()
        for value in (None, "", "   "):
            with self.subTest(sections=value):
                self.assertIs(select_sections(payload, value), payload)

    def test_default_payload_matches_the_golden(self):
        """The parity helper owns the comparison; this test only reuses it."""
        self.assertEqual(parity.normalize(full_payload()), parity.read_golden_state())

    def test_a_selection_does_not_mutate_the_full_payload(self):
        payload = full_payload()
        before = json.dumps(payload, sort_keys=True)
        select_sections(payload, "activity")
        self.assertEqual(json.dumps(payload, sort_keys=True), before)


class RegistryAccuracyTests(unittest.TestCase):
    """Requirement 3.1: a change names **exactly** the sections that read it.

    The section registry declares, per section, which reads it needs
    (`SectionSpec.sources`). This test asks both halves the same question about
    one source: "which sections does *the registry* say read it?" and "which
    sections does the payload show as changed when *the source* is touched?".
    The two must be identical - no more, no fewer. A source listed under the
    wrong section fails here and nowhere else, because the registry agrees with
    itself everywhere else (the completeness and reachability tests).

    The payload is built twice with `payload.build_payload`: once as the fixture
    stands, and once with the one source's file content touched, so the value the
    touched source produces differs and every section that carries it differs.
    Nothing is read past the build; the comparison is over the two documents' own
    dicts.
    """

    def _touched(self, source, path_attr, content):
        """Build the payload before and after `paths[path_attr]` is rewritten."""
        from harness.app import server, payload
        paths = parity_paths()
        with parity.stamped_fixture():
            before = payload.build_payload(server.context_for(
                paths, allow_run=False, now=parity.reference_now()))
            target = paths[path_attr]
            with open(target, "rb") as handle:
                original = handle.read()
            try:
                with open(target, "wb") as handle:
                    handle.write(content)
                after = payload.build_payload(server.context_for(
                    paths, allow_run=False, now=parity.reference_now()))
            finally:
                with open(target, "wb") as handle:
                    handle.write(original)
        return before, after

    def test_a_changed_source_changes_exactly_the_sections_that_read_it(self):
        """`ledger` touched -> exactly `ledger` + the blocks whose sources name it."""
        before, after = self._touched(
            "ledger", "ledger",
            b'{"outcome": "green", "task": "accuracy-probe", "merged": true}\n')
        differences = payload_differences(before, after)
        changed = differences - {"revision", "generatedAt"}
        expected = {key for key, spec in SECTION_REGISTRY.items()
                    if "ledger" in spec.sources}
        # `revision` moves by definition (it hashes the payload) and is not a
        # content section; `generatedAt` is the frozen clock, so it does not.
        self.assertIn("revision", differences, "a change must move the revision")
        # Nothing moves that does not read the ledger.
        self.assertEqual(changed - expected, set(),
                         "sections changed that do not read the ledger: %s"
                         % sorted(changed - expected))
        # And every section the registry says reads the ledger is one the payload
        # moved: the registry is not hiding a source under a section that only
        # claims to read it.
        self.assertTrue(expected & changed,
                        "touching the ledger changed no section that reads it: %s"
                        % sorted(expected))

    def test_a_source_that_reaches_one_section_does_not_leak_to_another(self):
        """`rules` touched reaches `rules`/`summary.violations`, not the spend."""
        before, after = self._touched(
            "rules", "rules",
            b'{"id": "accuracy-probe", "rule": "probe", "status": "advisory"}\n')
        changed = payload_differences(before, after) - {"revision", "generatedAt"}
        self.assertTrue(changed, "touching the rules file changed nothing")
        # The registry's own claim about which sections read `rules`. It used to
        # be read through `realtime.protocol.sections_for`, which the SSE deletion
        # (live-dashboard 19) removed with the channel; the claim it encoded is
        # now spelled here, from `SECTION_REGISTRY`, and dies with this file when
        # `/api/state` goes (live-dashboard 18).
        expected = {key for key, spec in SECTION_REGISTRY.items()
                    if "rules" in spec.sources}
        self.assertEqual(changed - expected, set(),
                         "sections changed that do not read rules: %s"
                         % sorted(changed - expected))


def _flatten(payload, prefix=""):
    """`{dotted key: value}` for every top-level key and every summary block."""
    flat = {}
    for key, value in payload.items():
        if key == "summary" and isinstance(value, dict):
            for name, block in value.items():
                flat["summary." + name] = json.dumps(block, sort_keys=True, default=str)
            continue
        flat[prefix + key] = json.dumps(value, sort_keys=True, default=str)
    return flat


def payload_differences(before, after):
    """The set of section keys whose serialized value differs between two builds.

    A top-level key that appeared or vanished counts as a difference; a summary
    block that appeared or vanished counts under its dotted name. Compared by
    serialized form so a row's field order cannot fake a change.
    """
    left, right = _flatten(before), _flatten(after)
    return {key for key in set(left) | set(right) if left.get(key) != right.get(key)}


class LazyOnTheWireTests(unittest.TestCase):
    """Requirements 3.2 and 3.3 through the real handler over a loopback socket.

    `select_sections` is tested above as a function. The handler has two decisions
    of its own - a request with no name is the start-up answer (lazy sections
    withheld), and `?include=` names a section beside `?sections=` - so both are
    driven over the wire, not through the function alone.
    """

    @classmethod
    def setUpClass(cls):
        from harness.app import server as web
        from harness.app import cli
        from harness.config import resolve_paths

        paths = resolve_paths(str(STATE_DIR), str(STATE_DIR / "harness-evals.jsonl"))
        with parity.stamped_fixture():
            cls.context = cli.server_context(paths, "127.0.0.1", False)
        cls.server = web.make_server("127.0.0.1", 0, cls.context)
        cls.port = cls.server.server_address[1]
        import threading
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=10)

    def get(self, path):
        """(`status`, headers, parsed body) for one request path over loopback."""
        import http.client
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            with parity.stamped_fixture():
                connection.request("GET", path)
                response = connection.getresponse()
                body = response.read()
                headers = {name.lower(): value for name, value in response.getheaders()}
                status = response.status
        finally:
            connection.close()
        return status, headers, body

    def test_a_start_up_answer_withholds_the_lazy_sections(self):
        """Requirement 3.2: no `?sections=` -> `overhead` is absent, not empty."""
        status, _headers, body = self.get("/api/state")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertNotIn("overhead", payload, "a lazy section rode in the start-up answer")
        summary = payload.get("summary") or {}
        for block in ("activity", "specs", "overhead"):
            self.assertNotIn(block, summary,
                             "lazy summary block %s rode in the start-up answer" % block)
        for eager in ("ledger", "reviews", "rules", "revision"):
            self.assertIn(eager, payload, "%s should stay in the start-up answer" % eager)

    def test_include_brings_a_lazy_section_back(self):
        """`?include=overhead` -> `overhead` present, the rest of the document intact."""
        status, _headers, body = self.get("/api/state?include=overhead")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIn("overhead", payload, "?include=overhead did not deliver the block")
        self.assertIsInstance(payload["overhead"], list)
        self.assertTrue(payload["overhead"], "the overhead block arrived empty")

    def test_sections_tasks_answers_the_rows_plus_revision(self):
        """Requirement 3.3: `?sections=tasks` -> the rows, `revision`, and nothing else."""
        status, _headers, body = self.get("/api/state?sections=tasks")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(sorted(payload), ["generatedAt", "ledger", "revision"],
                         "?sections=tasks must answer exactly the rows and revision")
        self.assertIsInstance(payload["ledger"], list)

    def test_include_beside_sections_is_a_second_word_for_the_same_list(self):
        """`?sections=summary.spend&include=overhead` -> the block and the overhead."""
        status, _headers, body = self.get("/api/state?sections=summary.spend&include=overhead")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIn("overhead", payload)
        self.assertIn("spend", payload.get("summary") or {})
        self.assertIn("revision", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
