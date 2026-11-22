"""`views/outcomes.py` - the task outcome a session fact carries (tp-10a).

The Agents screen's `cost_per_dispatch` counts the dispatches whose task the
journal records as `merged`; that sentence is only true if the outcome on the
fact is the ledger's own fact and not a second reading of the same columns. The
join is this module's whole job and its only three rules are here, out of
`views/state.py` so the builder stays inside the module budget
(`test_module_budget.py`).

* **The ledger's vocabulary is one thing.** `OUTCOMES` is re-exported by
  `views/state.py` for the block modules of `views/`, because requirement 2.7
  keeps `harness.sources` out of a renderer. A module that needs the set takes
  it from there; this one needs no vocabulary at all, only the values the reads
  already produced.
* **The journal answers first, the ledger second** - and the journal has a
  third step, because `journal._borrow_from_files` hands a task the journal
  never dispatched the ledger row's own fields under `source == "files"`. That
  row answers in the journal's place, so the ledger does not get to override it.
* **The key is compared, not string-matched.** Case and a trailing slash do not
  make two tasks out of one; a join on the raw string would silently answer for
  neither of them.

A task absent from both reads has no outcome (`None`), never `active`: "nobody
said" and "still running" are different sentences, and only one of them is true.

Read-only by construction: it reads two already-read lists and opens nothing.
"""


def task_key(value):
    """An Orca task key compared on its own terms: lower case, no trailing slash."""
    if not isinstance(value, str):
        return None
    key = value.strip().replace("\\", "/").rstrip("/")
    while key.startswith("./"):
        key = key[2:]
    return key.lower() or None


def _outcome_of(row):
    """`(key, outcome)` of one lifecycle row, or None when it answers nothing."""
    if not isinstance(row, dict):
        return None
    key = task_key(row.get("key"))
    outcome = row.get("outcome")
    if not key or not isinstance(outcome, str) or not outcome.strip():
        return None
    return key, outcome.strip()


def task_outcomes(journal, ledger):
    """`{task_key: outcome}`: the ledger's rows, overridden by the journal's.

    Build order is the precedence: the ledger is written first and the journal
    overwrites it, so a task the journal names answers from the journal (its own
    row, or the row it borrowed from the ledger) and the rest answer from the
    file. Both passes normalise the key through `task_key`.
    """
    outcomes = {}
    for source in (ledger or (), (journal or {}).get("rows") or ()):
        for row in source:
            pair = _outcome_of(row)
            if pair:
                outcomes[pair[0]] = pair[1]
    return outcomes


def with_outcomes(session_facts, journal, ledger):
    """The session facts with their dispatch's `outcome` attached.

    `session_facts` is `read_session_facts`' `{"sessions", "warnings"}` dict.
    A fact's `task_key` names the Orca task the launcher dispatched, and the
    journal (or the ledger it falls back to) already answers that task's
    outcome. A fact whose task is in neither read keeps no outcome, and a
    non-dispatch fact is never given one - it belongs to no task, and an
    outcome on it would let a conversation count as a merged dispatch.

    The dict is copied, never mutated: the snapshot's read is also the block's
    input, and one block's label must not move under another's feet.
    """
    if not isinstance(session_facts, dict):
        return session_facts
    outcomes = task_outcomes(journal, ledger)
    sessions = []
    for fact in session_facts.get("sessions") or ():
        key = task_key(fact.get("task_key"))
        outcome = outcomes.get(key) if key and fact.get("origin") == "dispatch" else None
        sessions.append(dict(fact, outcome=outcome))
    return dict(session_facts, sessions=sessions)


__all__ = ["task_key", "task_outcomes", "with_outcomes"]
