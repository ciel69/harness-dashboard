"""Stamp the absolute fixture repo path into the state-dir fixture.

`load_orca_repos` resolves a repository only from a real absolute path (it runs
`os.path.isdir` on the recorded worktree), so a checked-in `orca-orch.json`
cannot carry one: it would be wrong on every machine but the author's. This
module is the one place that writes it, and `tests/test_state_parity.py` calls
it before reading anything, so every run works in its own checkout.

    py -3 tests/fixtures/stamp_fixture.py          # stamp this checkout
    py -3 tests/fixtures/stamp_fixture.py --print  # print the path only
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ORCA = os.path.join(ROOT, "state-dir", "orca-orch.json")
REPO = os.path.join(ROOT, "repos", "demo-showcase")


def fixture_path():
    """The absolute POSIX path of the fixture repository in this checkout."""
    return os.path.join(REPO).replace(os.sep, "/")


def stamp(path=None):
    """Point every orca-orch.json task record at `path`; return True if it moved.

    The committed file carries `<FIXTURE>/repos/demo-showcase`, which is not a
    directory anywhere: only this function writes a real absolute path, and
    only for the run that just asked for it.
    """
    as_posix = path or fixture_path()
    with open(ORCA, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    changed = False
    for record in (data.get("tasks") or {}).values():
        if record.get("path") != as_posix:
            record["path"] = as_posix
            changed = True
    if changed:
        with open(ORCA, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
    return changed


PLACEHOLDER = "<FIXTURE>/repos/demo-showcase"


def unstamp():
    """Put every task path back to the committed placeholder."""
    return stamp(PLACEHOLDER)


def ensure_git():
    """Create the fixture's empty `.git` directory if a clone dropped it.

    Git refuses to track anything under a path component named `.git`, so the
    marker cannot be committed: it is recreated here instead. `_git_root` only
    checks that the directory exists, which is exactly what this provides.
    """
    marker = os.path.join(REPO, ".git")
    if not os.path.isdir(marker):
        os.makedirs(marker)
    return marker


def main(argv):
    if "--print" in argv:
        sys.stdout.write(fixture_path() + "\n")
        return 0
    stamp()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
