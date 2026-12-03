#!/usr/bin/env python3
"""Owner test for the one compose file, `ops/harness/compose.yaml` (harness-compose task 4).

    py -3 -m pytest tests/test_compose_manifest.py -q

The manifest is the only place the stack's topology is spelled: project name, seven services
(six in two profiles, `harness` with none), loopback ports, seven named volumes and pinned image
tags. `design.md` fixes that shape verbatim and tasks 5-8 quote it, so a silent edit here would
make three later deliverables describe a stack that does not exist. `harness/config.py` keeps the
port numbers in `STACK_PORTS` and `ops/harness/env.example` repeats them, so the test reads the
module table itself and pins both other copies to it.

The three negative cases mutate a miniature valid manifest carried as a string in this file -
not the working tree, not a second fixture file - and prove each check bites: a public bind,
an unpinned `:latest`, a declared volume that disappeared. The miniature is asserted valid
first, so a stale one fails loudly instead of proving nothing.

Uniqueness of the compose file and the absence of `ops/otel/compose.yaml` are deliberately
*not* checked here: this test owns the manifest's shape, and the deletion is `harness-compose`'s
own scope.

PyYAML reads the manifest; without it the test falls back to `docker compose ... config
--format json` (read-only, and it needs the same `.env` files Compose does) and the negative
cases skip, since a synthetic string cannot be handed to Docker without a second file.
`HARNESS_COMPOSE_FILE` points the positive test at another manifest.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # the docker fallback below needs no PyYAML
    yaml = None

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_COMPOSE = ROOT / "ops" / "harness" / "compose.yaml"
CONFIG_PY = ROOT / "harness" / "config.py"

EXPECTED_NAME = "harness"
EXPECTED_SERVICES = {"otelcol", "prometheus", "tempo", "grafana", "litellm", "litellm-db", "harness"}
EXPECTED_PROFILES = {
    "otelcol": {"observability"},
    "prometheus": {"observability"},
    "tempo": {"observability"},
    "grafana": {"observability"},
    "litellm": {"budget"},
    "litellm-db": {"budget"},
    "harness": set(),
}
# The page itself is the one service that is always up; every other one needs a profile.
UNPROFILED_SERVICES = {"harness"}
EXPECTED_HOST_PORTS = {4317, 4318, 9090, 3200, 3300, 4000, 15440, 8787}
EXPECTED_VOLUMES = {
    "harness-collector",
    "harness-prometheus",
    "harness-tempo",
    "harness-grafana",
    "harness-snapshots",
    "harness-store",
    "litellm-pgdata",
}
# `harness/config.py` keeps the three upstream addresses; the manifest must agree.
EXPECTED_BASE_PORTS = {"PROMETHEUS_BASE": 9090, "TEMPO_BASE": 3200, "GRAFANA_BASE": 3300}
# Each `*_BASE` is built from the table entry of the stack member named here.
STACK_BASE_MEMBERS = {"PROMETHEUS_BASE": "prometheus",
                      "TEMPO_BASE": "tempo",
                      "GRAFANA_BASE": "grafana"}
ENV_EXAMPLE = ROOT / "ops" / "harness" / "env.example"
ENV_PORT_LINE = re.compile(r"^([A-Z][A-Z0-9_]*_PORT)=(\d+)", re.MULTILINE)

LOOPBACK_PORT = re.compile(r"^127\.0\.0\.1:(\d+):(\d+)$")
UNPINNED_TAGS = {"latest", "main"}

# A valid manifest in miniature, for the three negative cases: the real file is never
# touched, so those cases stay meaningful even while the real file is being diagnosed.
SYNTHETIC_MANIFEST = """\
name: harness
services:
  otelcol: {profiles: ["observability"], image: "otel/opentelemetry-collector-contrib:0.165.0", ports: ["127.0.0.1:4317:4317", "127.0.0.1:4318:4318"]}
  prometheus: {profiles: ["observability"], image: "prom/prometheus:v3.16.0", ports: ["127.0.0.1:9090:9090"]}
  tempo: {profiles: ["observability"], image: "grafana/tempo:2.10.10", ports: ["127.0.0.1:3200:3200"]}
  grafana: {profiles: ["observability"], image: "grafana/grafana:13.2.6", ports: ["127.0.0.1:3300:3000"]}
  litellm: {profiles: ["budget"], image: "ghcr.io/berriai/litellm:1.111.1", ports: ["127.0.0.1:4000:4000"]}
  litellm-db: {profiles: ["budget"], image: "pgvector/pgvector:pg18", ports: ["127.0.0.1:15440:5432"]}
  harness: {build: {context: ../..}, ports: ["127.0.0.1:8787:8787"]}
