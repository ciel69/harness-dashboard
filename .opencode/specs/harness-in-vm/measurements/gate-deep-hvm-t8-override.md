# Gate record — `hvm-t8` (routine → deep, deep overridden)

- **Task:** `harness-in-vm` task 8 — ingest: three routes, the token, the body limit, the journal write.
- **Head:** `45ecd5441989` (base `2cb3ab3`). Merged into `feature/harness-in-vm` as `4579460`.
- **Routine:** `reviewer` (flash) → `NEEDS DEEP REVIEW`; it judged everything outside the five scoped
  files non-blocker and asked for the depth where it matters (auth + migration).
- **Deep:** `litellm-deep/claude-opus-5.5` → **no verdict**, `Budget has been exceeded! Key=lane-pv-deep`
  (1.4549 against 1.4450). Kiro is retired as a gate runtime (no headless mode in the installed CLI).
- **Verdict on record: APPROVED by conductor override**, under the standing order.

## Conductor's own verification of the deep-scope points

- **Token:** `hmac.compare_digest` at `handlers/ingest.py:191`; `os.environ` occurs in that file only in
  two comments (lines 24, 68) — the handler reads nothing from the environment. Configuration arrives
  through `ServerContext.ingest` (`server.py:134`, `IngestConfig = ingest_handler.IngestConfig`).
- **Router:** the ingest branch is imported and wired ahead of `otel_handler`, the three names are in
  `ROUTES` (`server.py:67`), and the block's `needs` is `("journalSessions", "journal", "presence")`
  (`collectors/presence.py:51`) — the note that the block lives in `presence.py`, not `agents.py`,
  matches the tree; the task's file list named the wrong file.
- **Migration:** `EVENT_COLUMNS_V2 = {"external_id": "TEXT"}` (`schema.py:148`),
  `_add_missing_event_columns` guarded by `PRAGMA table_info`, one `ALTER TABLE events ADD COLUMN`,
  then `CREATE UNIQUE INDEX IF NOT EXISTS … ON events(external_id)` — idempotent on reopen.
  `events.id` is untouched; `presence` is created with `IF NOT EXISTS` and no `DELETE` of its rows.
- **Suite:** `tests/test_ingest.py` → `Ran 56 tests ... OK` (the new route class carries every negative
  code: 401, 411, 413, 405+`Allow`, 404 when ingest is off, 400, 409, 503, and "the token is in no
  response body"); `test_http` + `test_readonly` + `test_blocks_complete` → 24 passed / 33 subtests;
  the enumerating subset `-k "ingest or http or readonly or blocks or server or layering or
  state_parity"` → 213 passed / 72 subtests; `tests/test_views_presence.py` → 20 passed;
  `serve.py --selftest` → ok.

## Finding raised against the worker (already corrected before the commit)

It edited `.opencode/specs/live-dashboard/design.md` — another spec's text, which belongs to the
architect. Reverted with `git checkout --` before committing; the change was factually right (the
`agents.presence` row and its prose) and is therefore **debt for the architect**: the published table
at `live-dashboard/design.md:148` is now stale relative to `harness-in-vm` R4.9.
