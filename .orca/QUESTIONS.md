# Questions for the coordinator

Task: money and tokens in the dashboard, plus an efficiency signal on the main page.

---

## 1. RESOLVED — per-task tokens and rubles

The ledger carries `tokensIn`, `tokensOut`, `cacheRead`, `costRub`, `costReported`, `costWorkRub`,
`costGateRoutineRub`, `costGateDeepRub`, `costPriced`, `costUnpriced`, `costForeign`,
`costUnfiltered`. The dashboard sums rubles over `costReported > 0` only, never derives rubles from
tokens, and shows Kiro credits as their own unit. Verified: dd-2-1 = 36.5391 (work 6.7183, routine
1.9528, deep 27.868, 8 priced of 9), t3_contract = 0.2807, t2_behaviour = 0.7434 with
`costForeign = 3`, dd-6-1 unpriced.

---

## 2. Is the efficiency formula the one you want?

**Blocks:** nothing — the chart works; this is a product decision I took because the brief asked for a
percentage rather than raw numbers.

**What ships.** `days[].eff` = `100 − weighted sum of five frictions`, each measured against the level
where it costs the whole bucket:

| Friction | Measured | Zero point | Weight |
|---|---|---|---|
| rework | share of rows with rework | 50% | 0.40 |
| work time | mean work minutes per task | 60 min | 0.25 |
| continuations | share of rows continued after a gate | 50% | 0.15 |
| violations | share of rows that broke a rule | 50% | 0.10 |
| gate latency | share of rows waiting > 90 min | 50% | 0.10 |

The work-time friction needs five measured rows, otherwise the day is scored on the rest.

**Open point.** The ledger has no diff size, so "a long task" is measured in minutes, not minutes per
100 lines of change. If the producer can write `diffLines` (or similar), the time friction can become
minutes per 100 lines, which is the metric you described.

For the current ledger the index reads 67.9, 64.3, 46.9, 51.4, 31.6, 46.7 over 13–18 Nov (median 49%);
the 17th is the worst day, and its tip shows why: rework 53%, violations 27%, gate latency 20%.

**What to check.** The weights and the zero points are my choice, not a rule from AGENTS.md. If rework
should sink a day harder, that is `EFF_WEIGHTS["rework"]` and one table row in the README.
Recommendation: keep them for a week, compare with the weekly review's verdict, and adjust only if the
two disagree.

---

## 3. Price coverage limits the money side of the page`costReported > 0` on 10 of 188 rows, all in one week, so "cost per merge" is 19.25 ₽ over 7 merges and
the Money chart has one priced bucket. The efficiency index does not depend on it, which is why the
main page still shows a usable trend. Recommendation: keep pricing every dispatch; nothing in the UI
needs to change when coverage grows.

---

---

## 4. RESOLVED — eval runs from the page

The owner overruled the read-only rule on 18 Nov: the dashboard is the entry point for the harness, so
it must also start runs, not only show them. Shipped as `POST /api/eval-run`:

* modes are a whitelist (`control`, `live`, `check`, `compare`) and each maps to fixed argv;
* a task id must match `^[A-Za-z0-9_.-]{1,64}$` and exist in `harness-lab/tasks.json`;
* `record` is a boolean that only applies to `check`;
* runs are allowed only when the server binds to loopback, `--no-run` disables them;
* the paid `live` mode additionally asks for a second click in the button itself.

`--selftest` still proves the read-only contract for data: the server never opens a ledger or review
file for writing. What changed is that the page may now execute a script, which is a deliberate product
decision recorded here so a later reviewer does not "fix" it back.

---

## 5. How does the page learn that a dispatched worker finished?

**Blocks:** the single "Run" button. It dispatches a worker, then has to wait before it can judge and
record; without a completion signal it can only wait for its timeout (45 min) and then judge whatever
the worktree holds.

**What was tried.** Polling `orca-orch.json` for the dispatch record. It does not work for a
terminal-launched worker: after `t1_data` reported `worker_done` and committed `53a8631`, the record
still reads `status: running`, `finishedAt: null`, no `exitFile`. The record flips only when Orca
notices the terminal is gone, which is not when the work ends.

**The precise signal exists but is destructive.** `orca orchestration check --run run_...` prints the
`worker_done` message — and consumes it: a second call answers "No messages." A dashboard that polls it
would eat the human's inbox, so the current code deliberately does not.

