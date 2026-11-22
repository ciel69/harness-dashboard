"""`sources/runtimes/join.py` - the session join ladder above the transcript.

`docs/telemetry-plane.md` section 3.2 spells the ladder, weakest attempt last,
and section 3.3 repeats it at session level with the confidences a session row
carries:

    session-id  1.0   the launcher marked this directory with `.harness/dispatch.json`
    dir-window  0.8   the directory is a task worktree and the session is in its window
    dir         0.5   the directory is inside a repository, task unknown
    none        0.0   the directory belongs to no repository

The top step is the design's own fix (3.2: "что добавить в лаунчер, дёшево"): the
launcher writes `{dispatchId, taskKey, role, agent, runtime, model, startedAt}`
into `.harness/dispatch.json` when it starts a worker, and this module raises the
join to 1.0 by reading that file and nothing else. It is a plain file, so it
works for a runtime that will get an adapter tomorrow, and reading it is P5-clean:
one `open(..., "r", encoding="utf-8")`.

Two decisions are made here rather than left to a caller:

* **A missing marker falls through to the next step, it does not raise.** A
  directory without `.harness/dispatch.json` is the ordinary interactive case,
  so ``None`` is `dir` when the directory belongs to a repository and `none`
  when it does not - never an exception and never a guess at a task key.
* **The marker is trusted only when it names a dispatch.** A file that is not a
  JSON object, or one without `dispatchId`, is a damaged marker and is treated
  as absent: a join of 1.0 on an empty id would put a session under no task
  with a confidence that says it has one.

Read-only by construction: a `stat`-free `open(..., "r")` of one file.
"""
from __future__ import annotations

import json
import os

from harness.sources.sessions import repo_of

# The marker the launcher writes, relative to the worktree root (section 3.2).
MARKER = os.path.join(".harness", "dispatch.json")

# The ladder's names and confidences (sections 3.2 and 3.3).
JOIN_SESSION_ID = "session-id"
JOIN_DIR_WINDOW = "dir-window"
JOIN_DIR = "dir"
JOIN_NONE = "none"

JOIN_CONFIDENCE = {
    JOIN_SESSION_ID: 1.0,
    JOIN_DIR_WINDOW: 0.8,
    JOIN_DIR: 0.5,
    JOIN_NONE: 0.0,
}

# Every key a marker carries, in the order the launcher writes them. `role`,
# `agent`, `runtime`, `model` and `startedAt` are kept as `attrs` by a caller
# that wants them; the ladder itself needs the two identity keys.
MARKER_KEYS = ("dispatchId", "taskKey", "role", "agent", "runtime", "model", "startedAt")


def read_marker(directory):
    """`.harness/dispatch.json` under `directory` as a dict, or None.

    None covers every "there is no marker here": a missing directory, a missing
    file, a file that is not a JSON object, and one without a `dispatchId`. A
    file that exists but cannot be read (`PermissionError`, a bad encoding) is
    the same answer - a join step that raised would fail a whole sync for a
    marker somebody else wrote.
    """
    if not directory:
        return None
    path = os.path.join(str(directory), MARKER)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            marker = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict):
        return None
    dispatch_id = marker.get("dispatchId")
    if not isinstance(dispatch_id, str) or not dispatch_id.strip():
        return None
    return marker


def join_of(directory):
    """`{join_kind, join_confidence, dispatch_id, task_key, repo, marker}`.

    The ladder above, evaluated for one session directory. `marker` is the whole
    file the top step read (or None), so a caller that wants `agent`/`role` takes
    them from there instead of re-reading; `dispatch_id` and `task_key` are
    already lifted out of it. `repo` is `sessions.repo_of`, the same rule the
    session facts use, so the join and the fact cannot disagree about a repo.

    `dir-window` needs a task worktree set and a dispatch window - facts a single
    directory does not carry - so a caller with those calls `window_join`
    afterwards; this function stops at `dir`.
    """
    marker = read_marker(directory)
    repo = repo_of(directory)
    if marker is not None:
        return {
            "join_kind": JOIN_SESSION_ID,
            "join_confidence": JOIN_CONFIDENCE[JOIN_SESSION_ID],
            "dispatch_id": str(marker["dispatchId"]).strip(),
            "task_key": _text(marker.get("taskKey")),
            "repo": repo,
            "marker": marker,
        }
    kind = JOIN_DIR if repo else JOIN_NONE
    return {
        "join_kind": kind,
        "join_confidence": JOIN_CONFIDENCE[kind],
        "dispatch_id": None,
        "task_key": None,
        "repo": repo,
        "marker": None,
    }


def window_join(directory, started_ms, worktrees, dispatch_window):
    """The `dir-window` step (0.8) on top of `join_of`'s `dir` answer.

    `worktrees` is the set of task worktree directories and `dispatch_window` a
    callable taking the directory and returning `(dispatch_id, task_key)` when a
    dispatch of that worktree covers `started_ms`, else None. The step applies
    only when the ladder stopped at `dir`: a marker already answered at 1.0 and a
    directory outside every repo cannot be a task worktree. A caller without the
    worktree set calls `join_of` alone and keeps `dir`.
    """
    joined = join_of(directory)
    if joined["join_kind"] != JOIN_DIR or not worktrees or started_ms is None:
        return joined
    if _normalise(directory) not in {_normalise(item) for item in worktrees}:
        return joined
    covered = dispatch_window(directory, started_ms) if dispatch_window else None
    if not covered:
        return joined
    dispatch_id, task_key = covered
    joined.update({"join_kind": JOIN_DIR_WINDOW,
                   "join_confidence": JOIN_CONFIDENCE[JOIN_DIR_WINDOW],
                   "dispatch_id": dispatch_id, "task_key": task_key})
    return joined


def _normalise(directory):
    """A directory compared on Windows terms: slashes forward, one case."""
    return str(directory or "").replace("\\", "/").rstrip("/").lower()


def _text(value):
    """A marker string stripped, or None when it is not one."""
    return value.strip() if isinstance(value, str) and value.strip() else None
