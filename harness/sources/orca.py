"""The Orca source: `orca-orch.json`, the orchestrator's own state file.

Moved verbatim from the old `serve.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`):

* `load_dispatches` - every dispatch of every task, flattened, so the overhead
  residual can be told what it has already attributed to a task;
* `load_orca_repos` - `tasks[].path` resolved to the repository root it belongs
  to, deduplicated by repo name. Ten worktrees of one project are one reply;
* `repo_root` - the repository root of one Orca task path, without running git;
* `load_orca_task_keys` - the key set of the tasks Orca knows, for telling a
  claimed `[~]` from an orphan.

A missing state file is `present=False`: an empty list, an empty dict, an empty
set. Nothing can be proven to be missing from a list that was never read, so
the orphan rule claims nothing then. A file that is there but does not parse is
`orca-unreadable: <path>: <why>` - the same sentence the client prints today.

W5a added `load_orca_spaces`: the spaces a `-Live` eval run leaves in the
fixture repository, read for the picker. Its path is a parameter that defaults
to this machine's orchestrator state - the picker asks for the live one, and a
test passes its own file without touching the home directory.
"""
import json
import os

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

ORCA_FILE = "orca-orch.json"
# The repository a `-Live` run leaves its tasks in.
FIXTURE_REPO = "harness-lab-fixture"
# Where the orchestrator keeps that state on this machine: the same file the
# producer's wrapper reads, spelled once.
ORCA_STATE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state", "orca-orch.json")