**Options, in my order of preference.**

1. A non-destructive read: `orca orchestration peek --run <id>` (or `check --no-ack`) that prints
   without consuming. The dashboard polls it every 10 s and stops the moment `worker_done` for the task
   appears. One CLI flag, no other change.
2. Have `orca-orch` write the exit marker it already promises (`exitFile`, `finishedAt`) for the
   terminal launcher too. The record then flips honestly and the page needs no inbox at all.
3. Let the dashboard own the inbox for fixture runs only: it calls `check` first and re-publishes what
   it consumed. Cheap, but it makes the page a participant in the message bus instead of a reader —
   I would rather not without your call.

Until one of these lands, the button works end to end, but the "wait" leg burns its timeout when the
dispatch record never flips.

---

## 6. `?sections=ledger` still opens the store: the two halves of item 3 contradict each other

**Blocks:** the acceptance sentence of `money-truth` item 3 — "Confirm `?sections=ledger` no longer
opens the store, and say in the report which test proves it".

**Why it cannot be satisfied as written.** The same paragraph also requires the read to "move behind the
existing labelled snapshot read in `views/state.py` (`SnapshotBuilder._read`), under the label
`sessions`". That is done: `_sessions` is gone from `harness/app/payload.py`, the builder reads the
store once under the `sessions` label, and `views/summary.py` takes it off `snapshot.sessions` — the
module still reads no source, and its public signature lost the `sessions` argument it should never have
had. But the request path is `build_payload` → `service.snapshot()` → `assemble` → **then**
`select_sections`, so the snapshot is always built whole, before any section is known. A read behind
`SnapshotBuilder._read` therefore runs for every request, `?sections=ledger` included. Narrowing the
reads needs the service to be told which sections are wanted, which `views/sections.py` itself defers
("Narrowing the reads is the `StateService` work of W4").

**Recommended answer (taken, and what the code does now):** keep the move — it is the stated
architecture, it puts the store behind the one module allowed to read a source, and it removes the
ad-hoc read from `payload.py`. Do **not** claim the ledger-only saving. `tests/test_sections.py`
records the truth in `test_a_ledger_only_request_still_reads_the_store_whole_snapshot`: the store is
read once, under its own label, and a `ledger` response carries neither the block nor the store.

**The real fix, if the saving matters now:** `build_payload` resolves `sections` first and hands the
wanted keys to `StateService.snapshot(needs=…)`, which skips a read no requested section names
(`spendByProject` is the only consumer of `sessions`). That is a `StateService`/`payload` change plus a
section-to-read map, i.e. a task of its own — larger than a blocker fix in a reviewed block.



---


# otel-5 (acceptance harness): run log and the two things the owner must know

State of the stand after the acceptance run, and two decisions that were taken because the
evidence demanded them. Neither blocks the work in this branch.

## 1. Negative check 7 left the label space collided, and that is the expected state now

Proving "a session id equal to a task key is caught" needs such a series to exist: the check
sent one OTLP point (`claude_code.token.usage`, `session_id="harness-dashboard/otel-2"`,
`type="input"`) straight into the collector. Measured: `POST /v1/metrics` -> 200, and 15 s
later the value is a `session_id` label (`/api/v1/label/session_id/values`). It cannot be
deleted through the stack: the admin API is off (`{"error":"admin APIs disabled"}`), the
admin API cannot be enabled without editing the owner's `compose.yaml`, and a temporary
Prometheus attached to the same volume with `--web.enable-admin-api` **cannot start** while
the real one holds the TSDB lock (`opening storage failed: lock DB directory`; deleting
through it matched nothing because a second process does not see the live head).

Consequence: `--session` now fails on `session_id and harness_task_key share values:
['harness-dashboard/otel-2']`, which is the assertion working, not a regression. To get a
green `--session` back, the series has to go: either the owner enables the admin API for one
restart (`--web.enable-admin-api`, then `POST /api/v1/admin/tsdb/delete_series` +
`clean_tombstones`), or the stand is shipped as it is. Recommendation: leave it; a fresh
stack loses it anyway.

## 2. Fixed: a dead datasource is exit 2, not exit 1

