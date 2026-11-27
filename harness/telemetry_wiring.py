"""The two halves one ingest pass is wired from, and the pass the producer calls.

`harness/telemetry/ingest.py` is the runtime-agnostic core, and
`tests/test_layering.py` keeps it off `journal_writer` (which writes the journal)
and off `sources.sessions` (which reads the store). The wiring has to live one
layer up: this module is directly under `harness/`, which the layer table treats
as `app`, and `app` may reach both - and may reach `telemetry`, so the direction
that matters is legal.

Two callers use it: `scripts/harness-ingest.py` (one JSON line for the timer) and
anything app-level that wants the pass in-process. Both get the same shipped
pair, so there is one wiring and not two.
"""
from __future__ import annotations


def shipped(store=None, state_dir=None):
    """`(journal, reader, registry)` - the writer half, the store half, the adapters.

    The registry is bound to the same store the reader will read: a pass over a
    copy (or a fixture) asks the adapters for the spans of the sessions it just
    read there, never the spans of the live store's. `store=None` leaves the
    adapters to resolve their own store, exactly as the reader does.
    """
    import harness.journal_writer.ingest_target as journal
    import harness.sources.runtimes as runtimes
    import harness.sources.sessions as sessions
    return journal, sessions, runtimes.REGISTRY.bind(store=store, state_dir=state_dir)


def run(db_path, store=None, state_dir=None, since=None):
    """One wired ingest pass, never raising; the summary dict, as `ingest` returns it."""
    from harness.telemetry.ingest import ingest
    journal, reader, registry = shipped(store=store, state_dir=state_dir)
    return ingest(db_path, store=store, state_dir=state_dir, since=since,
                  journal=journal, reader=reader, registry=registry)


class _Args:
    """The carrier `backfill.plan_with_warnings` reads its three sources from.

    All three are `None`, which is what makes the plan the Kiro half alone:
    `_other_rows` finds no ledger, no overhead file and no `orca-orch.json`, and the
    Kiro adapter still resolves its own store (`~/.kiro/sessions`) per call. The
    timer's other half is the ledger producer, and it writes those sources itself -
    a second read here would restate what it just wrote.
    """

    ledger = None
    overhead = None
    state = None


def backfill_kiro(db_path, state_dir=None, kiro_root=None):
    """The Kiro half of the journal: `plan_with_warnings` + `apply_plan`, never raising.

    The timer ran `harness/telemetry/ingest.py` and nothing else, so a fresh machine
    never saw a Kiro session row and the store's turns never became spans (the live
    journal held 457 rows and one `interaction` span). This is the one function that
    closes that gap: the writer's own plan over `~/.kiro/sessions`, applied to the
    journal at `db_path`, incremental by `attrs_json.kiroModifiedAt` so a second pass
    adds no row and opens no unchanged stream (`backfill.plan_with_warnings`).

    `state_dir` is the state directory whose default journal a caller without an
    explicit `db_path` would hit - passed into the connection carrier exactly as the
    producer resolves it, so a pass with `state_dir=None` agrees with the timer.
    `kiro_root` is the adapter's own store override (`backfill.plan_with_warnings`'s
    seam): `None` means `~/.kiro/sessions`, the timer's store; a test hands it a
    fixture. Returns `{"sessions": n, "spans": n, "warnings": [...]}`; a failure - a
    missing journal directory, an unavailable store, a write that throws - becomes
    `{"problems": [reason]}` and never an exception, because a non-zero exit on the
    timer is how the plane silently stops.
    """
    from harness.journal_writer import backfill, schema, tables
    args = type("Args", (), {"db": db_path, "_persisted_db": db_path,
                             "outbox": state_dir})()
    try:
        conn = schema.connect(args)
    except Exception as exc:  # noqa: BLE001 - the timer must not stop on a bad file
        return {"problems": ["journal: %s" % exc]}
    try:
        plan, warnings = backfill.plan_with_warnings(_Args(), kiro_root=kiro_root,
                                                    conn=conn)
        written = backfill.apply_plan(conn, plan, tables.insert_missing_task)
        schema.finish(conn)
    except Exception as exc:  # noqa: BLE001 - a failed plan is a summary, not a crash
        return {"problems": ["kiro: %s" % exc]}
    finally:
        schema.shutdown(conn)
    return {"sessions": len(written.sessions), "spans": len(written.spans),
            "warnings": warnings}


__all__ = ["backfill_kiro", "run", "shipped"]
