"""The live-terminal list the dispatch reconcile reads, and never guesses about.

`.opencode/specs/metrics-reconcile/design.md`, «Живые терминалы»: the source is
`orca terminal list --json` -> `result.terminals`, the same call `Get-Terminals`
makes in `orca-orch.ps1`. The launcher signs a terminal with the full dispatch id
(`d-<utc>-<rand>`), so "this dispatch is alive" is "its id is inside some
terminal's `title`".

This module is separate from `backfill.py` for one reason: the package's layers
allow `subprocess` nowhere but `app/jobs.py` and `sources/external/`, and the
reconcile lives in `journal_writer`. Keeping the one `subprocess.run` in a module
of its own makes the exception a path, not a whole writer - `test_layering.py`
names this file next to those two.

The rule the caller depends on is *unverifiable*, not *empty*: `None` means "the
answer could not be read", and then no row is closed by age. An empty list would
be a claim that no worker is alive, which this module is never allowed to make on
the strength of a failed call or a partial one.
"""
import json
import subprocess

# The command, and how long a stuck Orca may hold an ingest pass. The ingest is a
# fifteen-minute timer; a lookup that cannot answer in twenty seconds is the same
# as no answer at all.
TERMINAL_COMMAND = ("orca", "terminal", "list", "--json")
TERMINAL_TIMEOUT_SECONDS = 20.0


def titles_of(payload):
    """The `title` of every terminal in a parsed answer, or `None` when unrecognised.

    The documented shape is `{"result": {"terminals": [{"title": ...}, ...]}}`.
    Anything else - no `result`, no `terminals`, a terminal without a string
    title - is `None`. A truncated list is `None` too: it may be missing exactly
    the terminal whose dispatch is being judged, and closing a live worker is the
    one mistake the design forbids.
    """
    result = payload.get("result") if isinstance(payload, dict) else None
    found = result.get("terminals") if isinstance(result, dict) else None
    if not isinstance(found, list) or result.get("truncated"):
        return None
    titles = []
    for terminal in found:
        if not isinstance(terminal, dict) or not isinstance(terminal.get("title"), str):
            return None
        titles.append(terminal["title"])
    return titles


def live_terminal_titles():
    """`orca terminal list --json` read into titles, or `None` when unverifiable.

    No `orca` on PATH, a non-zero exit and unparsable JSON are all `None`: the
    caller then keeps every aged dispatch `running` and reports
    `terminals-unverifiable`, which is the conservative answer the design picks.
    """
    try:
        finished = subprocess.run(TERMINAL_COMMAND, capture_output=True, text=True,
                                  timeout=TERMINAL_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    if finished.returncode != 0:
        return None
    try:
        return titles_of(json.loads(finished.stdout or ""))
    except ValueError:
        return None


__all__ = ["TERMINAL_COMMAND", "TERMINAL_TIMEOUT_SECONDS", "live_terminal_titles",
           "titles_of"]
