#!/usr/bin/env python3
"""check-compose.py - one check over the compose file, the mounts registry, the ports and defaults.

`harness-in-vm` task 14. The `harness` service is the only one that reaches the VM's state, so
every path it can see is a row of `ops/harness/mounts.json` and every number it publishes is a
member of `harness/config.py: STACK_PORTS`. Three files repeat those facts, and nothing compared
them before this script: a mount added to `ops/harness/compose.yaml` without a registry row, a
registry row whose `target` drifted from its default source, a port edited in one of the three
copies, or a secret file that found its way into the container's view. This one check reads the
resolved document and the two other copies and names the offender.

The six checks, in the order the task block lists them:

(a) every bind mount of the `harness` service has a registry row, that row's `kind` is `dir`, the
    mount is `read_only: true`, and the row's `target` is its own default source - the design
    binds the same path inside and outside the container;
(b) a writable mount is allowed only for the named volumes `harness-snapshots` / `harness-store`
    and for `/tmp`;
(c) an optional slot (`codex-sessions`, `hermes-state`, `orca-workspaces`) points at
    `ops/harness/empty` or at its own `target`;
(d) no mount and no declared volume names `harness-ledger.jsonl`, `orca-orch.json` or
    `harness-account.jsonl`, and `harness.db` appears only through the `harness-store` volume;
(e) every host port in `ports:` agrees with `STACK_PORTS` **and** with the `<NAME>=<number>` lines
    of `ops/harness/env.example` - one check over the three copies;
(f) nothing under `harness/` names `auth.json`.

Exit codes are `scripts/otel-accept.py`'s three: **0** everything agrees, **1** a disagreement with
the offender named on stdout, **2** docker or the document is unavailable. `--compose-json <path>`
reads `docker compose config --format json` from a file instead of running docker, so the tests
need no daemon.

A real render needs three facts the repository does not carry: an `ops/otel/.env` (the `grafana`
service's `env_file`), an `ops/harness/.env` (the `litellm` service's), and `LITELLM_CONFIG_DIR`.
Both files are generated and git-ignored (`ops/otel/install.ps1`, `scripts/harness-env.ps1`); this
script creates neither, and a missing one is a code 2 that says so. It does default
`LITELLM_CONFIG_DIR` to the repository root and `HARNESS_INGEST_TOKEN` to a placeholder, because
neither value is part of what is checked here and the stack's own `:?` would otherwise refuse to
render at all.

    py -3 scripts/check-compose.py
    py -3 scripts/check-compose.py --compose-json %TEMP%\\harness-compose.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "ops" / "harness" / "compose.yaml"
REGISTRY = ROOT / "ops" / "harness" / "mounts.json"
ENV_EXAMPLE = ROOT / "ops" / "harness" / "env.example"
HARNESS_PACKAGE = ROOT / "harness"

SERVICE = "harness"
# Both profiles: the document is the whole file, so a mount and a volume of a budget-profile
# service are judged the same way a harness one is.
PROFILES = ("observability", "budget")
EMPTY_SLOT = "ops/harness/empty"
READ_WRITE_VOLUMES = frozenset({"harness-snapshots", "harness-store"})
READ_WRITE_TMPFS = "/tmp"
STORE_VOLUME = "harness-store"
STORE_FILE = "harness.db"
FORBIDDEN_NAMES = ("harness-ledger.jsonl", "orca-orch.json", "harness-account.jsonl")
SECRET_FILE = "auth.json"

# The service that publishes each member of `harness/config.py: STACK_PORTS`. `otelcol` is the one
# service that serves two members, which is why the map is not simply service == member. A member
# this map does not name is still checked, against the whole document instead of one service.
STACK_SERVICES = {
    "otlp_http": "otelcol",
    "otlp_grpc": "otelcol",
    "prometheus": "prometheus",
    "tempo": "tempo",
    "grafana": "grafana",
    "harness": SERVICE,
}

ENV_PORT_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(\d+)\s*$", re.MULTILINE)
DOCKER_TIMEOUT = 60.0


class Unavailable(Exception):
    """The check cannot be judged: docker is not answering, or a document is missing."""


def _read_json(path):
    """One JSON document; a missing, unreadable or malformed file is `Unavailable`."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise Unavailable("%s is unavailable: %s" % (path, error)) from error
    return _parse_json(text, str(path))


