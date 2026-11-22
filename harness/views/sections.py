"""`views/sections.py` - the section registry and the `?sections=` selection (W3b2).

One table says what the payload is made of, and one function cuts the payload
down to the part a caller asked for. `SECTION_REGISTRY` names every top-level
key of `/api/state` and every block of `summary` the client renders on its own:
a key that is in the payload and not here, or here and not in the payload, is a
registry that has drifted, and `tests/test_sections.py` holds the two lists
equal against the committed golden.

`select_sections(full, requested)` is the whole selection, and it is the only
one: `harness/app/handlers/state.py` passes `?sections=` from the URL into it,
and `harness/app/cli.py` passes `--sections a,b` into the same call, so there is
no second implementation to drift. Three behaviours, and no fourth:

* **No selection** (`None`, or the empty string) -> `full` itself, untouched.
  A request without `?sections=` is today's payload, byte for byte; the golden
  of `tests/test_state_parity.py` must not move.
* **A selection** -> exactly the named sections, in the order they were asked
  for, plus `generatedAt` - the one key the page needs to know what it is
  looking at, always sent. Requesting a block of `summary` gives that block on
  the whole `summary` dict, and `summary.generatedAt` is a block of its own.
* **An unknown, empty or duplicate name** -> `ValueError` naming the word, so
  the request fails loudly instead of rendering a board that quietly lost a
  panel. A duplicate would silently render one key twice, so it is refused too.
  An unknown name also lists the sections that *are* known, so the caller reads
  the answer instead of the registry.

A section key **is a payload key**: selection returns a subset of the payload
and never renames a key. The task rows are `ledger`; `tasks` is a screen name
from the design document and is not a section, which is why `?sections=tasks`
is refused rather than translated.

`lazy` says "omitted unless asked for", and it is decided by cost, not by taste.
In this wave it is a claim about the **response**, not about the read: the
payload is still built whole, and the selection is what a narrowed request does
not carry (`summary.build` and `summary.freshness` are the two blocks that are
only built when their own input is present, so they are `lazy` for exactly the
reason the payload omits them; `summary.specsOnDisk` is built by the one spec
scan, and comes with it).

The three expensive sections, and why each one is `lazy`:

* `overhead` - the whole overhead ledger is re-read and re-spent to build
  `summary.overhead` (and again per project); a single panel does not pay for
  the history of every machine session.
* `activity` - it carries the calendar's year series: a year of buckets and a
  second `build_spend` call over the same rows, the heaviest block of the
  summary and one the page draws last.
* `specs` - the spec table is cut per spec over every task row and joins the
  per-repo credit index; the Review and Rules panels render without it.

`revision` is the identity of the state a payload was cut from: `build_payload`
(`harness/app/payload.py`, W4b) takes it as a content hash over the payload it
serves and the registry names it here as a top-level section so the completeness
test sees the two lists equal. Narrowing the reads is still W4b's work; this
wave only declares the key.

Read-only by construction: nothing here opens a file. `full` arrives already
built, and the selection only drops keys and copies dicts.

One gap, stated plainly so nobody assumes otherwise: the lazy sources are still
**read**. `build_state` runs for the whole request before `select_sections` is
called, so `--sections ledger` opens the overhead log and the spec scan exactly
as the full build does - a directory placed where `harness-overhead.jsonl`
belongs kills a `--sections ledger` run with `PermissionError`, not a payload
without it. What the selection narrows is the response: the requested keys and
nothing else go on the wire, and `harness-overhead.jsonl` is not in it. Narrowing
the reads is the `StateService` work of W4, where they are memoised and cut to
the requested keys, together with `revision`.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

# The one key a selection always carries: the page has to know what snapshot it
# is rendering before it can answer a question about one block of it.
ALWAYS = "generatedAt"


@dataclass(frozen=True)
class SectionSpec:
    """One section of the payload: what it is, what it costs, when it ships."""

    key: str              # the payload key, e.g. "ledger" or "summary.activity"
    sources: tuple[str, ...]   # which reads it needs, by the builder's labels
    cost: str             # "cheap" | "expensive"
    lazy: bool            # omitted unless asked for


# The top-level keys of `/api/state`. `sources` names the labels of
# `SnapshotBuilder` (`views/state.py`) rather than a file, so the registry and
# the builder cannot disagree about what a read is called.
_TOP_LEVEL = (
    SectionSpec("allowRun", ("server-context",), "cheap", False),
    SectionSpec("evalTasks", ("eval-tasks",), "cheap", False),
    SectionSpec("evals", ("evals",), "cheap", False),
    SectionSpec(ALWAYS, ("clock",), "cheap", False),
    SectionSpec("ledger", ("ledger", "journal", "orcaKeys"), "cheap", False),
    SectionSpec("orcaSpaces", ("orca",), "cheap", False),
    SectionSpec("overhead", ("overhead",), "expensive", True),
    SectionSpec("reviews", ("reviews",), "cheap", False),
    SectionSpec("revision", ("clock", "memo"), "cheap", False),
    SectionSpec("rules", ("rules",), "cheap", False),
    SectionSpec("sources", ("paths",), "cheap", False),
    SectionSpec("summary", ("ledger", "rules", "reviews", "evals", "overhead",
                            "dispatches", "repos", "specs", "pricing", "account",
                            "journal", "sessionFacts", "agents", "logs", "proposals"),
                "cheap", False),
    SectionSpec("warnings", ("ledger", "rules", "reviews", "evals", "overhead",
                             "dispatches", "pricing", "repos", "specs", "account",
                             "journal"), "cheap", False),
)

# The blocks of `summary` the client renders separately. The order is the one
# `views/summary.py` assembles them in, so a reader can compare the two lists.
_SUMMARY = (
    # One row per agent off the owner's contract and the session facts (task 10).
    SectionSpec("agents", ("agents", "sessionFacts"), "cheap", False),
    SectionSpec("activity", ("ledger", "journal", "overhead", "spend"), "expensive", True),
    SectionSpec("build", ("build-root",), "cheap", True),
    SectionSpec("cost", ("ledger", "journal", "overhead", "pricing"), "cheap", False),
    SectionSpec("counts", ("ledger", "journal"), "cheap", False),
    SectionSpec("credits", ("ledger", "journal", "pricing"), "cheap", False),
    SectionSpec("days", ("ledger", "journal"), "cheap", False),
    # One row per agent, and the agent x project matrix with its sessions (task 12).
    SectionSpec("efficiency", ("sessionFacts", "ledger", "journal"), "cheap", False),
    SectionSpec("evals", ("evals",), "cheap", False),
    SectionSpec("fixShare", ("ledger", "journal"), "cheap", False),
    SectionSpec("freshness", ("ledger", "orca"), "cheap", True),
    SectionSpec(ALWAYS, ("clock",), "cheap", False),
    SectionSpec("limits", ("policy",), "cheap", False),
    # Counts per error_class off the runtime logs, and the analyst's proposals (task 19).
    SectionSpec("logs", ("logs", "sessionFacts", "agents"), "cheap", False),
    SectionSpec("money", ("ledger", "overhead", "pricing", "account"), "cheap", False),
    SectionSpec("overhead", ("overhead",), "expensive", True),
    SectionSpec("projects", ("ledger", "journal", "overhead", "pricing"), "cheap", False),
    SectionSpec("proposals", ("proposals",), "cheap", False),
    SectionSpec("specs", ("ledger", "journal", "pricing"), "expensive", True),
    SectionSpec("specsOnDisk", ("repos", "specs", "journal"), "cheap", False),
    # One row per session off the store's `sessionFacts` read: the origin and
    # liveness counts, beside the money the same store was spent through
    # (telemetry-plane 1). Cheap: the costs are counters over rows already read.
    SectionSpec("sessions", ("sessionFacts",), "cheap", False),
    SectionSpec("spend", ("ledger", "journal", "overhead", "pricing", "account"),
                "cheap", False),
    # The OpenCode store's own money per project, beside `money` (money-truth 2.1):
    # a second reader of the same spend, never a substitute for the bill.
    SectionSpec("spendByProject", ("sessions", "pricing", "ledger"), "cheap", False),
    SectionSpec("sync", ("journal", "dispatches"), "cheap", False),
    SectionSpec("tokens", ("ledger", "journal"), "cheap", False),
    SectionSpec("violations", ("ledger", "journal", "rules"), "cheap", False),
    SectionSpec("warnings", ("ledger", "rules", "reviews", "evals", "overhead",
                             "dispatches", "pricing", "repos", "specs", "account",
                             "journal"), "cheap", False),
    SectionSpec("weeks", ("ledger", "journal"), "cheap", False),
    SectionSpec("window", ("ledger", "journal"), "cheap", False),
    SectionSpec("workP90", ("ledger", "journal"), "cheap", False),
)


def _keyed(specs, where):
    """`{key: spec}` for one table, refusing a key written twice in it."""
    table = {}
    for spec in specs:
        if spec.key in table:
            raise ValueError("duplicate section in %s: %s" % (where, spec.key))
        table[spec.key] = spec
    return table


# Both halves, and the dotted names that reach the summary blocks. A bare
# `overhead` is the top-level list the page reads as a ledger; `summary.overhead`
# is the priced block it renders - the two are different sections with one word
# in common, which is why the registry names the block with its parent.
SECTION_REGISTRY = dict(_keyed(_TOP_LEVEL, "the payload"))
SECTION_REGISTRY.update(
    {"summary." + spec.key: spec for spec in _keyed(_SUMMARY, "summary").values()})

# What a selection may name: every top-level key, every summary block by its
# `summary.<key>` spelling, and the bare `<key>` of a block as the shortcut the
# page actually wants (`?sections=activity` is `summary.activity`).
ALIASES = {spec.key: "summary." + spec.key
           for key, spec in SECTION_REGISTRY.items()
           if key.startswith("summary.")}


def resolve(names):
    """The canonical registry key a requested name stands for.

    `ledger,summary.activity` style names come off a URL or a command line, so
    they are trimmed here and matched exactly: a top-level key keeps its
    spelling, `summary.<block>` names a block, and a bare block name is the
    shortcut for the same block.

    An unknown name is refused with the list of what does exist: the caller
    gets the answer from the message instead of reading the registry.
    """
    name = str(names).strip()
    if not name:
        raise ValueError("empty section name (%s)" % known_sections())
    if name in SECTION_REGISTRY:
        return name
    if name in ALIASES:
        return ALIASES[name]
    raise ValueError("unknown section: %s (%s)" % (name, known_sections()))


def known_sections():
    """The names a selection may use, sorted, for an error to quote.

    Built from `SECTION_REGISTRY`, so a section added to the table is named by
    the next refusal without a second list to keep in step. Block shortcuts are
    included because `?sections=activity` is a name that works.
    """
    return ", ".join(sorted(set(SECTION_REGISTRY) | set(ALIASES)))


def split_sections(value):
    """`"ledger,reviews"` -> the names in order; `None`/`""` -> `None` (no selection).

    A trailing comma is a typo, not an empty section: it is dropped, while an
    empty *word* between two commas (`ledger,,reviews`) is left to `resolve` to
    report. `","` is a selection of one empty word, so it fails there too.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    names = [part.strip() for part in text.split(",")]
    while len(names) > 1 and names[-1] == "":
        names.pop()
    return names


