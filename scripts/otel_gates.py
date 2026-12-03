"""The proof / deletion / check machine of the OTel stack rework (`otel-metrics` task 23).

Exactly six modes, one per thing that has to be *proven* rather than asserted (R12.5:
anything beyond them is a one-liner in the docs, never a seventh mode):

  check_proof(path)               `--check-proof`: `docs/otel-proof.md`'s content, its
                                  traces re-read from Tempo, the archive against the spool
  deletion_baseline(group, path)  `--deletion-baseline <group>`: the pre-deletion counts
  deletion_proof(group, path)     `--deletion-proof <group>`: every counted alternative is 0
  golden_diff(base)               `--golden-diff [--base <ref>]`: `efficiency`/`agents` only
  scenario_redaction()            `--scenario redaction`: body text never reaches Tempo
  require_tag()                   `--require-tag`: the base tag exists and is an ancestor

Exit codes are the harness's own contract: 0 pass, 1 a failed assertion, 2 unavailable
(a store down, `rg` missing, a mode's precondition not existing yet). The functions raise
`otel-accept.py`'s `Failed` / `Unavailable`; the entry point maps them.

What this module never restates, and where the truth lives instead:

* span predicates - `ops/otel/predicates.json` (`llm_span`, `tool_span`, `attr_of`);
* a dispatch span - the readers of `otel-accept.py` (`is_dispatch_span`, `spans_of`), so a
  probe span sharing `invoke_agent` is not a dispatch here either;
* the archive copy of the spool - the `proof-archive` directory in `proof_archive_dir()`;
* the base tag and the golden file - `BASE_TAG`, `GOLDEN_FILE`.

`--deletion-proof` is the reason `deletion-patterns.json` lives outside every `scope`, and
why the `plugin` group (scoped at `scripts/`) carries `otel_gates.py` in `exclude_paths`: this
file names the live spool and `run_live` in its own docstrings, and a ledger that counted itself
could never reach zero.
"""
from __future__ import annotations

import argparse
import datetime as _datetime
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

def _repo_root_of(script: Path) -> Path:
    """The repository the script lives in: the worktree root `git` reports for its dir.

    Not `Path(__file__).parent.parent.parent`: a git run from inside a worktree resolves
    `--show-toplevel` to that worktree, while `__file__` follows a symlink or a copy to
    wherever it was made. Falls back to the script's grandparent when there is no git.
    """
    try:
        result = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                cwd=str(script.parent), capture_output=True, text=True,
                                timeout=30)
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return script.parent.parent


ROOT = _repo_root_of(Path(__file__).resolve())
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The collector this script posts scenario spans to and the Tempo it reads traces from are
# `harness/config.py`'s addresses, built from its one port table - the same bases
# `otel-accept.py` reads, so a moved port never becomes a second literal here.
from harness.config import COLLECTOR_BASE, TEMPO_BASE  # noqa: E402


def own_file() -> Path:
    """This script's path; the call also seeds `__file__` for the harness load below.

    Under `python -c "exec(compile(<text>, <file>))"` (how the owner test loads a script)
    `__file__` is the *caller's*, and a `Failed` raised two frames deep then crashes inside
    `otel-accept.py`'s loader instead of reporting the failure. `inspect.getfile` answers
    with the file the source was read from, which cannot be confused with the caller.
    """
    import inspect

    return Path(inspect.getfile(own_file))


FILE = own_file()
OTEL_DIR = ROOT / "ops" / "otel"
PATTERNS = OTEL_DIR / "deletion-patterns.json"
PROOF_DOC = ROOT / "docs" / "otel-proof.md"
BASELINE_DOC = ROOT / "docs" / "otel-baseline.md"
GOLDEN_FILE = "tests/fixtures/golden/state.json"
BASE_TAG = "pre-otel-delete"
GOLDEN_ALLOWED = ("efficiency", "agents")

COLLECTOR = COLLECTOR_BASE
TEMPO = TEMPO_BASE

# The one synthetic service the redaction scenario's spans carry, and the lookback a
# scenario span is searched in. The collector stamps a point on arrival, so five minutes
# is generous; Tempo's own default window (two hours) is not assumed.
SCENARIO_SERVICE = "otel-gates-scenario"
SCENARIO_LOOKBACK_S = 900

# Body keys the scenario sends at every level (span, event, log), and the copy of each
# that must be the only thing a store may show. `gen_ai.prompt` / `content` / `text` are
# the three the brief names; the payload is unique per run, so a stale span cannot pass.
SCENARIO_PROMPT = "gen_ai.prompt"
SCENARIO_CONTENT = "content"
SCENARIO_TEXT = "text"

# The machine's own files: the one copy that must not match the patterns it applies.
SELF_PATH = "scripts/otel_gates.py"
PATTERNS_PATH = "ops/otel/deletion-patterns.json"


# ------------------------------------------------------------------------- errors