def _parse_json(text, source):
    try:
        document = json.loads(text)
    except ValueError as error:
        raise Unavailable("%s is not JSON: %s" % (source, error)) from error
    if not isinstance(document, dict):
        raise Unavailable("%s is a %s, not an object" % (source, type(document).__name__))
    return document


def _first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _render_compose():
    """`docker compose ... config --format json` of the one file, as Compose itself resolved it."""
    docker = shutil.which("docker")
    if not docker:
        raise Unavailable("docker CLI is not on PATH: docker недоступен")
    if not COMPOSE.exists():
        raise Unavailable("%s is missing" % COMPOSE)
    # Defaults for the two variables the file interpolates and this check does not judge: a
    # missing token makes Compose refuse to render (`:?`), and the proxy's config directory only
    # has to be a path. Neither value reaches a check below.
    env = dict(os.environ)
    env.setdefault("LITELLM_CONFIG_DIR", str(ROOT))
    env.setdefault("HARNESS_INGEST_TOKEN", "check-compose-placeholder")
    command = [docker, "compose", "-f", str(COMPOSE)]
    for profile in PROFILES:
        command += ["--profile", profile]
    command += ["config", "--format", "json"]
    try:
        result = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                                timeout=DOCKER_TIMEOUT, env=env)
    except FileNotFoundError as error:
        raise Unavailable("docker CLI is not runnable (%s)" % error) from error
    except subprocess.TimeoutExpired as error:
        raise Unavailable("docker compose config did not answer within %gs"
                          % DOCKER_TIMEOUT) from error
    if result.returncode != 0:
        detail = _first_line(result.stderr) or _first_line(result.stdout) or "no output"
        missing = [str(path) for path in (ROOT / "ops" / "otel" / ".env",
                                          ROOT / "ops" / "harness" / ".env")
                   if not path.exists()]
        if missing:
            detail += ("; %s is missing (ops/otel/install.ps1 and scripts/harness-env.ps1 write "
                       "these generated files)" % ", ".join(missing))
        raise Unavailable("docker compose config exited %d: %s" % (result.returncode, detail))
    return _parse_json(result.stdout, "docker compose config")


def compose_document(compose_json=None):
    """The resolved compose document: from `--compose-json`, or from Compose itself."""
    if compose_json:
        document = _read_json(compose_json)
    else:
        document = _render_compose()
    if not isinstance(document.get("services"), dict):
        raise Unavailable("%s carries no `services` map: is it `docker compose config --format "
                          "json` output?" % (compose_json or "docker compose config"))
    return document


def load_registry(path=REGISTRY):
    """The `mounts` rows of the registry, as written (a malformed row is a finding, not a skip)."""
    document = _read_json(path)
    rows = document.get("mounts")
    if not isinstance(rows, list):
        raise Unavailable("%s carries no `mounts` list" % path)
    return rows


