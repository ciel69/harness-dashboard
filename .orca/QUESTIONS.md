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

## 7. otel-metrics task 2, acceptance 2: the plugin exports no task key, and the collector cannot derive one

**Blocks:** acceptance 2 of `otel-metrics` task 2 — "two dispatches of one task give **two**
`session_id` series, `count(count by (session_id) (<token_series>{harness_task_key="<key>"})) >= 2`".
The other eight acceptance items are met and committed; this is the one that cannot be written as
specified without inventing a contract.

**What is measured.** The `@devtheops/opencode-plugin-otel` 2.1.0 exporter labels a token point with
exactly `agent`, `model`, `session_id`, `type`, `project_id` (+ the resource's `job=opencode`). There
is no attribute naming the worktree or the task:

* a span carries no directory/path/cwd attribute at all (checked attribute-by-attribute over 40
  traces: `session.id`, `project.id`, `agent.name`, `agent.type`, `tool.*`, `llm.*` — no path);
* `project.id` is **per repository, not per worktree**: the last 50 sessions span 3 distinct
  `project_id` values across 13 distinct directories, and `otel-2`, `otel-4` and `otel-1` all share
  `eadbb80d…`. So `project.id` cannot separate two dispatches of one task in two worktrees — which is
  exactly what acceptance 2 asks a label to do;
* the plugin's own source has `ctx.session.get()` (its return value includes `directory`), but it
  exports only `projectID` from it. `spanAttributes`/`resourceAttributes` are static strings read from
  `opencode.jsonc`, not per-directory.

Consequence: the only current carrier of `harness_task_key` in Prometheus is the `orca-orch` probe's
`target_info` (`harness_task_key="harness-dashboard/otel-verify"`), and that series is emitted by the
probe, not by the plugin's token counters. The acceptance query therefore cannot return 2 today, and
faking it (a static `spanAttributes` task key in the global `opencode.jsonc`) would be wrong: that
file is shared by every worktree, so every session would claim one task.

**Why it is not a "just build it" fix inside this task.** The join the harness already implements is
by *directory* (`sources/runtimes/join.py`: `.harness/dispatch.json` in the session's directory, ladder
`session-id`/`dir-window`/`dir`/`none`). To get a task key onto a token point the plane needs one of
three things, and each is a contract decision, not an implementation detail:

1. **The collector joins `session_id` → task key.** A `transform` cannot read the filesystem, so this
   needs the session's directory in the datapoint first — i.e. option 2 or 3 below, plus a
   `prometheus` relabel or a `signaltometrics`-style lookup. Task 3 territory.
2. **A local shim plugin** (beside `harness-spans.js`, which is already allowed to read the
   worktree) that calls `ctx.session.get()` and adds `harness.task_key` from
   `.harness/dispatch.json` via the plugin API. Needs an OpenCode plugin-API question: whether a
   second plugin can attach attributes to another plugin's exported points, or whether it must emit
   its own `_info`-style series the dashboard joins at query time.
3. **A Prometheus `relabel_configs`/join at query time**: the token series keeps `session_id`, and the
   dashboard's `token_series` variable becomes a two-step query joining on the session→task map the
   harness already ships (`session_facts.read_marker`). No new export at all; the price is that a
   Grafana panel carries the join, and acceptance 2's exact query would have to change to a
   `... * on (session_id) group_left ...` form against that map.

**Recommended answer:** take **option 3 for task 2** — leave the collector as committed (it does
`transform/semconv`, `transform/dropsession`, `transform/currency` and nothing else, as the brief
demands), and treat "the plugin's token series carries `harness_task_key`" as a **task 3/4 contract**
rather than a task 2 acceptance. Concretely: change acceptance 2 to read
`count(count by (session_id) (<token_series>{session_id=~".+"})) >= 2` for two known dispatches, and
add a separate acceptance that the session→task join exists (it does: `join_kind=session-id`,
confidence 1.0, from `.harness/dispatch.json`). That keeps every claim testable today and leaves the
export-side design — option 1 or 2 — to the task that adds `signaltometrics` and the logs pipeline.

**Second, smaller deviation to record in the matrix (not blocking):**

* **TTFT is absent.** `time_to_first_token_ms` exists in the ledger schema
  (`telemetry-plane/design.md`) and task 2's brief asks for it "if present". This exporter emits no
  first-token attribute — only `duration_ms` for the whole step — so `ops/otel/predicates.json`
  records `ttft_ms: null`. The matrix cell should be `—` rather than a number.
* **`retry.count` is absent** for the same class of reason: the plugin registers
  `opencode.retry.count`, but only a *scheduled API retry* increments it, and none occurred. The
  series will appear on its own the first time a provider retries; the matrix cell stays `—` until
  then (acceptance 7 allows exactly this).
* **`gen_ai.operation.name` is derived, not emitted.** The producer ships OpenInference
  `openinference.span.kind` (`LLM`/`TOOL`); the collector's `transform/semconv` writes
  `gen_ai.operation.name` (`chat`/`execute_tool`) from it, which is what `predicates.json` keys on.
  Verified on a live span: the probe's span now carries `gen_ai.operation.name`.
* **One real redaction gap was found and closed.** Measured on live spans, the producer sends
  `tool.parameters` carrying a real file's old/new text (an `edit` call to `release.ps1`), which the
  task 1 regex did not match. Added to `transform/redact` with `tool.result` and
  `llm.input_messages`/`llm.output_messages` (same content class). Verified by a synthetic span
  after the restart: `tool.parameters` and `gen_ai.prompt` are both gone, `session.id` became
  `session_id`, and `{ span.gen_ai.prompt != nil }` returns 0 traces.

**Docker Desktop stopped mid-session (owner's domain, not touched).** All Docker-dependent evidence
was captured while it was up and is quoted below; if the coordinator wants a re-run, they are the two
commands from the brief:

```
py -3 scripts/otel-gen-currency.py --check                                   # 0, ran green 3x
docker run --rm -v ${PWD}/ops/otel:/c -v otel-validate-otelcol:/var/lib/otelcol \
    otel/opentelemetry-collector-contrib:0.165.0 validate \
    --config=/c/otelcol.yaml --config=/c/currency.generated.yaml              # 0, ran green 3x
```

Last green run of both was at commit time on this branch, after the last edit to `otelcol.yaml`.

**Acceptance evidence collected while the stack was up (commit `21fbdee`):**

```
1. sum by (type) (claude_code_token_usage_tokens_total{session_id="ses_df87cbf4..."})
     input=55366  output=39860  reasoning=28226  cacheRead=12999936  cacheCreation=0
2. BLOCKED - see above
3. session_id ∩ harness_task_key = []      (5 session ids, 3 task keys, no overlap)
4. GET /api/dashboards/uid/otel-tokens -> 200, title=tokens-by-type
5. exit 0
6. exit 0
7. no retry series: registered but never incremented (no API retry occurred)
8. JSON OK, exit 0
9. { span.gen_ai.prompt != nil } -> 0 traces; { span.gen_ai.completion != nil } -> 0 traces
```

`harness_task_key` exists in Prometheus today only on `target_info`, emitted by the `orca-orch`
dispatch probe — never on a token series. That is the concrete shape of the gap above.



---