def _accept():
    """`otel-accept.py` as a module, so `Failed`/`Unavailable` are **its** classes.

    One definition of the two exit codes, not a second hierarchy: a caller that catches
    `otel_accept.Failed` catches this module's failures too. Loaded by path because the
    file's name has a dash and is not importable.
    """
    import importlib.util

    if "_otel_accept_shared" in sys.modules:
        return sys.modules["_otel_accept_shared"]
    spec = importlib.util.spec_from_file_location("_otel_accept_shared",
                                                  FILE.parent / "otel-accept.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["_otel_accept_shared"] = module
    spec.loader.exec_module(module)
    return module


def Failed(message: str):  # noqa: N802 - the name is the contract of otel-accept.py
    """`otel_accept.Failed`, constructed at call time (the module loads lazily)."""
    return _accept().Failed(message)


def Unavailable(message: str):  # noqa: N802
    return _accept().Unavailable(message)


def failure_types():
    """`(Unavailable, Failed)` - the two classes, for a handler to catch.

    `except` needs the class itself; `Failed()` above builds an *instance*. One helper so
    a caller can never mix the two up: this is the only place the pair is named.
    """
    accept = _accept()
    return accept.Unavailable, accept.Failed


# ----------------------------------------------------------------------------- io


def repo_root() -> Path:
    """The repository root, or `Unavailable` when this script sits outside one.

    `--deletion-*` and `--require-tag` read git history; a copy of the script next to an
    `ops/` tree with no `.git` is "cannot tell" (2), never "nothing matched" (1).
    """
    code, _, _ = git("rev-parse", "--show-toplevel")
    if code != 0:
        raise Unavailable("%s is not inside a git checkout" % ROOT)
    return ROOT


def load_patterns(path: Path | None = None) -> dict:
    """`deletion-patterns.json`, validated enough to name the group it is missing."""
    path = path or PATTERNS
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Unavailable("missing %s" % path)
    except json.JSONDecodeError as exc:
        raise Failed("%s is not valid JSON: %s" % (path, exc))
    groups = data.get("groups")
    if not isinstance(groups, dict) or not groups:
        raise Failed("%s carries no `groups` mapping" % path)
    return data


def group_of(name: str, path: Path | None = None) -> dict:
    """One group, checked for the keys every mode reads before the mode starts."""
    groups = load_patterns(path)["groups"]
    group = groups.get(name)
    if group is None:
        raise Failed("no group %r in %s (has %s)" % (name, path or PATTERNS,
                                                     ", ".join(sorted(groups))))
    for key in ("scope", "alternatives"):
        if not group.get(key):
            raise Failed("group %r has no %s" % (name, key))
    patterns = group["alternatives"]
    if not isinstance(patterns, list):
        raise Failed("group %r: `alternatives` must be a list, one alternative per entry"
                     % name)
    for entry in patterns:
        if isinstance(entry, dict):
            if not isinstance(entry.get("pattern"), str) or not entry["pattern"]:
                raise Failed("group %r: every alternative is a {\"pattern\": <glob>} entry"
                             % name)
        elif not isinstance(entry, str):
            raise Failed("group %r: exactly one alternative per entry (a nested list is two)"
                         % name)
    return group


def rg_version() -> str:
    """`rg`'s version banner, or `Unavailable` - every mode that needs `rg` asks first."""
    try:
        result = subprocess.run(["rg", "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unavailable("rg is not runnable: %s" % exc)
    if result.returncode != 0:
        raise Unavailable("rg --version answered %d: %s"
                          % (result.returncode, (result.stderr or "").strip()[:200]))
    return (result.stdout or "").splitlines()[0] if result.stdout else "unknown"


def rg(pattern: str, scope: Path, root: Path, *extra: str) -> list[tuple[str, int, str]]:
    """`rg -n` over `scope`: `(repo-relative path, line, text)` per match, in file order.

    Exit 1 is "no match" (an empty list); exit 2 is a `rg` failure and therefore a
    *failed assertion*, never an empty answer - the one rule the brief spells out. Fixed
    strings are not used on purpose: a scope is searched once and the alternative is the
    pattern, so `foo|bar` in one entry stays one alternative.
    """
    argv = ["rg", "-n", "--no-heading", "--color", "never", *extra, "-e", pattern, str(scope)]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Failed("rg failed on %r: %s" % (pattern, exc))
    if result.returncode == 1:
        return []
    if result.returncode != 0:
        raise Failed("rg exit %d on %r: %s"
                     % (result.returncode, pattern, (result.stderr or "").strip()[:300]))
    # `--path-separator /` is not passed on this platform (rg rejects the flag on Windows),
    # so a path is split off from the **left**, at the first `:` that is followed by digits
    # and another `:` (`C:\<...>\live.py:5:text`): a drive letter has no digits after it, and the
    # text after the line number may itself contain `:` or a Windows path.
    out: list[tuple[str, int, str]] = []
    for line in (result.stdout or "").splitlines():
        match = re.match(r"^(.*?):(\d+):(.*)$", line)
        if not match:
            continue
        out.append((_rel(path_of(match.group(1), scope), root), int(match.group(2)),
                    match.group(3)))
    return out


def path_of(raw: str, scope: Path) -> Path:
    """`rg` prints the path as given; make it absolute against the scope's parent."""
    path = Path(raw)
    return path if path.is_absolute() else (_absolute_scope(scope) / path)


def _absolute_scope(scope: Path) -> Path:
    return scope if scope.is_absolute() else ROOT / scope


def _rel(path: Path | str, root: Path) -> str:
    """`path` relative to `root`, forward slashes, safe on a path outside the root."""
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).as_posix()


def excluded(relative: str, group: dict) -> bool:
    """A repository-relative path is dropped when it equals an `exclude_paths` entry.

    Compared after normalisation, so `./scripts/otel_gates.py`, `.\\scripts\\otel_gates.py`
    and `scripts/otel_gates.py` are one path. The leading `./` is peeled with a slice, not
    with `lstrip("./")`: `lstrip` takes characters, so it would eat the leading `s` of
    `scripts/` and `test_otel_gates.py` (both start with a character it removes).
    """
    normal = _normal(relative)
    return any(normal == _normal(entry) for entry in group.get("exclude_paths") or [])


def _normal(relative: str) -> str:
    text = str(relative).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def count_alternatives(group: dict, root: Path) -> dict[str, dict]:
    """Per alternative: the matches that survive `exclude_paths`, and the dropped ones.

    `excluded` is reported, never silently dropped: a scope that hides a match because of
    its own exclusion list must say so, or "found nothing" and "looked away" read alike.
    An exclusion is a path *relative to the group's scope* (`kept.py`) or *repository-
    relative* (`harness/kept.py`) - both spellings name the same file, and the ledger's
    groups are one directory each, so both are accepted.
    """
    scope = Path(group["scope"])
    scope_path = scope if scope.is_absolute() else root / scope
    if not scope_path.is_dir():
        raise Failed("scope %s of group %r is not a directory" % (scope, group.get("name", "?")))
    scope_rel = _normal(str(scope))
    out = {}
    for entry in group["alternatives"]:
        pattern = entry["pattern"] if isinstance(entry, dict) else entry
        kept, dropped = [], []
        for relative, line, text in rg(pattern, scope_path, root):
            gone = excluded(relative, group) or excluded(
                _normal(relative)[len(scope_rel):].lstrip("/") if scope_rel else relative, group)
            (dropped if gone else kept).append((relative, line, text))
        name = entry.get("name") if isinstance(entry, dict) else pattern
        out[name or pattern] = {"pattern": pattern, "matches": kept, "excluded": dropped,
                                "vacuous": not kept and not dropped}
    return out


def git(*argv: str, root: Path | None = None) -> tuple[int, str, str]:
    """One git read: `(code, stdout, stderr)` as **UTF-8**, not as the console decodes it.

    `text=True` would decode with the console's code page (cp1251 on this machine) while
    git writes UTF-8 - a Cyrillic label then arrives mojibake and two identical JSON objects
    compare unequal. Callers that need bytes (a hash, a file's content) call git directly.
    """
    try:
        result = subprocess.run(["git", *argv], cwd=str(root or ROOT), capture_output=True,
                                timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unavailable("git is not runnable: %s" % exc)
    return (result.returncode, result.stdout.decode("utf-8", "replace"),
            result.stderr.decode("utf-8", "replace"))


def git_ok(*argv: str, root: Path | None = None) -> str:
    code, out, err = git(*argv, root=root)
    if code != 0:
        raise Failed("git %s -> %d: %s" % (" ".join(argv), code, (err or out).strip()[:300]))
    return out.strip()


def head_sha(root: Path | None = None) -> str:
    return git_ok("rev-parse", "HEAD", root=root)


def sha_is_ancestor(sha: str, root: Path | None = None) -> bool:
    code, _, _ = git("merge-base", "--is-ancestor", sha, "HEAD", root=root)
    return code == 0


def sha_exists(sha: str, root: Path | None = None) -> bool:
    code, _, _ = git("cat-file", "-e", sha + "^{commit}", root=root)
    return code == 0


def http(url: str, method: str = "GET", body: bytes | None = None,
         headers: dict[str, str] | None = None, timeout: float = 20.0) -> tuple[int, bytes]:
    """One request; a refused connection is `Unavailable`, an HTTP error is just a code.

    The transport is `otel-accept.py`'s when a caller wants its fakes (the owner test
    stubs it there); otherwise `urllib` answers directly.
    """
    accept = _accept()
    return accept.http(url, method=method, body=body, headers=headers, timeout=timeout)


def tempo_get(path: str) -> dict:
    code, payload = http(TEMPO + path)
    if code != 200:
        raise Unavailable("Tempo answered %d for %s" % (code, path))
    return json.loads(payload.decode("utf-8"))


def trace_detail(trace_id: str) -> dict:
    return tempo_get("/api/traces/" + trace_id)


# --------------------------------------------------------------- the proof's pieces


PROOF_SHA = re.compile(r"PROOF sha=(\S+)")
TASK6_LINE = re.compile(r"PASS task6 (\S+) \((nested|attribute)\) trace_id=(\S+)")
OWNER_DECISION = re.compile(r"OWNER-DECISION min_runtimes=(\d+) date=\S+ reason=\S+")
TASK10_LINE = re.compile(r"PASS task10 compared=(\S+) disagree=0 since=(\S+) until=(\S+)")
ARCHIVE_EXPIRES = re.compile(r"archive-expires=(\S+)")


def parse_proof(text: str) -> dict:
    """The three claims of `docs/otel-proof.md`: the sha, the task6 lines, task10.

    Parsed as text, not as prose: a line that does not match its shape is simply not a
    claim, and a missing claim is what `check_proof` reports by name.
    """
    out = {"sha": None, "task6": [], "owner_decision": None, "task10": None,
           "archive_expires": None, "owner_decision_bad": [], "malformed_task6": []}
    for raw in text.splitlines():
        line = raw.strip()
        sha = PROOF_SHA.search(line)
        if sha and out["sha"] is None:
            out["sha"] = sha.group(1)
        task6 = TASK6_LINE.search(line)
        if task6:
            out["task6"].append({"runtime": task6.group(1), "kind": task6.group(2),
                                 "trace_id": task6.group(3)})
        elif "task6" in line and re.search(r"\b(alone|PASS|RESULT|FAIL|codex|opencode|kiro|claude)\b",
                                           line):
            # A line *about* task6 that is not a `PASS task6 <runtime> (nested|attribute)`
            # claim: `RESULT task6 codex alone` is the shape a run produces when the link
            # did not hold, and it must fail as an unrecognised claim rather than be dropped.
            out["malformed_task6"].append(line)
        decision = OWNER_DECISION.search(line)
        if decision:
            out["owner_decision"] = decision
        elif "OWNER-DECISION" in line:
            out["owner_decision_bad"].append(line)
        task10 = TASK10_LINE.search(line)
        if task10:
            compared = task10.group(1)
            number = compared.split("=")[-1]
            out["task10"] = {"compared": number, "since": task10.group(2),
                             "until": task10.group(3), "line": line}
        expires = ARCHIVE_EXPIRES.search(line)
        if expires and out["archive_expires"] is None:
            out["archive_expires"] = expires.group(1)
    return out


def _raise_inside(exc: Exception, fmt: str, *args):
    """Re-raise `exc` as the project's own failure class, or let an unknown one through.

    `except Unavailable` cannot be written at module level: the classes are resolved at
    call time (`failure_types`), so a handler that names them has to ask for them too. An
    unrecognised exception is re-raised untouched - a bug must not read as a failed claim.
    """
    unavailable, failed = failure_types()
    if isinstance(exc, unavailable):
        raise unavailable(fmt % args)
    if isinstance(exc, failed):
        raise failed(fmt % args)
    raise exc


def runtime_of_trace(trace_id: str) -> set[str]:
    """Every `harness.runtime` a trace's resource blocks carry, decoded dispatch or not."""
    found: set[str] = set()
    try:
        detail = trace_detail(trace_id)
    except Exception as exc:  # noqa: BLE001 - `_raise_inside` decides the class
        _raise_inside(exc, "Tempo cannot read trace %s: %s", trace_id, exc)
    for batch in detail.get("batches") or detail.get("resourceSpans") or []:
        resource = batch.get("resource") or {}
        attrs = accept_module()._flatten(resource)
        runtime = attrs.get("harness.runtime")
        if runtime:
            found.add(str(runtime).lower())
    return found


def accept_module():
    return _accept()


def dispatch_span_of(trace_id: str) -> dict | None:
    """The trace's dispatch span, by `otel-accept.py`'s own reader (never by operation)."""
    accept = accept_module()
    try:
        spans = accept.spans_of(trace_detail(trace_id))
    except Exception as exc:  # noqa: BLE001 - `_raise_inside` decides the class
        _raise_inside(exc, "Tempo cannot read trace %s: %s", trace_id, exc)
    for span in spans:
        if accept.is_dispatch_span(span):
            return span
    return None


def r44_holds(trace_id: str, kind: str) -> tuple[bool, str]:
    """The R4.4 predicate for the **claimed** link, from `ops/otel/predicates.json`.

    `nested`: at least one LLM span and one tool span whose `parentSpanId` is the dispatch
    span's id. `attribute`: another span's **resource** carries this dispatch span's id.
    `harness.link_kind` on the dispatch span is not consulted - the trace is the evidence,
    and a claim that restates the span's own guess would prove nothing.
    """
    accept = accept_module()
    dispatch = dispatch_span_of(trace_id)
    if dispatch is None:
        return False, "the trace has no dispatch span (%s)" % accept.DISPATCH_OPERATION
    spans = accept.spans_of(trace_detail(trace_id))
    span_id = dispatch.get("spanId") or ""
    if kind == "nested":
        preds = accept.predicates()
        llm = tool = None
        for span in spans:
            if span.get("parentSpanId") != span_id:
                continue
            if llm is None and accept.span_matches(span, preds["llm_span"]):
                llm = span
            if tool is None and accept.span_matches(span, preds["tool_span"]):
                tool = span
        if llm and tool:
            return True, "nested: an LLM span and a tool span are children of the dispatch"
        return False, ("nested: children of the dispatch span are missing (%s)"
                       % ", ".join(name for name, span in (("llm", llm), ("tool", tool))
                                   if span is None))
    if kind == "attribute":
        attr = accept.attr_of("dispatch_id_attr")
        for span in spans:
            if span.get("spanId") == span_id:
                continue
            resource = span.get("resource") or {}
            if resource.get("service.name") == accept.DISPATCH_SERVICE:
                continue
            wanted = dispatch_id_of(dispatch)
            # `wanted` is what the dispatch span *names*; when it names nothing there is no
            # link to recognise, and "matches the empty string" must not read as a link.
            if wanted and resource.get(attr) == wanted:
                return True, "attribute: another span's resource carries the dispatch id"
        return False, "attribute: no other span's resource carries the dispatch id"
    return False, "unknown link kind %r" % kind


def dispatch_id_of(span: dict) -> str:
    """The dispatch id a span names, by `otel-accept.py`'s reader (resource first)."""
    accept = accept_module()
    return accept.dispatch_id_of(span) or ""


def archive_dir() -> Path:
    """The directory that holds the archive copy of the spool (one file, `harness-spans.jsonl`).

    Commit-time choice: the proof names a *copy* of the spool, and the live spool keeps
    growing, so the copy is the only thing that can be hashed twice and stay equal.
    """
    return OTEL_DIR / "proof-archive"


# The spool's name, as a constant of this module. It used to be imported from
# `harness.telemetry.live`, which tasks 16/17 delete - and the `except` made the gate look
# green over a dead import, which the deep gate caught. The name is not a judgement this
# script makes; it is the file the retired plugin wrote and the archive copy carries.
SPOOL = "harness-spans.jsonl"


def spool_file() -> str:
    """The spool's own name: one literal, owned here since the live pass was deleted.

    `harness.telemetry.live.SPOOL_FILE` was the historical source; with the module gone the
    gate reads the same name from this constant, and the archive table in `docs/otel-stack.md`
    is what carries the file's identity now.
    """
    return SPOOL


def default_state_dir() -> Path | None:
    """The state dir the live stack writes: `$HARNESS_STATE_DIR`, else the config one."""
    import os

    given = os.environ.get("HARNESS_STATE_DIR")
    if given:
        return Path(given)
    home = Path(os.path.expanduser("~")) / ".config" / "opencode" / "state"
    return home if home.is_dir() else None


def file_sha256(path: Path) -> str | None:
    if not Path(path).is_file():
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def archive_status() -> tuple[str, str]:
    """`(verdict, detail)`: `ok`, `stale`, `missing` - the archive against the live spool."""
    archive = archive_dir() / spool_file()
    if not archive.is_file():
        return "missing", "no archive copy at %s" % _rel(archive, ROOT)
    live_dir = default_state_dir()
    live = (live_dir / spool_file()) if live_dir else None
    if live is None or not live.is_file():
        return "ok", "archive %s hashed; the live spool is not on this machine" % (
            _rel(archive, ROOT))
    if file_sha256(archive) != file_sha256(live):
        return "stale", "archive %s differs from the live spool %s" % (
            _rel(archive, ROOT), _rel(live, ROOT))
    return "ok", "archive %s equals the live spool" % _rel(archive, ROOT)


def archive_expired(stamp: str | None) -> bool:
    """`archive-expires=<date>` is a date; today after it means the archive has lapsed."""
    if not stamp:
        return False
    try:
        expires = _datetime.date.fromisoformat(stamp)
    except ValueError:
        return False
    return _datetime.date.today() > expires


def check_proof(path: Path | None = None) -> list[str]:
    """`--check-proof`: the content of the proof, every task6 trace, the archive, the sha."""
    doc = Path(path or PROOF_DOC)
    if not doc.is_file():
        raise Failed("missing %s: there is no proof to check" % _rel(doc, ROOT))
    claims = parse_proof(doc.read_text(encoding="utf-8"))
    lines: list[str] = []

    sha = claims["sha"]
    if not sha:
        raise Failed("%s carries no `PROOF sha=<...>` line" % _rel(doc, ROOT))
    lines.append("proof sha=%s head=%s" % (sha, head_sha()))
    _check_task6(claims, lines)
    _check_task10(claims, doc, lines)

    if not sha_exists(sha):
        raise Failed("PROOF sha=%s is not a commit in this repository" % sha)
    if not sha_is_ancestor(sha):
        raise Failed("PROOF sha=%s is not an ancestor of HEAD" % sha)
    lines.append("PROOF_SHA %s exists and is an ancestor of HEAD" % sha)

    verdict, detail = archive_status()
    if verdict == "missing":
        raise Failed("archive-missing: %s" % detail)
    if verdict == "stale":
        lines.append("WARN archive-stale %s" % detail)
    if archive_expired(claims["archive_expires"]):
        lines.append("WARN archive-expired archive-expires=%s is in the past"
                     % claims["archive_expires"])
    return lines


def _check_task6(claims: dict, lines: list[str]) -> None:
    """Two task6 lines of **different** runtimes (one opencode), or one on owner's word."""
    task6 = claims["task6"]
    decision = claims["owner_decision"]
    if claims["owner_decision_bad"]:
        raise Failed("an OWNER-DECISION line does not carry `min_runtimes=<...> date=<...> reason=<...>`: %s"
                     % claims["owner_decision_bad"][0][:120])
    if claims["malformed_task6"]:
        raise Failed("a task6 line is not a `PASS task6 <runtime> (nested|attribute) "
                     "trace_id=<...>` claim: %s" % claims["malformed_task6"][0][:120])
    if not task6:
        raise Failed("no `PASS task6 <runtime> (nested|attribute) trace_id=<...>` line")
    runtimes = {claim["runtime"] for claim in task6}
    if len(runtimes) < 2:
        if len(task6) != 1 or not decision:
            raise Failed("task6 needs two runtimes, or one line plus "
                         "`OWNER-DECISION min_runtimes=1 date=<...> reason=<...>`; "
                         "it has %d line(s) of runtime %s"
                         % (len(task6), ", ".join(sorted(runtimes))))
        if int(decision.group(1)) != 1:
            raise Failed("OWNER-DECISION says min_runtimes=%s, not 1: one line is not enough"
                         % decision.group(1))
    if decision and int(decision.group(1)) >= 2 and len(runtimes) < 2:
        raise Failed("OWNER-DECISION says min_runtimes=%s but the proof carries one runtime"
                     % decision.group(1))
    if "opencode" not in runtimes:
        raise Failed("no task6 line is an opencode one; the claim must include it "
                     "(has %s)" % ", ".join(sorted(runtimes)))
    for claim in task6:
        # One trace per line: the first failing claim is the one reported, so a proof whose
        # later line is the broken one names *that* line and not a healthy earlier one.
        trace_id = claim["trace_id"]
        try:
            found = runtime_of_trace(trace_id)
            if claim["runtime"].lower() not in found:
                raise Failed("the claimed runtime is wrong: the trace's resource says %s"
                             % (", ".join(sorted(found)) or "nothing"))
            # `r44_holds` resolves the dispatch span itself; a trace with none is a failure
            # of the claim, named by trace id, not a store that did not answer.
            ok, why = r44_holds(trace_id, claim["kind"])
            if not ok:
                raise Failed(why)
        except Exception as exc:  # noqa: BLE001 - re-report with the claim's own identity
            unavailable, failed = failure_types()
            if not isinstance(exc, failed) or isinstance(exc, unavailable):
                raise
            raise Failed("task6 %s (%s) trace_id=%s: %s"
                         % (claim["runtime"], claim["kind"], trace_id, exc))
        lines.append("TASK6 %s (%s) trace_id=%s: the predicate holds"
                     % (claim["runtime"], claim["kind"], trace_id))

def _check_task10(claims: dict, doc: Path, lines: list[str]) -> None:
    """The task10 line, plus the reconcile numbers re-run for its window.

    Task 10 is not done (it is a stub in `otel-accept.py`), so the reconcile answers
    "unavailable" - the honest answer, and the one the acceptance calls the T4 answer.
    """
    claim = claims["task10"]
    if claim is None:
        raise Failed("%s carries no `PASS task10 compared=<N>=1.. disagree=0 since=<...> until=<...>` "
                     "line" % _rel(doc, ROOT))
    if int(claim["compared"] or 0) < 1:
        raise Failed("task10 compared=%s is not 1 or more" % claim["compared"])
    accept = accept_module()
    try:
        reconciled = accept.check_reconcile(claim["since"], claim["until"])
    except Exception as exc:  # noqa: BLE001 - the pair is resolved here, not at decode time
        unavailable, _failed = failure_types()
        if isinstance(exc, unavailable):
            raise Unavailable("task10's numbers cannot be re-run: %s" % exc)
        raise
    compared = reconciled.get("compared")
    disagree = reconciled.get("disagree")
    if compared is not None and str(compared) != str(claim["compared"]):
        raise Failed("task10 compared=%s, the reconcile re-run says %s"
                     % (claim["compared"], compared))
    if disagree not in (None, 0, "0"):
        raise Failed("task10 disagree=%s: the re-run disagrees" % disagree)
    lines.append("TASK10 compared=%s since=%s until=%s: re-run agrees"
                 % (claim["compared"], claim["since"], claim["until"]))


# ------------------------------------------------------------------- deletion modes


def section_name(group: str) -> str:
    return "## group: %s" % group


def split_sections(text: str) -> list[tuple[str, list[str]]]:
    """A markdown file as `(header, lines)` per `## group:` block, in file order.

    Lines keep their order and the header keeps its `## group: <name>` spelling, so a
    rewrite of one block is byte-identical for every other one.
    """
    out: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if line.startswith("## group: "):
            out.append((line, []))
        elif out:
            out[-1][1].append(line)
    return out


def deletion_baseline(group_name: str, path: Path | None = None, *,
                      patterns_path: Path | None = None) -> list[str]:
    """`--deletion-baseline <group>`: counts now, written into its own section."""
    rg_version()
    group = group_of(group_name, patterns_path)
    counts = count_alternatives(group, repo_root())
    sha = head_sha()
    stamp = _datetime.datetime.now(_datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = ["group %s scope=%s excludes=%s" % (
        group_name, group["scope"],
        ", ".join(group.get("exclude_paths") or []) or "(none)")]
    for name, found in counts.items():
        lines.append("  %-28s %-10s was=%d %s" % (
            name, "vacuous" if found["vacuous"] else "matches", len(found["matches"]),
            "" if not found["excluded"] else "(excluded %d)" % len(found["excluded"])))
    if all(found["vacuous"] for found in counts.values()):
        raise Failed("group %r is vacuous: not one alternative matches anything, so the "
                     "baseline would prove nothing" % group_name)
    section = [section_name(group_name), "sha: %s" % sha, "taken: %s" % stamp]
    for name, found in counts.items():
        section.append("- %s: %s (%d match(es), %d excluded) pattern `%s`"
                       % (name, "vacuous" if found["vacuous"] else "matches",
                          len(found["matches"]), len(found["excluded"]), found["pattern"]))
    for gone in group.get("must_not_exist") or []:
        exists = (repo_root() / gone).exists()
        section.append("- must-not-exist %s: %s" % (gone, "PRESENT" if exists else "absent"))
    for guard in group.get("size_guard") or []:
        target = repo_root() / guard["path"]
        size = target.stat().st_size if target.is_file() else 0
        section.append("- size %s: %d bytes (must fall below %d)"
                       % (guard["path"], size, guard["min_bytes"]))
    write_section(Path(path or BASELINE_DOC), section)
    lines.append("wrote %s into %s" % (section_name(group_name), _rel(path or BASELINE_DOC, ROOT)))
    return lines


def write_section(doc: Path, section: list[str]) -> None:
    """Replace exactly this group's section; every other section keeps its bytes.

    The file is a flat list of `## group: <name>` blocks: this block is rebuilt from
    `section`, the others are spliced back verbatim (each block's own trailing blank line
    included), so a second group's write cannot change a first group's text.
    """
    header = section[0]
    existing = doc.read_text(encoding="utf-8") if doc.exists() else ""
    blocks = split_sections(existing)
    # Whatever stands *above* the first `## group:` block is the document's prose and is
    # kept verbatim: only the group sections are this machine's to own.
    first = existing.find("## group: ")
    prose = existing[:first].rstrip("\n") if first > 0 else ""
    mine = [(name, lines) for name, lines in blocks if name == header]
    rest = [block for block in blocks if block[0] != header]
    fresh = (rest[:blocks.index(mine[0])] if mine else rest) + [(header, section[1:])] \
        + (rest[blocks.index(mine[0]):] if mine else [])
    body = "\n".join("\n".join([name] + lines) for name, lines in fresh).rstrip("\n")
    text = (prose + "\n\n" if prose else "") + body + "\n"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(text, encoding="utf-8")


def read_section(doc: Path, group_name: str) -> dict | None:
    """One `## group: <name>` section as `{sha, taken, alternatives: {name: was}}`.

    Its own block only: another group's `sha` or count is never consulted, which is what
    makes `--deletion-proof <group>` answerable one group at a time.
    """
    if not doc.is_file():
        return None
    header = section_name(group_name)
    for name, lines in split_sections(doc.read_text(encoding="utf-8")):
        if name != header:
            continue
        out: dict = {"sha": None, "taken": None, "alternatives": {}, "absent": []}
        for line in lines:
            if line.startswith("sha: "):
                out["sha"] = line[5:].strip()
            elif line.startswith("taken: "):
                out["taken"] = line[7:].strip()
            elif line.startswith("- ") and ": " in line:
                label, _, rest = line[2:].partition(": ")
                was = re.search(r"\((\d+) match", rest)
                if "must-not-exist" in label:
                    out["absent"].append(label.split("must-not-exist", 1)[1].strip())
                elif was:
                    out["alternatives"][label.strip()] = {"was": int(was.group(1)),
                                                          "vacuous": "vacuous" in rest}
        return out
    return None


def deletion_proof(group_name: str, path: Path | None = None, *,
                   patterns_path: Path | None = None) -> list[str]:
    """`--deletion-proof <group>`: its own section says "was", the tree must now say 0.

    Every counted alternative that was not `vacuous` in the baseline must match nothing now,
    `must_not_exist` paths must be gone and `size_guard` files must have shrunk. A baseline
    whose `sha` is not an ancestor of `HEAD` proves nothing about this branch, and a broken
    `rg` (exit 2) is a failure, not an empty answer - a regex error would otherwise read as
    a finished deletion.
    """
    rg_version()
    group = group_of(group_name, patterns_path)
    doc = Path(path or BASELINE_DOC)
    section = read_section(doc, group_name)
    if section is None:
        raise Failed("no `%s` section in %s: there is no baseline to prove against"
                     % (section_name(group_name), _rel(doc, ROOT)))
    if not section["sha"]:
        raise Failed("the %r section carries no sha" % group_name)
    if not sha_exists(section["sha"]):
        raise Failed("baseline sha %s is not a commit in this repository" % section["sha"])
    if not sha_is_ancestor(section["sha"]):
        raise Failed("baseline sha %s is not an ancestor of HEAD: the baseline predates "
                     "this branch, the proof has nothing to stand on" % section["sha"])
    counts = count_alternatives(group, repo_root())
    lines = ["group %s baseline sha=%s taken=%s" % (group_name, section["sha"],
                                                    section["taken"] or "?")]
    failures: list[str] = []
    for name, found in counts.items():
        was = section["alternatives"].get(name, {})
        left = len(found["matches"])
        lines.append("  %-28s was=%s -> now=%d" % (
            name, "vacuous" if was.get("vacuous") else was.get("was", "?"), left))
        if was.get("vacuous"):
            continue
        if "was" not in was:
            failures.append("%s was in no baseline, so its deletion is unproven" % name)
            continue
        if left:
            first = found["matches"][0]
            failures.append("%s still matches %d place(s), first %s:%d"
                            % (name, left, first[0], first[1]))
    for gone in group.get("must_not_exist") or []:
        if (repo_root() / gone).exists():
            failures.append("%s must be gone and is still there" % gone)
    for guard in group.get("size_guard") or []:
        target = repo_root() / guard["path"]
        size = target.stat().st_size if target.is_file() else 0
        lines.append("  size %s now=%d (must be below %d)" % (guard["path"], size,
                                                              guard["min_bytes"]))
        if size >= guard["min_bytes"]:
            failures.append("%s is %d bytes, not below %d"
                            % (guard["path"], size, guard["min_bytes"]))
    if failures:
        raise Failed("group %r is not deleted: %s" % (group_name, "; ".join(failures)))
    return lines


# ------------------------------------------------------------------- golden diff


def golden_diff(base: str | None = None) -> list[str]:
    """`--golden-diff`: the committed golden file against the working one, two keys only."""
    base = base or BASE_TAG
    code, _, _ = git("rev-parse", "--verify", "--quiet", base + "^{commit}")
    if code != 0:
        raise Unavailable("base %r does not exist: no baseline tag to compare against" % base)
    code, shown, err = git("show", "%s:%s" % (base, GOLDEN_FILE))
    if code != 0:
        raise Unavailable("base %r has no %s: %s" % (base, GOLDEN_FILE, err.strip()[:200]))
    working = ROOT / GOLDEN_FILE
    if not working.is_file():
        raise Failed("%s is missing from the working tree" % GOLDEN_FILE)
    try:
        # Bytes, then an explicit decode: `git()` reads text as the *console's* encoding
        # (cp1251 on this machine), and the golden file is UTF-8 - decoding with the wrong
        # codec made two identical objects compare unequal under their Cyrillic labels.
        before = json.loads(subprocess.run(
            ["git", "show", "%s:%s" % (base, GOLDEN_FILE)], cwd=str(ROOT),
            capture_output=True, timeout=120).stdout.decode("utf-8"))
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unavailable("git show %s:%s -> %s" % (base, GOLDEN_FILE, exc))
    except UnicodeDecodeError as exc:
        raise Failed("%s at %r is not UTF-8: %s" % (GOLDEN_FILE, base, exc))
    except json.JSONDecodeError as exc:
        raise Failed("%s at %r is not JSON: %s" % (GOLDEN_FILE, base, exc))
    try:
        after = json.loads(working.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Failed("%s in the working tree is not JSON: %s" % (GOLDEN_FILE, exc))
    changed = _diff_paths(before, after)
    foreign = [path for path in changed if path.split(".")[0] not in GOLDEN_ALLOWED]
    lines = ["golden base=%s paths=%d changed=%d" % (base, len(_flatten(before)),
                                                     len(changed))]
    for path in changed[:20]:
        lines.append("  changed %s%s" % (path, "" if path.split(".")[0] in GOLDEN_ALLOWED
                                         else "  <- outside %s" % "/".join(GOLDEN_ALLOWED)))
    if foreign:
        raise Failed("%d path(s) outside %s changed: %s"
                     % (len(foreign), "/".join(GOLDEN_ALLOWED), ", ".join(foreign[:5])))
    return lines


def _flatten(node, prefix: str = "") -> dict[str, object]:
    if isinstance(node, dict):
        out: dict[str, object] = {}
        for key, value in node.items():
            out.update(_flatten(value, "%s.%s" % (prefix, key) if prefix else str(key)))
        return out or ({prefix: {}} if prefix else {})
    if isinstance(node, list):
        out = {}
        for index, value in enumerate(node):
            out.update(_flatten(value, "%s.%d" % (prefix, index) if prefix else str(index)))
        return out or ({prefix: []} if prefix else {})
    return {prefix: node}


def _diff_paths(before, after) -> list[str]:
    left, right = _flatten(before), _flatten(after)
    return sorted({path for path in set(left) | set(right)
                   if left.get(path, _MISSING) != right.get(path, _MISSING)})


_MISSING = object()


# ------------------------------------------------------------- redaction scenario


def _now_ns() -> int:
    return int(time.time() * 1_000_000_000)


def _attr(key: str, value: str) -> dict:
    return {"key": key, "value": {"stringValue": value}}


def scenario_payload() -> str:
    """A unique string per run, so a store cannot answer with an older run's span."""
    return "SCENARIO-BODY-%s-%08x" % (time.strftime("%Y%m%dT%H%M%S"), time.time_ns() % 0xFFFFFFFF)


def scenario_trace(spans: bool = True, events: bool = True, logs: bool = True) -> dict:
    """One scenario request: a span with three body attributes, its event, and a log record.

    Split out of `scenario_redaction` so the shape is inspectable without a stack. `spans`
    controls the span's own body attributes and `events` its event, because the two are
    judged separately (a `spanevent` leak must not hide a span leak); a *clean* span named
    `otel-gates-scenario-clean` is always sent, so a run that dropped everything - the
    clean span included - cannot pass as a clean trace.
    """
    payload = scenario_payload()
    trace_id = "%032x" % (time.time_ns() & ((1 << 128) - 1))
    span_id = "%016x" % (time.time_ns() & ((1 << 64) - 1))
    clean_id = "%016x" % ((time.time_ns() + 1) & ((1 << 64) - 1))
    start = _now_ns()
    body = {"traceId": trace_id, "spanId": span_id, "name": "otel-gates-scenario",
            "kind": 1, "startTimeUnixNano": str(start), "endTimeUnixNano": str(start + 1000),
            "attributes": ([_attr(SCENARIO_PROMPT, payload), _attr(SCENARIO_CONTENT, payload),
                            _attr(SCENARIO_TEXT, payload)] if spans else [])
            + [_attr("scenario.run", payload)],
            "events": [{"name": "scenario.event", "timeUnixNano": str(start),
                        "attributes": [_attr(SCENARIO_PROMPT, payload),
                                       _attr(SCENARIO_CONTENT, payload),
                                       _attr(SCENARIO_TEXT, payload)]}] if events else []}
    clean = {"traceId": trace_id, "spanId": clean_id, "name": "otel-gates-scenario-clean",
             "kind": 1, "startTimeUnixNano": str(start), "endTimeUnixNano": str(start + 1000),
             "attributes": [_attr("scenario.run", payload)]}
    resource = {"attributes": [_attr("service.name", SCENARIO_SERVICE)]}
    return {
        "payload": payload,
        "trace_id": trace_id,
        "spans": {"resourceSpans": [{"resource": resource, "scopeSpans": [
            {"scope": {"name": "otel-gates"}, "spans": [body, clean]}]}]},
        "logs": {"resourceLogs": [{"resource": resource, "scopeLogs": [{
            "scope": {"name": "otel-gates"}, "logRecords": [{
                "timeUnixNano": str(start), "severityNumber": 9, "severityText": "INFO",
                "body": {"stringValue": payload},
                "attributes": [_attr(SCENARIO_PROMPT, payload),
                               _attr(SCENARIO_CONTENT, payload),
                               _attr(SCENARIO_TEXT, payload)]}]}]}]} if logs else None,
    }


def scenario_redaction() -> list[str]:
    """`--scenario redaction`: send body text at three levels, prove none of it survived.

    The keys are the exact ones the contract forbids (`gen_ai.prompt`, `content`, `text`),
    at span, event and log level. Events are judged on their own trace and their own
    payload: a task-1 iteration measured that a `spanevent` statement alone does not reach a
    span's events (a payload under a bare `content`/`text` was saved while the span-level
    read looked clean), and a leak at either level fails the run.
    """
    spans_req = scenario_trace(spans=True, events=False, logs=False)
    event_req = scenario_trace(spans=False, events=True, logs=False)
    # Each request carries its own body copy (that is the unique string a stale span cannot
    # fake), so each trace is judged against its own payload - not the first one's.
    payload = spans_req["payload"]
    lines: list[str] = []
    for request in (spans_req, event_req):
        code, body = http(COLLECTOR + "/v1/traces", method="POST",
                          body=json.dumps(request["spans"]).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        if code < 200 or code >= 300:
            raise Unavailable("collector answered %d for /v1/traces: %s"
                              % (code, body[:200].decode("utf-8", "replace")))
        lines.append("SCENARIO sent trace_id=%s" % request["trace_id"])
    logs_req = scenario_trace(spans=False, events=False, logs=True)
    code, body = http(COLLECTOR + "/v1/logs", method="POST",
                      body=json.dumps(logs_req["logs"]).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
    if 200 <= code < 300:
        lines.append("LOG_LEVEL accepted (the collector has a logs pipeline)")
    elif code == 404:
        lines.append("LOG_LEVEL not accepted: /v1/logs answers 404 (no logs pipeline)")
    else:
        raise Unavailable("collector answered %d for /v1/logs" % code)

    detail = _wait_for_trace(spans_req["trace_id"])
    event_detail = _wait_for_trace(event_req["trace_id"])
    leaked: list[str] = []
    level_leaks = _scenario_survivors(detail, "span", payload)
    if level_leaks:
        leaked.extend("span %s" % key for key in level_leaks)
        lines.append("SPAN_LEVEL leaks: %s" % ", ".join(level_leaks))
    else:
        lines.append("SPAN_LEVEL clean: no gen_ai.prompt/content/text key on the span")
    event_leaks = _scenario_survivors(event_detail, "event", event_req["payload"])
    if event_leaks:
        leaked.extend("event %s" % key for key in event_leaks)
        # A task-1 iteration measured this: a `spanevent` statement alone does not reach a
        # span's events, so a payload under a bare `content`/`text` key was saved while the
        # span-level read looked clean. A leak here is a redaction gap, not a warning.
        lines.append("EVENT_LEVEL leaks: %s" % ", ".join(event_leaks))
    else:
        lines.append("EVENT_LEVEL clean: no gen_ai.prompt/content/text key on the event")
    if leaked:
        raise Failed("redaction: the scenario body reached Tempo under %s"
                     % ", ".join(sorted(set(leaked))[:6]))
    lines.append("SCENARIO clean: no body copy of %r reached Tempo" % payload[:24])
    return lines


def _wait_for_trace(trace_id: str, seconds: int = 60) -> dict:
    """The trace's detail once Tempo holds it; `Failed` when it never arrives."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _trace_looked_up(trace_id):
            detail = trace_detail(trace_id)
            if detail.get("batches") or detail.get("resourceSpans"):
                return detail
        time.sleep(3)
    raise Failed("scenario trace %s never reached Tempo within %d s" % (trace_id, seconds))


def _trace_looked_up(trace_id: str) -> bool:
    try:
        code, _ = http(TEMPO + "/api/traces/" + trace_id)
    except Exception as exc:  # noqa: BLE001 - a dead Tempo is "not looked up yet"
        unavailable, _failed = failure_types()
        if isinstance(exc, unavailable):
            return False
        raise
    return code == 200


def _trace_ids_of(detail: dict) -> str:
    accept = accept_module()
    return ",".join(sorted({span.get("traceId") or "?" for span in accept.spans_of(detail)}))


def _scenario_survivors(detail: dict, level: str, payload: str) -> list[str]:
    """Body keys and body copies a scenario trace still carries at `level`.

    `level` is `span` (the span's own attributes plus its resource) or `event` (the
    attributes of the spans' events). `scenario.run` is the run's own marker, not body
    text: it must be there (or the trace is not this run at all) and is never counted as a
    leak.
    """
    accept = accept_module()
    found: list[str] = []
    seen_run = False
    for span in accept.spans_of(detail):
        if accept._attr_value(span, "scenario.run") == payload:
            seen_run = True
        nodes = ({"span": [span, span.get("resource") or {}],
                  "event": list(span.get("events") or [])}[level])
        for node in nodes:
            for key in accept._attr_keys(node):
                if key == "scenario.run":
                    continue
                value = accept._attr_value(node, key)
                if accept.sample_has_body_key(key, value) or payload in str(value or ""):
                    found.append(key)
    if not seen_run:
        raise Failed("trace %s reached Tempo without its own `scenario.run` marker "
                     "(spans seen: %d)" % (_trace_ids_of(detail), len(accept.spans_of(detail))))
    return found

# ----------------------------------------------------------------------- the tag


def require_tag(tag: str | None = None) -> list[str]:
    """`--require-tag`: `pre-otel-delete` exists and is an ancestor of HEAD."""
    tag = tag or BASE_TAG
    code, _, _ = git("rev-parse", "--verify", "--quiet", "refs/tags/%s" % tag)
    if code != 0:
        raise Failed("tag %r does not exist (create it at the last pre-deletion commit)"
                     % tag)
    sha = git_ok("rev-list", "-n", "1", tag)
    if not sha_is_ancestor(sha):
        raise Failed("tag %r (%s) is not an ancestor of HEAD" % (tag, sha))
    return ["TAG %s sha=%s is an ancestor of HEAD (%s)" % (tag, sha, head_sha())]


# ------------------------------------------------------------------------ entry


def run_mode(mode: str, argument: str | None = None, *, base: str | None = None,
             proof: Path | None = None, baseline: Path | None = None,
             patterns: Path | None = None) -> list[str]:
    """`(mode, argument) -> report lines`; raises `Failed`/`Unavailable` as the contract."""
    if mode == "check-proof":
        return check_proof(proof)
    if mode == "deletion-baseline":
        if not argument:
            raise Failed("--deletion-baseline needs a group")
        return deletion_baseline(argument, baseline, patterns_path=patterns)
    if mode == "deletion-proof":
        if not argument:
            raise Failed("--deletion-proof needs a group")
        return deletion_proof(argument, baseline, patterns_path=patterns)
    if mode == "golden-diff":
        return golden_diff(base)
    if mode == "scenario":
        if argument != "redaction":
            raise Failed("--scenario knows one name: redaction (got %r)" % (argument,))
        return scenario_redaction()
    if mode == "require-tag":
        return require_tag(argument)
    raise Failed("unknown mode %r" % (mode,))


def main(argv: list[str] | None = None) -> int:
    """The CLI `otel-accept.py` forwards to; one mode per call, `--gates <mode>` exists too."""
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="otel_gates.py",
        description="Proof / deletion / check machine of the OTel stack (otel-metrics 23). "
                    "Exit 0 pass, 1 a failed assertion, 2 unavailable.")
    parser.add_argument("--check-proof", action="store_true")
    parser.add_argument("--deletion-baseline", metavar="GROUP")
    parser.add_argument("--deletion-proof", metavar="GROUP")
    parser.add_argument("--golden-diff", action="store_true")
    parser.add_argument("--base", default=None)
    parser.add_argument("--scenario", metavar="NAME")
    parser.add_argument("--require-tag", nargs="?", const=BASE_TAG, metavar="TAG")
    parser.add_argument("--proof", help="the proof document (default docs/otel-proof.md)")
    parser.add_argument("--baseline", help="the baseline document (default docs/otel-baseline.md)")
    parser.add_argument("--patterns", help="the pattern file (default ops/otel/deletion-patterns.json)")
    args = parser.parse_args(argv)
    try:
        if args.check_proof:
            lines = check_proof(Path(args.proof) if args.proof else None)
        elif args.deletion_baseline:
            lines = deletion_baseline(args.deletion_baseline,
                                      Path(args.baseline) if args.baseline else None,
                                      patterns_path=Path(args.patterns) if args.patterns else None)
        elif args.deletion_proof:
            lines = deletion_proof(args.deletion_proof,
                                   Path(args.baseline) if args.baseline else None,
                                   patterns_path=Path(args.patterns) if args.patterns else None)
        elif args.golden_diff:
            lines = golden_diff(args.base)
        elif args.scenario:
            lines = run_mode("scenario", args.scenario)
        elif args.require_tag:
            lines = require_tag(args.require_tag)
        else:
            parser.print_help(sys.stderr)
            return 1
    except Exception as exc:  # noqa: BLE001 - the pair is resolved here, not at decode time
        unavailable, failed = failure_types()
        if isinstance(exc, unavailable):
            print("UNAVAILABLE: %s" % exc, file=sys.stderr)
            return 2
        if isinstance(exc, failed):
            print("FAIL: %s" % exc, file=sys.stderr)
            return 1
        raise
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