def stack_tables():
    """`(STACK_PORTS, STACK_PORT_ENV)` read from `harness/config.py` in this process."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        import harness.config as config
    except Exception as error:  # a broken import is an unavailable document, not a traceback
        raise Unavailable("harness/config.py is not importable: %s" % error) from error
    return dict(config.STACK_PORTS), dict(config.STACK_PORT_ENV)


def read_text(path):
    """One text document; a missing or unreadable file is `Unavailable`."""
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as error:
        raise Unavailable("%s is unavailable: %s" % (path, error)) from error


def _normalised(path):
    return str(path or "").replace("\\", "/").rstrip("/")


def _last_component(path):
    return _normalised(path).rsplit("/", 1)[-1]


def _points_at_empty(source):
    """Whether a source is the empty slot, absolute (`/repo/ops/harness/empty`) or not."""
    text = _normalised(source)
    return text == EMPTY_SLOT or text.endswith("/" + EMPTY_SLOT)


def _looks_like_a_file(target):
    """A bind's shape, since `docker compose config` never stats one.

    The registry mounts directories, and the design says why: a file bind is tied to an inode,
    while every producer here rewrites its files through a rename. A target whose last component
    carries an extension is the only file signal the resolved document offers, so it is the one
    this check reads.
    """
    return "." in _last_component(target)


def _published(entry):
    """The host port of a `ports:` entry: the object form Compose emits, or the short string."""
    if isinstance(entry, dict):
        value = entry.get("published")
    elif isinstance(entry, str) and entry.count(":") >= 2:
        value = entry.split(":")[-2]
    else:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def host_ports(service):
    """Every host port one service publishes."""
    ports = set()
    for entry in (service or {}).get("ports") or []:
        port = _published(entry)
        if port is not None:
            ports.add(port)
    return ports


def check_mounts(document, rows):
    """(problems, mounts): (a) the registry row, (b) writability, (c) the optional slot."""
    problems = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("target"):
            problems.append("ops/harness/mounts.json: a row carries no `target`: %r" % (row,))
    index = {row["target"]: row for row in rows
             if isinstance(row, dict) and isinstance(row.get("target"), str)}
    service = (document.get("services") or {}).get(SERVICE)
    if not isinstance(service, dict):
        return problems + ["compose.yaml: service %r is not in the document" % SERVICE], 0

    mounts = [mount for mount in service.get("volumes") or [] if isinstance(mount, dict)]
    for mount in mounts:
        target = str(mount.get("target") or "")
        source = str(mount.get("source") or "")
        kind = mount.get("type")
        if _looks_like_a_file(target):
            problems.append("service %s: %s is mounted as a file; the registry mounts directories"
                            % (SERVICE, target))
            continue
        row = index.get(target)
        if row is None:
            problems.append("service %s mounts %s (%s %s), which ops/harness/mounts.json does "
                            "not name" % (SERVICE, target, kind, source))
            continue
        if row.get("kind") != "dir":
            problems.append("registry row %r: kind is %r, expected 'dir'"
                            % (row.get("id"), row.get("kind")))
        if mount.get("read_only") is not True and target != READ_WRITE_TMPFS:
            if kind == "bind":
                problems.append("service %s: the bind mount %s from %s is writable; a bind mount "
                                "is `read_only: true`" % (SERVICE, target, source))
            elif source not in READ_WRITE_VOLUMES:
                problems.append("service %s: the volume %s at %s is writable; rw is allowed only "
                                "for %s and %s"
                                % (SERVICE, source, target,
                                   ", ".join(sorted(READ_WRITE_VOLUMES)), READ_WRITE_TMPFS))
        # The rule "the same path inside and outside" is a bind rule: a named volume's default
        # source is the volume's own name, not a path.
        if kind == "bind" and row.get("optional"):
            if not (_points_at_empty(source) or _normalised(source) == _normalised(target)):
                problems.append("registry row %r: the optional slot points at %s, not at %s or at "
                                "its target %s" % (row.get("id"), source, EMPTY_SLOT, target))
        elif kind == "bind" and row.get("sourceDefault") != row.get("target"):
            problems.append("registry row %r: the default source %r is not its target %r"
                            % (row.get("id"), row.get("sourceDefault"), row.get("target")))

    for entry in service.get("tmpfs") or []:
        if _normalised(entry) != READ_WRITE_TMPFS:
            problems.append("service %s: tmpfs %s; rw is allowed only for %s"
                            % (SERVICE, entry, READ_WRITE_TMPFS))
    return problems, len(mounts)


def check_names(document):
    """(problems, mounts+volumes scanned): (d) the ledger, the orchestrator and the store file."""
    problems = []
    scanned = 0
    for name in sorted(document.get("services") or {}):
        for mount in (document["services"][name] or {}).get("volumes") or []:
            if not isinstance(mount, dict):
                continue
            scanned += 1
            source = str(mount.get("source") or "")
            target = str(mount.get("target") or "")
            for forbidden in FORBIDDEN_NAMES:
                if forbidden in source or forbidden in target:
                    problems.append("service %s mounts %s, which stays outside the container"
                                    % (name, forbidden))
            if STORE_FILE in source or STORE_FILE in target:
                # Compose may render a named volume's source with the project prefix, so the
                # exemption is "the source names the harness-store volume", not equality.
                via_store = mount.get("type") == "volume" and STORE_VOLUME in source
                if not via_store:
                    problems.append("service %s names %s outside the %s volume (%s -> %s)"
                                    % (name, STORE_FILE, STORE_VOLUME, source, target))
    for volume in sorted(document.get("volumes") or {}):
        scanned += 1
        for forbidden in FORBIDDEN_NAMES + (STORE_FILE,):
            if forbidden in volume:
                problems.append("compose.yaml declares a volume %r; %s belongs nowhere in the file"
                                % (volume, forbidden))
    return problems, scanned


def parse_env_ports(text):
    """The `<NAME>=<number>` lines of `ops/harness/env.example` whose name is a port."""
    return {match.group(1): int(match.group(2)) for match in ENV_PORT_LINE.finditer(text)
            if match.group(1).endswith("_PORT")}


def check_ports(document, table, port_env, env_text):
    """(problems, members checked): (e) compose, `STACK_PORTS` and `env.example` on one number."""
    problems = []
    services = document.get("services") or {}
    published = {name: host_ports(services[name]) for name in services}
    everywhere = set().union(*published.values()) if published else set()

    for member in sorted(table):
        expected = table[member]
        service = STACK_SERVICES.get(member)
        if service is None:
            if expected not in everywhere:
                problems.append("STACK_PORTS[%r] = %d is not a host port of any service in "
                                "ops/harness/compose.yaml" % (member, expected))
        elif service not in published:
            problems.append("ops/harness/compose.yaml: service %r (STACK_PORTS[%r]) is missing"
                            % (service, member))
        elif expected not in published[service]:
            problems.append("ops/harness/compose.yaml: service %r publishes %s, and "
                            "STACK_PORTS[%r] = %d is not among them"
                            % (service, sorted(published[service]) or "nothing", member, expected))

    values = parse_env_ports(env_text)
    known = set(port_env.values())
    for member in sorted(table):
        env_name = port_env.get(member)
        if not env_name:
            problems.append("harness/config.py: STACK_PORT_ENV has no variable for %r" % member)
        elif env_name not in values:
            problems.append("ops/harness/env.example: %s= is missing" % env_name)
        elif values[env_name] != table[member]:
            problems.append("ops/harness/env.example: %s=%d, STACK_PORTS[%r] = %d"
                            % (env_name, values[env_name], member, table[member]))
    for name in sorted(values):
        if name not in known:
            problems.append("ops/harness/env.example: %s=%d is not a member of STACK_PORTS"
                            % (name, values[name]))
    return problems, len(table)


def check_secret_absent(root=HARNESS_PACKAGE):
    """(problems, files scanned): (f) nothing under `harness/` names `auth.json`."""
    problems = []
    root = Path(root)
    if not root.is_dir():
        return ["%s is not a directory" % root], 0
    needle = SECRET_FILE.encode()
    scanned = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        scanned += 1
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if needle in data:
            problems.append("%s names %r; the harness reads no secret file"
                            % (path.relative_to(root).as_posix(), SECRET_FILE))
    return problems, scanned


def run_checks(document, rows, env_text, harness_root=HARNESS_PACKAGE):
    """(problems, counts) for the six checks over one document and the two other copies."""
    table, port_env = stack_tables()
    mount_problems, mounts = check_mounts(document, rows)
    name_problems, scanned = check_names(document)
    port_problems, ports = check_ports(document, table, port_env, env_text)
    secret_problems, files = check_secret_absent(harness_root)
    counts = {"mounts": mounts, "names": scanned, "ports": ports, "files": files}
    return mount_problems + name_problems + port_problems + secret_problems, counts


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="check-compose.py",
        description="One check over ops/harness/compose.yaml, ops/harness/mounts.json, "
                    "harness/config.py STACK_PORTS and ops/harness/env.example "
                    "(0 pass, 1 a disagreement, 2 docker or the document is unavailable).",
        epilog="A disagreement is printed as `FAIL: <offender>` on stdout; nothing here writes.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--compose-json", default=None, metavar="PATH",
                        help="read `docker compose config --format json` from PATH instead of "
                             "running docker (the tests need no daemon)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    # A reason printed to a console with a narrow code page must never cost the whole run.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    try:
        document = compose_document(args.compose_json)
        rows = load_registry()
        env_text = read_text(ENV_EXAMPLE)
        problems, counts = run_checks(document, rows, env_text)
    except Unavailable as error:
        print("UNAVAILABLE: %s" % error, file=sys.stderr)
        return 2

    if problems:
        for problem in problems:
            print("FAIL: %s" % problem)
        print("FAILED: %d disagreement(s) between ops/harness/compose.yaml, "
              "ops/harness/mounts.json, STACK_PORTS and ops/harness/env.example" % len(problems))
        return 1

    print("OK %d %s mounts vs ops/harness/mounts.json, %d mounted names vs the ledger, orca-orch "
          "and account files, %d stack ports vs STACK_PORTS and env.example, %r absent from %d "
          "files under harness/"
          % (counts["mounts"], SERVICE, counts["names"], counts["ports"], SECRET_FILE,
             counts["files"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