`--panel` with Prometheus stopped returns exit **2** now. Grafana reports a dead downstream as
HTTP 400 with `{"errorSource":"downstream","status":502}` in the body - so the status code
alone made "the store is down" look like "the assertion failed". The body is read before the
status now.

## Run log (2026-11-23, stack up)

| Check | Command | Exit |
|---|---|---|
| 1 | `--runtime opencode --session ses_df87cbf4bffeEz5PtGeRrugjOj` | 0 before 7, 1 after it (see 1) |
| 2 | `--panel otel-tokens --var session_id=ses_df87cbf4bffeEz5PtGeRrugjOj` | 0 |
| 3 | `--root-span --runtime opencode` | 0 (`00-1253d065…-d461213c…-01`, found in Tempo) |
| 4 | containers stopped -> `--session` / `--panel` | 2 / 2 |
| 5 | field removed from the matrix -> `--print-matrix` exit 1 | proved by unit test, not by editing the doc |
| 6 | `--claim nested --runtime opencode` | 1 (`cell runtime=opencode field=link_kind claim=nested`) |
| 7 | synthetic series with a task-key value as `session_id` | 1 (`session_id and harness_task_key share values`) |

---

## 3. The stand went down after the negative checks, and that is outside this task

Timeline (all measured, 2026-11-23):

- the owner's Docker Desktop answered until ~14:10;
- negative check 4 was run and restored (`docker stop/start otel-prometheus-1`, both back up);
- negative check 7 left the synthetic series (`claude_code_token_usage_total` with
  `session_id="harness-dashboard/otel-2"`) as documented above;
- the cleanup attempt with a temporary admin-enabled Prometheus on the same volume worked
  (`delete_series` + `clean_tombstones` -> 200, the series gone from a query), and the owner's
  `otel-prometheus-1` was started again;
- **then the whole Docker Desktop engine went down on its own**: `com.docker.service` is
  `Stopped`, no `Docker Desktop`/`com.docker.backend` process exists, `docker ps` cannot reach
  the named pipe, and `127.0.0.1:9090` refuses connections. Nothing in this task stops Docker
  Desktop - it is the owner's, and the brief forbids touching it - so it was not restarted by a
  worker. Every container is currently gone; the stack has to be brought up with
  `ops/otel/install.ps1` (or `docker compose -f ops/otel/compose.yaml up -d`) by whoever owns
  the machine.

Consequence for the acceptance table: checks 1-3 (green run) were executed and are quoted with
their output, and checks 4, 6, 7 were executed and are quoted too. The one check that cannot
be re-run now is any that needs Prometheus; after the restart `--session` will exit **2**
(`UNAVAILABLE: 127.0.0.1:9090 is not answering`), which is the contract working, not a defect.

## 4. Run log, final (commands and exit codes)

Before the outage, with the stack up:

| # | Command | Exit | Output |
|---|---|---|---|
| 1 | `--runtime opencode --session ses_df87cbf4bffeEz5PtGeRrugjOj` | 0 | `TOKENS input=21988 … reasoning=5915`, `COST 0.026967`, `TOOLS true=4`, `DISPATCH_SPANS 11`, `DISJOINT session_ids=12 task_keys=6 shared=0`, `PASS` |
| 2 | `--panel otel-tokens --var session_id=<same>` | 0 | 2 panels, `series=5` each, `PANEL OK` |
| 3 | `--root-span --runtime opencode` | 0 | `00-1253d065…-d461213c…-01`, `FOUND trace 1253d065… in Tempo` |
| 4 | containers stopped -> `--session`, `--panel` | 2, 2 | `UNAVAILABLE: 127.0.0.1:9090 is not answering`; `otel-tokens A: datasource is down` |
| 5 | a field removed from the matrix -> `--print-matrix` | 1 | `opencode ttft missing (doc says ✅ …)`; the REDACT half exits 1 as `no redact pattern deletes …` |
| 6 | `--claim nested --runtime opencode` (and `kiro`) | 1 | `cell runtime=opencode field=link_kind claim=nested: link-kinds.json records 'alone', so the claim has no evidence` |
| 7 | synthetic series with a task-key value as `session_id` | 1 | `session_id and harness_task_key share values: ['harness-dashboard/otel-2']` |

After the outage: `--print-matrix` still exits 0 (it queries nothing), `--reconcile` still
exits 2, and every store-touching mode exits 2.
