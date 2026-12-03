#!/usr/bin/env python3
"""Owner test for `scripts/check-compose.py` - the one check over compose, registry and ports.

`harness-in-vm` task 14. The script's job is to be the only place three copies of the same facts
meet (`ops/harness/compose.yaml`, `ops/harness/mounts.json`, `harness/config.py: STACK_PORTS` and
`ops/harness/env.example`), so what is pinned here is that each of the six checks bites:

* a writable source mount, a file mount, a mount outside the registry;
* `harness.db` outside the `harness-store` volume;
* a host port that disagrees with `STACK_PORTS`, and an `env.example` that disagrees with it too;
* an optional slot that points neither at `ops/harness/empty` nor at its own target;
* the exit codes - 0 clean, 1 a disagreement named on stdout, 2 a document that is not there.

The synthetic document is built from the registry itself, so it cannot drift away from the file it
is asserting against: a new registry row appears in it automatically, and a mutated one fails the
first test instead of proving nothing. `docker compose config` is used only for the positive case
against the real file, and that case skips when docker or the two generated `env_file`s are absent
- which is why every negative case in this file needs no daemon.
"""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import pathlib
import shutil
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_TARGET = "/home/orca/.config/opencode/state"
KIRO_LOGS_TARGET = "/home/orca/.kiro/logs"
ORCA_WORKSPACES_TARGET = "/home/orca/orca/workspaces"
STORE_TARGET = "/var/lib/harness"


def module_of(filename: str, name: str):
    """A sibling script as its own module, loaded by path (the file names carry a dash)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECK = module_of("check-compose.py", "check_compose")
ENV_TEXT = CHECK.read_text(CHECK.ENV_EXAMPLE)


def synthetic_document() -> dict:
    """A document that satisfies every check, built from the registry so it cannot go stale."""
    table, _port_env = CHECK.stack_tables()
    volumes: list[dict] = []
    declared: dict[str, dict] = {}
    for row in CHECK.load_registry():
        if row["sourceEnv"] is None:
            volumes.append({"type": "volume", "source": row["sourceDefault"],
                            "target": row["target"]})
            declared[row["sourceDefault"]] = {}
        else:
            # An optional slot resolves to the empty directory inside the repository; compose
            # renders it absolute, so the synthetic document points at an absolute one too.
            source = row["sourceDefault"]
            if row["optional"]:
                source = "/repo/" + CHECK.EMPTY_SLOT
            volumes.append({"type": "bind", "source": source, "target": row["target"],
                            "read_only": True})

    services: dict[str, dict] = {CHECK.SERVICE: {"volumes": volumes, "tmpfs": ["/tmp"]}}
    for member in sorted(table):
        service = services.setdefault(CHECK.STACK_SERVICES.get(member, member), {})
        ports = service.setdefault("ports", [])
        port = table[member]
        if not any(entry["published"] == str(port) for entry in ports):
            ports.append({"target": port, "published": str(port)})
    return {"services": services, "volumes": declared}


def mounts_of(document: dict) -> list[dict]:
    return document["services"][CHECK.SERVICE]["volumes"]


def mount_at(document: dict, target: str) -> dict:
    for mount in mounts_of(document):
        if mount["target"] == target:
            return mount
    raise AssertionError("the synthetic document has no mount at %s" % target)


def problems(document: dict, env_text: str = ENV_TEXT) -> list[str]:
    return CHECK.run_checks(document, CHECK.load_registry(), env_text)[0]


class CheckComposeTest(unittest.TestCase):
    def mutated(self, document: dict) -> list[str]:
        return problems(document)

    def test_the_synthetic_document_is_clean(self) -> None:
        self.assertEqual([], problems(synthetic_document()),
                         "the synthetic document no longer satisfies the six checks")

    def test_a_writable_bind_mount_fails(self) -> None:
        document = synthetic_document()
        mount_at(document, STATE_TARGET)["read_only"] = False
        found = self.mutated(document)
        self.assertTrue(any(STATE_TARGET in problem and "writable" in problem for problem in found),
                        found)

    def test_a_file_mount_fails(self) -> None:
        document = synthetic_document()
        mount_at(document, KIRO_LOGS_TARGET)["target"] = KIRO_LOGS_TARGET + "/kiro.log"
        found = self.mutated(document)
        self.assertTrue(any("kiro.log" in problem and "file" in problem for problem in found),
                        found)

    def test_a_mount_outside_the_registry_fails(self) -> None:
        document = synthetic_document()
        mounts_of(document).append({"type": "bind", "source": "/home/orca/extra",
                                    "target": "/home/orca/extra", "read_only": True})
        found = self.mutated(document)
        self.assertTrue(any("/home/orca/extra" in problem and "not name" in problem
                            for problem in found), found)

    def test_the_store_file_outside_its_volume_fails(self) -> None:
        document = synthetic_document()
        mounts_of(document).append({"type": "bind",
                                    "source": STATE_TARGET + "/harness.db",
                                    "target": STORE_TARGET + "/harness.db", "read_only": True})
        found = self.mutated(document)
        self.assertTrue(any("harness.db" in problem and CHECK.STORE_VOLUME in problem
                            for problem in found), found)

    def test_a_wrong_host_port_fails(self) -> None:
        document = synthetic_document()
        prometheus = document["services"]["prometheus"]
        prometheus["ports"] = [{"target": 9090, "published": "9191"}]
        found = self.mutated(document)
        self.assertTrue(any("prometheus" in problem and "9090" in problem for problem in found),
                        found)

    def test_an_env_example_that_disagrees_fails(self) -> None:
        mutated = ENV_TEXT.replace("PROMETHEUS_PORT=9090", "PROMETHEUS_PORT=9191")
        self.assertNotEqual(ENV_TEXT, mutated, "PROMETHEUS_PORT=9090 is not in env.example")
        found = problems(synthetic_document(), mutated)
        self.assertTrue(any("PROMETHEUS_PORT" in problem and "9191" in problem
                            for problem in found), found)

    def test_an_optional_slot_off_the_empty_path_fails(self) -> None:
        document = synthetic_document()
        mount_at(document, ORCA_WORKSPACES_TARGET)["source"] = "/home/orca/orca-elsewhere"
        found = self.mutated(document)
        self.assertTrue(any("orca-workspaces" in problem and "empty" in problem
                            for problem in found), found)

    def test_a_clean_document_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "compose.json"
            path.write_text(json.dumps(synthetic_document()), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                code = CHECK.main(["--compose-json", str(path)])
        self.assertEqual(0, code)

    def test_a_writable_bind_exits_one_and_names_it(self) -> None:
        document = synthetic_document()
        mount_at(document, STATE_TARGET)["read_only"] = False
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "compose.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                code = CHECK.main(["--compose-json", str(path)])
        self.assertEqual(1, code)
        self.assertIn(STATE_TARGET, shown.getvalue())

    def test_a_missing_document_is_unavailable(self) -> None:
        missing = ROOT / "ops" / "harness" / "does-not-exist.json"
        with contextlib.redirect_stderr(io.StringIO()):
            code = CHECK.main(["--compose-json", str(missing)])
        self.assertEqual(2, code)

    def test_the_real_compose_agrees(self) -> None:
        try:
            document = CHECK.compose_document()
        except CHECK.Unavailable as error:
            self.skipTest("docker compose config is unavailable here: %s" % error)
        self.assertEqual([], problems(document))


if __name__ == "__main__":
    unittest.main()