def orca_problem(detail, path=""):
    """One `orca-unreadable` problem: the file did not parse."""
    return Problem(code="orca-unreadable", source=path, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the Orca state file, or None when it is absent."""
    return file_fingerprint(path)


def _read_state(cache, path):
    """(state, problems, present): the parsed file, or None when it is unusable."""
    try:
        state = cache.read_json(path)
    except DataError as exc:
        return None, [orca_problem("orca state unreadable: %s" % exc, path)], True
    if state is None:
        return None, [], False
    return state, [], True


def load_dispatches(cache, path):
    """Flatten the dispatches of orca-orch.json: what the overhead residual has
    already attributed to tasks. Missing state is an empty list, not an error."""
    state, problems, present = _read_state(cache, path)
    if not isinstance(state, dict):
        return SourceResult(data=[], problems=problems, present=present)
    records = list((state.get("tasks") or {}).values())
    archive = state.get("archive")
    if isinstance(archive, list):
        records += archive
    dispatches = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for item in record.get("dispatches") or []:
            if not isinstance(item, dict):
                continue
            stamp = parse_ts(item.get("startedAt"))
            dispatches.append({
                # The session drill-down joins a session's `dispatch_id` to the
                # claim the launcher recorded (telemetry-plane 15).
                "id": item.get("id"),
                "claim": item.get("claim") if isinstance(item.get("claim"), dict) else None,
                "repo": record.get("repo") or "",
                "task": record.get("task") or "",
                "role": item.get("role") or "",
                "status": item.get("status") or "",
                "startedAt": item.get("startedAt"),
                # A dispatch belongs to the UTC day it started and is never
                # split between days: the ledger's createdAt is a task date.
                "day": stamp.date().isoformat() if stamp else None,
                "costRub": as_num(item.get("costRub")),
                "costSource": str(item.get("costSource") or ""),
            })
    return SourceResult(data=dispatches, present=True)


def _git_root(path):
    """Repository root of a checkout or a worktree, without running git.

    A worktree carries `.git` as a file pointing at `<repo>/.git/worktrees/<name>`,
    so the real root is read from that pointer; a plain checkout owns a `.git`
    directory and is the root itself.
    """
    if not path:
        return None
    root = os.path.normpath(path)
    if not os.path.isdir(root):
        return None
    git = os.path.join(root, ".git")
    if os.path.isdir(git):
        return root
    if not os.path.isfile(git):
        return None
    try:
        with open(git, "r", encoding="utf-8-sig") as handle:
            line = handle.readline().strip()
    except OSError:
        return None
    if not line.lower().startswith("gitdir:"):
        return None
    target = os.path.normpath(line.split(":", 1)[1].strip().replace("/", os.sep))
    parts = target.split(os.sep)
    lowered = [part.lower() for part in parts]
    if ".git" not in lowered:
        return None
    base = os.sep.join(parts[:lowered.index(".git")])
    return base if base and os.path.isdir(base) else None


def repo_root(path, repo):
    """Repository root of an Orca task path.

    The recorded worktree may already be gone: its parent is then the container
    of this repo's worktrees, and any surviving sibling still points at the root
    where the specs live.
    """
    root = _git_root(path)
    if root:
        return root
    normalised = os.path.normpath(path) if path else ""
    container = os.path.dirname(normalised)
    if not container or os.path.basename(container).lower() != repo.lower():
        return None
    if not os.path.isdir(container):
        return None
    try:
        names = sorted(os.listdir(container))
    except OSError:
        return None
    for name in names:
        root = _git_root(os.path.join(container, name))
        if root:
            return root
    return None


def load_orca_repos(cache, path):
    """Repository roots from `orca-orch.json`: `tasks[].path` → the repo it belongs to.

    Ten worktrees of one project are one repository, so the roots are deduplicated
    by repo name; a repo whose directory is gone is a warning, never a failure.
    """
    state, problems, present = _read_state(cache, path)
    if not isinstance(state, dict):
        return SourceResult(data=[], problems=problems, present=present)
    paths = {}
    for record in (state.get("tasks") or {}).values():
        if not isinstance(record, dict):
            continue
        repo = str(record.get("repo") or "").strip()
        if not repo:
            continue
        paths.setdefault(repo, []).append(str(record.get("path") or "").strip())
    repos, problems = [], []
    unresolved = []
    for repo in sorted(paths, key=str.lower):
        found = None
        for item in paths[repo]:
            found = repo_root(item, repo)
            if found:
                break
        if found is None:
            unresolved.append(repo)
            continue
        repos.append((repo, found))
    # A project whose worktrees are all gone cannot point at its own root, but Orca
    # keeps repositories side by side. A sibling of a root we did resolve is the
    # second chance; it still has to be a git repository to count.
    for repo in unresolved:
        found = None
        for _, known in repos:
            candidate = os.path.join(os.path.dirname(known), repo)
            if os.path.isdir(candidate) and _git_root(candidate):
                found = candidate
                break
        if found is None:
            detail = "repo-missing:%s" % repo
            problems.append(Problem(code="repo-missing", source=os.path.dirname(path),
                                    detail=detail))
            continue
        repos.append((repo, found))
    repos.sort(key=lambda item: item[0].lower())
    return SourceResult(data=repos, problems=problems, present=True)


def load_orca_task_keys(cache, path):
    """Orca's own task keys, for telling a claimed `[~]` from an orphan.

    An absent or unreadable state file gives an empty set: nothing can be
    proven to be missing from a list that was never read.
    """
    state, _, present = _read_state(cache, path)
    if not isinstance(state, dict):
        return SourceResult(data=set(), present=present)
    keys = set((state.get("tasks") or {}).keys())
    archive = state.get("archive")
    if isinstance(archive, list):
        keys |= {item.get("key") for item in archive if isinstance(item, dict)}
    return SourceResult(data={key for key in keys if key}, present=True)


def load_orca_spaces(path=None):
    """Orca tasks of the fixture repo: what a -Live run leaves behind.

    `path` is the orchestrator's state file; the picker takes this machine's, and
    a test passes its own. A missing or unreadable file is an empty list.
    """
    try:
        with open(path or ORCA_STATE, "r", encoding="utf-8-sig") as handle:
            state = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    tasks = state.get("tasks") or {}
    spaces = []
    for key, task in tasks.items():
        if not isinstance(task, dict):
            continue
        if (task.get("repo") or "") != FIXTURE_REPO:
            continue
        path = task.get("path") or ""
        spaces.append({
            "key": key,
            "task": task.get("task") or "",
            "status": task.get("status") or "",
            "branch": task.get("branch") or "",
            "path": path,
            "exists": bool(path) and os.path.isdir(path),
            "merged": bool(task.get("merged")),
        })
    spaces.sort(key=lambda item: (item["status"] == "closed", item["key"]))
    return spaces
