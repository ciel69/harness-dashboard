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


def run_live(db_path, state_dir=None, since=None):
    """One wired live pass: the plugin spool -> spans, never raising.

    The live reader (`telemetry/live.py`) takes only the journal half, because
    the spool is a file it opens itself; this is the one place the shipped
    writer meets it, exactly as `run` does for the transcript pass.
    """
    from harness.telemetry.live import ingest_spans
    journal, _reader, _registry = shipped()
    return ingest_spans(db_path, state_dir=state_dir, journal=journal, since=since)


__all__ = ["run", "run_live", "shipped"]
