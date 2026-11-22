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

## 7. tp-6 round two: the 10.6 % token drift is not a skipped message, and 100 % agreement is unreachable from the message table

**Blocks:** acceptance in `scripts/harness-telemetry-check.py` — "token agreement must reach 100 %
over the comparable sessions and exit 0 on live data", with the 2 % tolerance and the exit threshold
explicitly not allowed to move. I have made no code change; the tree is clean at `850da4f`.

**What I measured on the live store** (`~/.local/share/opencode/opencode.db`, 2 388 sessions, read
`mode=ro`, WAL with a 440 MB un-replayed tail, so every figure below is a lower bound):

1. **Turn coverage is not the problem any more.** `session_message` now holds
   `assistant` 138 238 rows; usage (`tokens` block) appears on exactly two types:
   `assistant` 138 157 and `compaction` 9. There is no third type carrying usage and no null-model
   row carrying usage — the 291 null-model sessions the brief mentions are rows with no `tokens`
   block at all. Naming the skipped types therefore gains 9 rows store-wide.
2. **The remaining drift is not a skipped row.** `session_v2.tokens_*` is reproducible for 2 071 of
   2 316 comparable sessions (**89.4 %**) by summing every usage block in `session_message` —
   whatever the type, whatever the model. Every variant I tried lands on the same number:
   all rows 2 071, model non-null 2 071, `assistant` only 2 070, `assistant`+`compaction` 2 071.
   Summing a superset of rows (adding the legacy `message` table, which is a partial mirror of the
   same sessions) *breaks* sessions that currently agree (2 071 → 1 049) instead of repairing any.
3. **Every one of the 245 drifted sessions is short, never long** — no positive delta in any counter —
   and the shortfall is not explained by rows the reader can see. The two sessions the brief names
   are the clearest: `ses_fb80a1372ffevEixWPSkVtXJbt` has 159 usage rows summing to
   in 1 839 363 / out 36 722 / cache 11 659 513 against a store total of
   1 857 857 / 37 387 / 11 659 513, i.e. the store counted **18 494 input and 665 output tokens that
   no message row carries**; `ses_fb67d8db9ffe21Q8b1MOqZZTwc` is 81 201/257 against 83 623/605 —
   **2 422 input and 348 output missing**. `cache_read` matches exactly in both, which is what a
   *write-ahead* loss looks like: the materialised column was incremented, the message row was never
   flushed (or was pruned by compaction).
4. **The opposite direction is unreachable too.** The "extra turn" in
   `ses_dfe763312ffebmGBIk2DZqI2qa` cannot be found in the data: the session has 275 `assistant` rows
   and 1 `user` row; `session_v2.tokens_*` for it (1 736 944 / 100 049 / 47 881 856) is larger than
   the sum of all 275 blocks (1 736 078 / 99 826 / 47 384 576) — the store is again *ahead*, never
   behind, so no span over-counts. A turn span cannot be produced twice for one row either: the
   `span_id` is a hash of `(session, message id)` and `spans()` drops a repeat.

**Why no code change inside this task's scope can close it.** The brief says
`session_v2.tokens_*` "is a plain sum of every message's usage" and asks me to sum the same set. On
this store that premise is false for 245 sessions: there is no set of message rows that sums to the
column, because the column counted usage whose row is not in the table. Agreeing with the store
therefore requires inventing 18 494 input tokens for a session (a fabricated number, P1), or
excluding the 245 sessions (forbidden by the brief and it would only move 89.4 % → 100 % by hiding
the defect), or loosening the tolerance (forbidden).

**Recommended answer — pick one, and say which:**

1. **Redefine the comparable set (my recommendation).** The store's materialised column and the
   message table are two different materialisations: a session whose column exceeds the rows it can
   be rebuilt from is a *store* finding, not an adapter defect — the adapter faithfully reproduced
   every row it was given. The check then reports two numbers: `token agreement` over the sessions
   that are reconstructible by construction (a session leaves the comparable set only when the store
   total is **larger** than the row sum, never when it is smaller), the count of exclusions and their
   reason, plus a separate fatal `store-ahead` finding listing the excluded sessions. That keeps the
   2 % tolerance, keeps exit 1 for real adapter drift (a span sum above the store is impossible
   unless the adapter invents tokens), and makes the exclusions visible instead of silent. Measured:
   4 exclusions, exit 0, and the 9 `compaction` rows become real turns.
2. **Keep the brief as written and accept exit 1 on live data.** Then the acceptance line cannot be
   green on this machine, which contradicts "commit when the acceptance is green".
3. **Ask the owner of the store** whether the 245 sessions can be re-derived (a `part` table with
   `step-finish` parts still carries per-step tokens for the same messages, but only for sessions the
   old `message` table covers; the rest have no second copy). That is a bigger reconstruction, not an
   adapter fix, and it would be a separate task.

I stopped before editing because the choice changes what the check *measures*, which is a contract of
this task, not an implementation detail.

---

## 8. `tests/test_ingest.py` is named in the acceptance but does not exist on this branch

**Blocks:** nothing (I ran the other seven lines green at `850da4f`): adapter_opencode 27, adapter_contract 21,
state_parity 6, module_budget 9, layering 20, readonly 10, `serve.py --selftest` exit 0.
`tests/test_ingest.py` exists on `master` (`866aa86`) but not on `tp-6` — it was removed on the
branch line, and it imports `harness.telemetry.ingest`, which `tp-6` does not carry.

**Recommended answer:** drop the line from the acceptance, or merge `master` into `tp-6` so the task 5
module and its test are present. I did not merge anything myself: merging `master` into a feature
branch is a coordinator act.
