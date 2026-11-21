"""Build the committed OpenCode store fixture (`tests/fixtures/state-dir/opencode.db`).

    py -3 tests/fixtures/refresh_sessions.py

The store is a real SQLite file with the two tables `sources/sessions.py` reads,
`session_v2` and `session_message`, and a handful of sessions that exercise every
rule of `money-truth` 2.1: both project markers, one project spelled twice (case
and space), a session with no directory, a provider split across one session, an
unpriced session and a message with no model at all. `--dump-state` resolves it
through `state_dir`, so the parity golden is a fixed document.
"""
import json
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "state-dir", "opencode.db")

SCHEMA = (
    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, model TEXT,"
    " cost REAL, time_created INTEGER)",
    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT,"
    " seq INTEGER, time_created INTEGER, data TEXT)",
)

# (session, directory, started_at_ms) - one marker of each rule.
SESSIONS = (
    ("ses_fx_cinderhold", "E:/my-projects/cinderhold/worktree-a", 1794000000000),
    ("ses_fx_kanji_one", "E:/my-projects/kanji-flow/src", 1794010000000),
    ("ses_fx_kanji_two", "E:/my-projects/Kanji Flow/", 1794020000000),
    ("ses_fx_orca", "C:\\Users\\fx\\orca\\workspaces\\harness-dashboard\\mt-sessions",
     1794030000000),
    ("ses_fx_elsewhere", "C:/Users/fx/AppData/Local/Temp/scratch", 1794040000000),
    ("ses_fx_nodir", None, 1794050000000),
)

# (session, type, provider, cost, tokens) - the message rows, one JSON each.
MESSAGES = (
    ("ses_fx_cinderhold", "assistant", "plusvibe", 42.382625, (100, 20, 0, 900, 10)),
    ("ses_fx_cinderhold", "assistant", "plusvibe", 9.0, (10, 2, 0, 100, 0)),
    # One session that fell back between two providers mid-flight.
    ("ses_fx_kanji_one", "assistant", "deepseek", 0.5, (5, 1, 0, 50, 0)),
    ("ses_fx_kanji_one", "assistant", "plusvibe", 7.2022, (7, 1, 0, 70, 0)),
    # The other spelling of the same project, merged into one row.
    ("ses_fx_kanji_two", "assistant", "deepseek", 0.25, (3, 1, 0, 30, 0)),
    ("ses_fx_orca", "assistant", "deepseek", 1.75, (9, 3, 0, 90, 0)),
    ("ses_fx_elsewhere", "assistant", "deepseek", 2.0, (4, 1, 0, 40, 0)),
    # No model at all: real money with no name.
    ("ses_fx_nodir", "assistant", None, 3.5, (6, 1, 0, 60, 0)),
    # A priced row cost 0: the session is unpriced, the tokens are still counted.
    ("ses_fx_cinderhold", "assistant", "plusvibe", 0.0, (1, 0, 0, 0, 0)),
)


def data_of(provider, cost, tokens):
    entry = {"cost": cost,
             "tokens": {"input": tokens[0], "output": tokens[1],
                        "reasoning": tokens[2],
                        "cache": {"read": tokens[3], "write": tokens[4]}}}
    if provider:
        entry["model"] = {"providerID": provider, "id": "%s-model" % provider}
    return json.dumps(entry)


def main():
    if os.path.exists(STORE):
        os.remove(STORE)
    connection = sqlite3.connect(STORE)
    try:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.executemany(
            "insert into session_v2 (id, directory, model, cost, time_created)"
            " values (?, ?, NULL, 0.0, ?)", SESSIONS)
        rows = [("msg_%s_%d" % (session, index), session, kind, index,
                 1794000000000 + index, data_of(provider, cost, tokens))
                for index, (session, kind, provider, cost, tokens)
                in enumerate(MESSAGES)]
        connection.executemany(
            "insert into session_message (id, session_id, type, seq, time_created, data)"
            " values (?, ?, ?, ?, ?, ?)", rows)
        # A message that is not a model turn at all: no `cost`, so it is skipped.
        connection.execute(
            "insert into session_message (id, session_id, type, seq, time_created, data)"
            " values (?, ?, 'user', 99, 1794000000000, ?)",
            ("ses_fx_cinderhold_user", "ses_fx_cinderhold", json.dumps({"text": "hi"})))
        connection.commit()
    finally:
        connection.close()
    print("wrote %s" % STORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