def _requested(value):
    """The canonical keys a selection asks for, in the order it names them."""
    names = split_sections(value)
    if names is None:
        return None
    keys = []
    for name in names:
        key = resolve(name)
        if key in keys:
            raise ValueError("duplicate section: %s" % name)
        keys.append(key)
    return keys


def select_sections(full, requested=None):
    """The payload for `requested`, or `full` itself when nothing was asked.

    `requested` is a `?sections=` string or a sequence of names. `generatedAt`
    is always present - it is the stamp of the payload, not a section a caller
    could usefully omit. A `summary.<block>` name returns that block on the
    whole `summary` dict, and the dict keeps `generatedAt` for the same reason.
    """
    if requested is not None and not isinstance(requested, str):
        requested = ",".join(str(name) for name in requested)
    keys = _requested(requested)
    if keys is None:
        return full
    selected = copy.deepcopy(full)
    out = {}
    # The stamp comes first and is never taken from the copy twice: a top-level
    # `generatedAt` and a `summary.generatedAt` are the same instant, and the
    # page reads it from whichever one it finds.
    for key in [ALWAYS] + [key for key in keys if key != ALWAYS]:
        if key.startswith("summary."):
            block = key.split(".", 1)[1]
            summary = out.get("summary")
            if summary is None:
                summary = {"generatedAt": (selected.get("summary") or {}).get(ALWAYS)}
                out["summary"] = summary
            if block == ALWAYS:
                continue  # the stamp is already on the dict
            summary[block] = (selected.get("summary") or {}).get(block)
            continue
        out[key] = selected.get(key)
    return out