volumes:
  harness-collector: {}
  harness-prometheus: {}
  harness-tempo: {}
  harness-grafana: {}
  harness-snapshots: {}
  harness-store: {}
  litellm-pgdata: {}
"""


def compose_path() -> Path:
    override = os.environ.get("HARNESS_COMPOSE_FILE")
    return Path(override) if override else DEFAULT_COMPOSE


def _docker_compose_config(path: Path) -> dict:
    """The manifest as Compose itself resolved it - both profiles are required.

    `docker compose config` without a named profile prints only the unprofiled services,
    and this stack has none: the six services live in `observability` and `budget`.
    """
    env = dict(os.environ)
    env.setdefault("LITELLM_CONFIG_DIR", str(ROOT))
    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(path),
            "--profile",
            "observability",
            "--profile",
            "budget",
            "config",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return json.loads(result.stdout)


def load_manifest(path: Path) -> dict:
    if yaml is not None:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    return _docker_compose_config(path)


def load_text(text: str) -> dict:
    if yaml is None:
        raise unittest.SkipTest("PyYAML absent: a mutated manifest cannot be parsed offline")
    return yaml.safe_load(text)


def port_entry_text(entry) -> str:
    """`ports` is a string in the file and an object in `config --format json`."""
    if isinstance(entry, dict):
        return f"{entry.get('host_ip', '')}:{entry.get('published', '')}:{entry.get('target', '')}"
    return str(entry)


def image_tag(image: str) -> str:
    if "@" in image:
        return image.rsplit("@", 1)[1]
    _, sep, tag = image.rpartition(":")
    return tag if sep and "/" not in tag else ""


def manifest_problems(manifest: dict) -> list[str]:
    problems: list[str] = []

    if manifest.get("name") != EXPECTED_NAME:
        problems.append(f"name: {manifest.get('name')!r} != {EXPECTED_NAME!r}")

    services = manifest.get("services") or {}
    names = set(services)
    if names != EXPECTED_SERVICES:
        problems.append(
            f"services: missing {sorted(EXPECTED_SERVICES - names)}, "
            f"unexpected {sorted(names - EXPECTED_SERVICES)}"
        )

    for name in sorted(names):
        service = services[name] or {}
        profiles = service.get("profiles") or []
        if not profiles and name not in UNPROFILED_SERVICES:
            problems.append(f"service {name}: no profile")
        expected = EXPECTED_PROFILES.get(name)
        if expected is not None and set(profiles) != expected:
            problems.append(f"service {name}: profiles {sorted(profiles)} != {sorted(expected)}")

    seen_host_ports: set[int] = set()
    for name in sorted(names):
        for entry in (services[name] or {}).get("ports") or []:
            text = port_entry_text(entry)
            match = LOOPBACK_PORT.match(text)
            if match is None:
                problems.append(
                    f"service {name}: port {text!r} is not 127.0.0.1:<host>:<container>"
                )
                continue
            seen_host_ports.add(int(match.group(1)))
    if seen_host_ports != EXPECTED_HOST_PORTS:
        problems.append(
            f"host ports: missing {sorted(EXPECTED_HOST_PORTS - seen_host_ports)}, "
            f"unexpected {sorted(seen_host_ports - EXPECTED_HOST_PORTS)}"
        )

    declared_volumes = set(manifest.get("volumes") or {})
    if declared_volumes != EXPECTED_VOLUMES:
        problems.append(
            f"volumes: missing {sorted(EXPECTED_VOLUMES - declared_volumes)}, "
            f"unexpected {sorted(declared_volumes - EXPECTED_VOLUMES)}"
        )

    for name in sorted(names):
        image = str((services[name] or {}).get("image") or "")
        if not image:
            # `harness` is built from `build:` in this repository, not pulled.
            continue
        tag = image_tag(image)
        if not tag:
            problems.append(f"service {name}: image {image!r} carries no tag")
        elif tag.lower() in UNPINNED_TAGS:
            problems.append(f"service {name}: image {image!r} is not pinned (tag {tag!r})")

    return problems


def manifest_host_ports(manifest: dict) -> set[int]:
    """Every host port the manifest publishes on loopback."""
    ports: set[int] = set()
    for service in (manifest.get("services") or {}).values():
        for entry in (service or {}).get("ports") or []:
            match = LOOPBACK_PORT.match(port_entry_text(entry))
            if match is not None:
                ports.add(int(match.group(1)))
    return ports


def config_port_problems(path: Path, manifest: dict) -> list[str]:
    """`config.py`, the manifest and (once task 5 lands it) `env.example` on one table.

    The old check matched the `*_BASE = os.environ.get(...)` assignment regexes; the port
    numbers now live in `harness/config.py: STACK_PORTS` (`harness-in-vm` design.md, «Адреса
    и порты»), so the check reads the module table itself and compares the two other copies
    with it instead of with a literal in this file.
    """
    problems: list[str] = []
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import harness.config as config

    table = dict(config.STACK_PORTS)
    for base_name, member in sorted(STACK_BASE_MEMBERS.items()):
        expected = EXPECTED_BASE_PORTS[base_name]
        actual = table.get(member)
        if actual != expected:
            problems.append(
                f"harness/config.py: STACK_PORTS[{member!r}] {actual!r} != {expected}")

    published = manifest_host_ports(manifest)
    for member in sorted(STACK_BASE_MEMBERS.values()):
        port = table.get(member)
        if port is not None and port not in published:
            problems.append(
                f"ops/harness/compose.yaml: no 127.0.0.1:{port}:<container> for {member}")

    text = path.read_text(encoding="utf-8")
    assignments = re.findall(r"^GRAFANA_BASE\s*=\s*(.+)$", text, re.MULTILINE)
    if len(assignments) != 1:
        problems.append("harness/config.py: %d GRAFANA_BASE assignments, expected exactly one"
                        % len(assignments))
    elif "HARNESS_GRAFANA_BASE" not in assignments[0]:
        problems.append("harness/config.py: GRAFANA_BASE is not built from HARNESS_GRAFANA_BASE")

    if ENV_EXAMPLE.exists():
        env_text = ENV_EXAMPLE.read_text(encoding="utf-8")
        values = {match.group(1): int(match.group(2))
                  for match in ENV_PORT_LINE.finditer(env_text)}
        for member, env_name in sorted(config.STACK_PORT_ENV.items()):
            if env_name not in values:
                problems.append(f"ops/harness/env.example: {env_name}= missing")
            elif values[env_name] != table.get(member):
                problems.append(
                    f"ops/harness/env.example: {env_name}={values[env_name]} "
                    f"!= STACK_PORTS[{member!r}] {table.get(member)}")
    return problems


class ComposeManifestTest(unittest.TestCase):
    def mutated_problems(self, old: str, new: str) -> list[str]:
        base = load_text(SYNTHETIC_MANIFEST)
        # The synthetic base must itself satisfy the contract, or the case proves nothing.
        self.assertEqual([], manifest_problems(base), "the synthetic manifest is stale")
        self.assertIn(old, SYNTHETIC_MANIFEST)
        return manifest_problems(load_text(SYNTHETIC_MANIFEST.replace(old, new, 1)))

    def test_manifest_matches_contract(self) -> None:
        path = compose_path()
        manifest = load_manifest(path)
        problems = manifest_problems(manifest) + config_port_problems(CONFIG_PY, manifest)
        self.assertEqual([], problems, "\n".join(problems))

    def test_public_bind_fails(self) -> None:
        problems = self.mutated_problems('"127.0.0.1:9090:9090"', '"0.0.0.0:9090:9090"')
        self.assertTrue(
            any("0.0.0.0:9090:9090" in problem for problem in problems), problems
        )

    def test_unpinned_image_fails(self) -> None:
        problems = self.mutated_problems("grafana/grafana:13.2.6", "grafana/grafana:latest")
        self.assertTrue(
            any("grafana/grafana:latest" in problem and "pin" in problem for problem in problems),
            problems,
        )

    def test_missing_volume_fails(self) -> None:
        problems = self.mutated_problems(
            "  harness-tempo: {}", "  harness-tempo-undeclared: {}"
        )
        self.assertTrue(
            any("harness-tempo" in problem and "volume" in problem for problem in problems),
            problems,
        )


if __name__ == "__main__":
    unittest.main()
