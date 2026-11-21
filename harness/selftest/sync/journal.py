"""The engine: the properties of the journal read path, one line each.

Every case uses its own temp SQLite file in a throwaway state dir: the owner's
real `harness.db` is never opened by `--selftest`. The schema is created here
with the same DDL the writer uses, so a column renamed in `harness-db.py` fails
this check too.

The cases are grouped where the journal read path already separates them:

* `claims.py`  - the claims a `~` marker and a dispatch produce;
* `running.py` - `sync.state`: is anything running, and is it stalled;
* `markers.py` - spec markers, task outcomes and the history borrow.

`CheckJournal` owns the throwaway databases and the one reader every case goes
through, so a case never spells `sqlite3` or `load_db_state` itself.
"""
import datetime as dt
import os
import sqlite3
import sys
import tempfile

from harness.config import resolve_paths
from harness.selftest.fixtures import DB_SCHEMA_SQL
from harness.selftest.support import SourceCache, load_db_state, load_ledger
from harness.sources.journal_rows import empty_claim
from harness.views.sync import build_sync

# The demo spec every synthetic task belongs to: the journal joins a task to its
# marker by (repo, spec name, number), so the name has to be one value.
SPEC = ".kiro/specs/demo/tasks.md"


class CheckJournal:
    """The throwaway databases one `--selftest-sync` run builds.

    `make_db` creates a state dir and a journal with the writer's DDL, inserts the
    rows a case asks for and returns the path map; `read` is the one reader
    (`load_db_state` through the adapter), and `state_of` is the shape the sync
    block is built from. Every temp directory is removed by `cleanup`.
    """

    def __init__(self):
        self.holders = []

    # -- the databases ------------------------------------------------------ #
    def make_db(self, tasks=(), dispatches=(), costs=(), spec_items=(), last_event=None):
        """A throwaway state dir and journal holding exactly these rows."""
        holder = tempfile.TemporaryDirectory(prefix="sync-")
        self.holders.append(holder)
        paths = resolve_paths(holder.name, os.path.join(holder.name, "evals.jsonl"))
        conn = sqlite3.connect(paths["db"])
        try:
            conn.executescript(DB_SCHEMA_SQL)
            conn.execute("INSERT INTO schema_meta (version) VALUES (1)")
            for task in tasks:
                values = dict({"base": "", "base_commit": "", "branch": "", "parent": "",
                               "status": "active", "created_at": None, "closed_at": None,
                               "merged_at": None, "merge_head": None,
                               "last_commit_at": None, "last_commit_sha": None}, **task)
                conn.execute(
                    "INSERT INTO tasks (key, repo, task, spec, task_num, base, base_commit, "
                    "branch, parent, status, created_at, closed_at, merged_at, merge_head, "
                    "last_commit_at, last_commit_sha, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (values["key"], values.get("repo"), values.get("task"), values.get("spec"),
                     values.get("task_num"), values["base"], values["base_commit"],
                     values["branch"], values["parent"], values["status"],
                     values["created_at"], values["closed_at"], values["merged_at"],
                     values["merge_head"], values["last_commit_at"],
                     values["last_commit_sha"], values.get("updated_at") or "2026-11-19T00:00:00Z"))
            for item in dispatches:
                conn.execute(
                    "INSERT INTO dispatches (id, task_key, role, agent, runtime, model, "
                    "brief_path, started_at, finished_at, exit_code, status, credits, "
                    "cost_rub, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["id"], item["task_key"], None, None, None, None, None,
                     item.get("started_at"), item.get("finished_at"), None,
                     item.get("status"), None, None,
                     "2026-11-19T00:00:00Z"))
            for item in costs:
                conn.execute(
                    "INSERT INTO costs (key, repo, spec, task, created_at, runtime, "
                    "model, cost_rub, cost_work_rub, cost_gate_routine_rub, "
                    "cost_gate_deep_rub, credits, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["key"], item.get("repo"), item.get("spec"), item.get("task"),
                     None, item.get("runtime"), item.get("model"),
                     item.get("cost_rub"), item.get("cost_work_rub"),
                     item.get("cost_gate_routine_rub"), item.get("cost_gate_deep_rub"),
                     item.get("credits"), "2026-11-19T00:00:00Z"))
            for item in spec_items:
                conn.execute(
                    "INSERT INTO spec_items (repo, spec, num, marker, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (item["repo"], item["spec"], item["num"], item["marker"],
                     "2026-11-19T00:00:00Z"))
            if last_event:
                conn.execute("INSERT INTO events (at, kind, task_key, payload) "
                             "VALUES (?, 'task-created', NULL, NULL)", (last_event,))
            conn.commit()
        finally:
            conn.close()
        return paths

    def execute(self, paths, sql, parameters=()):
        """One statement against a throwaway journal the case already made."""
        conn = sqlite3.connect(paths["db"])
        try:
            conn.execute(sql, parameters)
            conn.commit()
        finally:
            conn.close()

    # -- the readers -------------------------------------------------------- #
    def read(self, paths, file_rows=None):
        """The journal read of a throwaway database (`load_db_state`)."""
        return load_db_state(paths["db"], set(), file_rows=file_rows)

    def claim_of(self, paths, key):
        """One claim from a throwaway journal, or `{}`."""
        return self.read(paths)["claims"].get(key) or {}

    def state_of(self, paths, file_rows=None):
        """(journal, rows, sync block) for a throwaway journal.

        `rows` fall back to the ledger snapshot when the journal has none, and
        every row is given the claim the journal derived for it - the two things
        `build_sync` compares.
        """
        journal = self.read(paths, file_rows=file_rows)
        rows = journal["rows"] or [dict(row, claim=empty_claim())
                                   for row in load_ledger(SourceCache(), paths["ledger"])[0]]
        for row in rows:
            if "claim" not in row:
                row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        return journal, rows, build_sync(journal["info"], journal["rows"], rows,
                                         history_from_files=journal.get("historyFromFiles"),
                                         dispatches=journal.get("dispatches"))

    # -- the helpers every case shares -------------------------------------- #
    @staticmethod
    def ago(minutes):
        """An ISO stamp `minutes` in the past, in the journal's own shape."""
        moment = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)
        return moment.isoformat().replace("+00:00", "Z")

    @staticmethod
    def task(key, **kw):
        """One `tasks` row of the demo spec."""
        return dict({"key": key, "repo": "demo", "task": key.split("/")[-1],
                     "spec": SPEC, "task_num": key.split("/")[-1]}, **kw)

    @staticmethod
    def marker(num, repo="demo", spec=SPEC, mark="~"):
        """One `spec_items` row."""
        return dict(repo=repo, spec=spec, num=num, marker=mark)

    def cleanup(self):
        for holder in self.holders:
            holder.cleanup()
        self.holders = []


def report_line(failures, label):
    """Print the group's failure banner and return the count unchanged."""
    if failures:
        print("SELFTEST-SYNC failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
