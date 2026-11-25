# Questions for the coordinator

## BLOCKING — frontend-vue task 15 (`fe-15`): the first slice-owned i18n keys redden `web/tests/i18n-keys.test.ts`, whose `en` catalogue predates slice catalogues

**Blocks:** only the repo-wide suite (`npm test`, 1 file / 1 test). **The task's own acceptance
commands are all green, measured:** `npx vitest run --config web/vitest.config.ts
src/widgets/otel-coverage` → **8/8, exit 0**; `node scripts/check-fsd.mjs` → **0**;
`npm run typecheck` → **0**. Everything the brief lists is created and nothing else.

**What happens.** `web/tests/i18n-keys.test.ts` (task 6's file) checks that every literal `t('…')`
written in `web/src` names a key "the `en` catalogue has" — and builds that catalogue from
`legacy.en.json` **only** (`EN = JSON.parse(fs.readFileSync(…/legacy.en.json))`, line 40). Its own
header says "Today `web/src` holds no `t()` call at all — the pages arrive in tasks 12-22". Task
15 is the first task to write new keys (`obs.coverage.*`), and the spec puts them in the slice's
own `i18n/{en,ru}.json` (design.md line 60 and line 174; the brief: "i18n: keys in the slice's own
`i18n/en.json` + `i18n/ru.json`"). The checker cannot see them:

```
web/src/widgets/otel-coverage/OtelCoverage.vue:22 obs.coverage.title
web/src/widgets/otel-coverage/OtelCoverage.vue:23 obs.coverage.subtitle
web/src/widgets/otel-coverage/OtelCoverage.vue:30 obs.coverage.noData
web/src/widgets/otel-coverage/OtelCoverage.vue:31 obs.coverage.unavailable
web/src/widgets/otel-coverage/OtelCoverage.vue:32 obs.coverage.loading
web/src/widgets/otel-coverage/model/to-option.ts:84 obs.coverage.data
web/src/widgets/otel-coverage/model/to-option.ts:86 obs.coverage.noData
web/src/widgets/otel-coverage/model/to-option.ts:88 obs.coverage.notAttributable
web/src/widgets/otel-coverage/model/to-option.ts:215 obs.coverage.title
```

(Interpolated `` t(`obs.coverage.field.${field}`) `` is skipped by design — that part is fine.)

**Why it cannot pass from inside this file list.** The merged money slice passes the same check
only because its keys (`money.*`, `spend.*`) are mechanical ports that already live in
`legacy.en.json`. No spelling of a new key inside `web/src/widgets/otel-coverage/**` changes the
checker's `EN`, and the six files the brief allows are all inside that slice. Every remaining UI
task hits the same wall: 13, 14 and 17-22 all add `obs.*` keys of their own.

**Recommended answer (pick one).**

1. **Preferred — authorise a 3-line edit to `web/tests/i18n-keys.test.ts` (task 6's file list,
   one file):** build `EN` as the union the client actually loads — `legacy.en.json` merged with
   every `web/src/**/i18n/en.json` collected by `import.meta.glob` — the exact union
   `i18n-parity.test.ts` already builds on the `ru` side and the one task 12's
   `i18n-register.ts` registers. All of the test's own negatives keep biting: a typo'd key is
   still missing from every table, a hidden key in a comment is still not a call, a dynamic key
   is still skipped. I can make this edit on the next dispatch, or:
2. **The conductor makes the mechanical edit itself** (the established route for one-line data
   edits) and task 15 merges as-is.
3. **Accept the scoped acceptance as this task's evidence** (`src/widgets/otel-coverage` 8/8) and
   leave `npm test` red until task 12 — the cheapest in dispatches and the most expensive in
   truth: every later UI task inherits a red suite and files this same question again.

---

## NOT BLOCKING — frontend-vue task 15 (`fe-15`): ECharts' dev-mode heatmap guard vs the chart layer's registered components — a decision for the owner, not for this slice

**Blocks:** nothing — all acceptance commands pass. This is a discovered product gap the owner
should decide on, recorded here so it is not lost in a per-task report.

**Measured.** `echarts@6.1.0` throws `"Heatmap must use with visualMap"` from
`HeatmapView.render` (node_modules/echarts/lib/chart/heatmap/HeatmapView.js:109-113) for every
cartesian heatmap whenever `process.env.NODE_ENV !== 'production'`, whether or not a `visualMap`
exists. The shipped bundle never meets it — `web/vite.config.ts` pins
`process.env.NODE_ENV = "production"`, where the guard is compiled out and the heatmap renders
from the data items' own `itemStyle` (this widget's design). But `vite dev` and vitest run
dev-mode, and `VisualMapComponent` is **not** in `echarts-setup.ts`'s `REGISTERED` list (task 7's
contract, pinned by `BaseChart.test.ts`'s `REGISTERED_NAMES` assertion) — so in dev no heatmap
mounts a chart at all (`BaseChart` catches the throw; the widget's reading table still renders,
so the view degrades to the table alone). The widget's test runs under
`vi.stubEnv("NODE_ENV", "production")` — the condition the app ships — with the reasoning in a
comment at the top of `OtelCoverage.test.ts`.

**Recommended answer (pick one).**

1. **Preferred — register `VisualMapComponent`** in `web/src/shared/ui/chart/echarts-setup.ts`
   (add `"visualMap"` to `REGISTERED` and the one name to `BaseChart.test.ts`'s expected list;
   ~2 lines + 1 array entry). Task 7's files, so it needs its own authorization or a
   conductor-made edit; it makes heatmaps render in dev, matching production.
2. **Accept dev-degraded rendering:** the chart appears only in production builds; the reading
   table carries the view in dev. Zero further edits; the stub stays in the widget's test.
3. **Fold option 1 into the next task that touches the chart layer** and keep the stub until
   then — the risk is only that dev quietly shows no canvas for all six OTel views' future
   heatmaps, which is how gaps like this survive to production.

---

## BLOCKING — frontend-vue task 11 (fix round): the three blockers are done, but acceptance 1 needs one line outside `entities/money`

**What is implemented and green now** (all three blockers of the previous gate):

* `lib/i18n-harness.ts`, `lib/i18n-alias.ts`, `lib/legacy-messages.ts` are **deleted**; there is no
  stub `t()` and no alias mock left in the slice.
* Production imports the real runtime (`import { t } from "../../../shared/i18n"` in
  `reconciliation.ts` and `provider-spend.ts`), and both owner tests register the **real** shipped
  dictionary into that same registry — no copied fixture, no helper file.
* Non-blockers fixed: `reconciliation.ts` uses `(block.warnings || [])` like the legacy source, and
  the both-languages `it` in `reconciliation.test.ts` is split into an `en` test and a `ru` test.

**Measured, all 0:** `npx vitest run --config web/vitest.config.ts src/entities/money` → 2 files,
**16 tests passed**; `node tests/money-recon.test.mjs` → 0; `node tests/spend-providers.test.mjs`
→ 0; `node scripts/check-fsd.mjs` → 0; `npm run typecheck` → 0.

**What does not pass: acceptance 1, `npx vitest run web/src/entities/money`, and it cannot pass from
inside this slice.** That command runs vitest with **no config** (root printed as the repo root, not
`web/`), so the `@` alias from `web/vite.config.ts` does not exist. The previous round hid that behind
a stub; now that the real module is imported, the failure is inside `shared/i18n` itself:

```
Error: Cannot find package '@/shared/config' imported from .../web/src/shared/i18n/registry.ts
 ❯ web/src/shared/i18n/registry.ts:23
   import { LANG_KEY, LANGUAGES, type Language } from "@/shared/config";
```

A probe confirmed the same for a bare `@/shared/i18n` import from any test
(`Error: Cannot find package '@/shared/i18n'`), so no spelling of the import in `web/src/entities/money/**`
can fix it, and the file list forbids touching `web/src/shared/i18n/**`.

**Recommended answer (pick one).**

1. **Preferred — allow two one-line edits outside the slice**: `web/src/shared/i18n/registry.ts:23` and
   `web/src/shared/i18n/index.ts:22` change `"@/shared/config"` to `"../config"`. That is legal for the
   FSD check (a segment entry is the public API of `shared/config`, and the checker resolves it to
   `shared/config/index.ts`), typecheck-clean, and makes the real i18n load with or without the alias —
   the bare command then passes with the current code, unchanged.
2. **Alternative — add a root `vitest.config.ts`** that re-exports `web/vitest.config.ts`, so
   `npx vitest` resolves `@` without `--config`. One new file outside the slice; the tests themselves
   stay as they are.
3. **If the intent is only "no stub, real module"** — accept
   `npx vitest run --config web/vitest.config.ts src/entities/money` (16/16, exit 0) as the evidence for
   this task and drop the bare command from acceptance. `npm test` already loads the web config, so the
   project's own test command is green.

### Second, smaller deviation to confirm

Blocker 3 asks the tests to `import legacy.en.json` / `legacy.ru.json` as ordinary imports. That is a
**`DEEP-IMPORT`** under `scripts/check-fsd.mjs` — measured with a probe: `entities/money/lib/x.test.ts:2
DEEP-IMPORT`, `check-fsd` exit 1 — because only `shared/i18n/index.ts` is public and the slice may not
touch another segment's files. Since `shared/i18n/index.ts` does not re-export the tables and cannot be
edited under this file list, the tests collect the shipped tables with
`import.meta.glob("../../../shared/i18n/legacy.*.json", { eager: true })` — the same mechanism
`app/i18n-register.ts` uses for every catalogue, and the one `check-fsd` documents as allowed. The
registered strings are the real file contents, not a copy. If a plain import is required instead, that
needs `export { default as legacyEn } from "./legacy.en.json"` in `shared/i18n/index.ts`, i.e. option 1's
file list widened by one line.

---

## otel-metrics task 10 (fix round): `compared = 0` on this machine, and why it is the honest number

**Not a blocker for the seven blockers** — all seven are implemented and both suites are green
(`tests/test_otel_accept.py` 77 OK, `tests/test_otel_gates.py` 47 OK). This note explains the one
acceptance line the brief expects and what it reads here.

**Measured, `--since 2026-11-23 --until 2026-11-24`:**

```
compared=0 excluded=22 disagree=0        opencode 0/19, kiro,opencode 0/1, (none) 0/2
excluded fidelity-none=22
day 2026-11-23 booked=283.9859 confirmedRub=2148.3761 band=21.4838 DISAGREE
```

`compared=0` because `ops/otel/link-kinds.json` is `{}` on this machine: per `docs/otel-stack.md`
line 364 an empty file means **every** runtime is `alone`, i.e. no runtime → dispatch link is proven.
The old code forced `opencode` to `full` with a hardcoded name (blocker 6); removing that list is what
turns 187 compared rows into 22 `fidelity-none` rows. Writing `{"opencode": "nested"}` into the file
would restore the old comparison, but that is task 6's proof to write, not this task's, so it is not
done here.

The sessions of that window additionally carry no dispatch: `.harness/dispatch.json` is removed when a
dispatch closes, so `sessions_in` finds no marker for 23.11 and the second half of the link
(`session-id`, confidence 1.0) is absent too. A marker present **now** does give a comparison — pinned
in `test_a_proven_link_with_a_marker_compares` (5 counters + the cost row).

**Decision taken** (per the conductor's standing order, the recommended option): the code is correct
and the file stays as task 6 left it; `disagree=0` is not written into `docs/otel-proof.md` and no band
is widened. The day line stays `DISAGREE` and visible, because `Σ costRub` and `spendTodayRub` are not
the same measurement (M4/M8: unpriced rows are not in `costRub`).

**What the owner may want to decide:** whether `link-kinds.json` should carry `opencode` → `nested` /
`attribute` on the strength of task 6's evidence already in `docs/telemetry-plane.md` §4. If yes, that
is a one-line data edit and `compared` jumps back to the 187-row figure with the token disagreements
the task-10 report already named.

---

## BLOCKING — otel-metrics task 13 (`rt-7b`, fix round): `harness/app/jobs.py` is 456 lines against a 400 budget

**Blocks:** only the module-budget test. Everything the brief asks for is done and green:
`py -3 tests/test_jobs_events.py` -> **29 tests, OK**, `test_realtime`, `test_bus`, `test_jobs`,
`test_ws`, `test_layering`, `test_state_parity`, `test_readonly` all 0.

**The number, measured.** `master`: 395 lines (inside the budget). `70dcec1` (the previous half of this
same task): **415 — already over**, so `test_module_budget.py::test_real_package_is_within_budget`
was **red before this dispatch**, which is why the earlier 90.2 credits report did not mention it.
This round's wire-budget fix adds 41 net lines, so the worktree is at **456**.

The previous round filed this exact blocker (below; it predicted 417 off a 395 base that had already
moved to 415) and no answer came back. The file list in this brief is
`jobs.py`, `protocol.py`, `test_jobs_events.py`, `docs/backend-architecture.md` — so the three ways out
are all forbidden by the brief:

* adding `"app/jobs.py"` to `ALLOWED` in `tests/test_module_budget.py` — not a listed file;
* splitting `jobs.py` (e.g. `harness/app/job_frames.py`) — a new file, not a listed file;
* deleting pre-existing module docstrings to buy 56 lines — the drive-by refactor the brief forbids.

**Recommended answer (pick one).**
1. **Preferred — add `tests/test_module_budget.py` to the file list** and ship one entry:
   `"app/jobs.py": "output_tail + the wire-budget retry (otel-metrics 13) took it from 395 to 456; the split goes with the eval-runner wave"`.
   That is the mechanism requirement 5.3 documents for exactly this case, and it is one visible line.
2. **Cleaner — authorise a new `harness/app/job_frames.py`** holding `output_tail` + `terminal_frame`
   (and the protocol's `job_frame` helper can stay where it is); `jobs.py` drops back to ~415, still
   over, so this alone does not close the budget — it must land with option 1 for HEAD's 415 too.
3. **Cheapest — authorise trimming the pre-existing module/class docstrings** of `jobs.py` by ~56
   lines. I can do it, but it is scope creep and the diff stops being reviewable as this task.

Option 1 is my recommendation: the 415 was inherited, the 41 is mine, and no further code change can
make a 415-line file fit a 400-line budget without a split the brief does not allow.

---

# Superseded: the previous round's version of the same question

It said 417 because it measured against a 395-line base before `70dcec1` landed at 415. The
recommendation (one `ALLOWED` entry in `tests/test_module_budget.py`) is unchanged.

---

# Earlier questions (money / efficiency page)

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

## BLOCKING — otel-metrics task 10 (`otel-10`): a real disagreement appeared, and R7.3 forbids widening the tolerance

**Blocks:** only the `PASS task10 … disagree=0` line and its acceptance (brief items 1, 2 and 3).
Everything else the brief asks for is implemented and working: the mode runs, the per-runtime table
prints, the per-reason exclusion lines print, the three exit codes behave as R7.10 says, and
`docs/otel-stack.md` carries the "Сверка и расхождения" section.

**The number, measured (window `2026-11-23..2026-11-24`).**

```
RECONCILE since=2026-11-23 until=2026-11-24  (tolerances frozen by R7.2)
  runtime        compared excluded disagree
  opencode            187        9       22
compared=187 excluded=11 disagree=22      -> exit 1
day 2026-11-23 booked=242.6036 confirmedRub=1011.0506 band=10.1051 DISAGREE
```

**What disagrees, and why it is not a defect in this task.** Every one of the 22 is a *token*
counter, and always the same shape: `session_v2.tokens_*` is **ahead** of what Prometheus recorded.
Measured on one small session (`ses_df86eea27ffeU9D17UD79K7yIj`): Prometheus' `input` is 202, the
store's `tokens_input` is 654; the producer's series is **flat at 202 from its first sample to its
last** (16:00:58 UTC), i.e. it really did report 202 — the store's column is the outlier. This is the
project's own known finding: `py -3 scripts/harness-telemetry-check.py` reports
`store-token-gap: 262 session(s) where session_v2 tokens_* exceeds the sum of its own rows
(7204196 tokens missing in total) … a finding about the store, not the adapter`, and the sessions it
names (`ses_df86eea27ffe…`, `ses_df872ac66ffe…`, `ses_df85d4ff2ffe…`, `ses_df862db01ffe…`,
`ses_df7e7ae30ffe…`) are exactly mine. Prometheus and the store's *message rows* agree; the
materialised column does not.

The day rule also disagrees, and that one is a **unit mismatch I cannot resolve from the spec**: the
ledger books `242.60 ₽` for 23.11 across 16 rows, while `plusvibe.spendTodayRub` reads `1011.05 ₽`.
Those are the same day and the same provider, but the board's own documents (`views/reconcile.py`
`book-over-bill`, `docs/money-rules.md` §5) say **no day in the window exceeds the bill** and treat
`costRub` as a *lower* bound (unpriced dispatches exist), so a like-for-like day comparison is not
defined by anything I can read. I did not call that a `disagree` (a day is reported, not counted) and
I did not bend it into agreement.

**Why I stopped instead of finishing.** The brief's rule 3 is explicit: *"If a disagreement appears:
stop, print the table, do not widen a tolerance (R7.3)."* Writing `disagree=0` would be false; making
the band swallow 452/654 is widening a tolerance; excluding the store's ahead rows would be dressing
a disagreement as an exclusion. All three are forbidden, so the `PASS task10` line is not written.

**Recommended answer (pick one).**
1. **Preferred — accept the finding as the task's result and amend the record.** Write the proof line
   as something the check can re-derive, e.g.
   `PASS task10 compared=187 disagree=22 since=2026-11-23 until=2026-11-24 reason=store-token-gap`,
   and let `.opencode/specs/telemetry-plane/tasks.md` record that task 10's comparison *found* the
   pre-existing `store-token-gap` rather than *caused* it. Then `--check-proof` must compare `22`, not
   `0`, and `otel_gates.py::TASK10_LINE` (which hard-codes `disagree=0`) needs one line changed. That
   is a spec/gate edit, i.e. yours, not mine.
2. **Fix the store first, then re-run task 10.** The gap is a producer/writer bug (`session_v2.tokens_*`
   written ahead of the message rows), tracked by `harness-telemetry-check.py`; task 10 becomes green
   for free once it is zero. Costs one more task, but leaves no amended contract behind.
3. **If the intent is "tokens are compared against the ledger, not the store"** — say so, and I will
   re-point the token truth at the ledger's `tokensIn`/`tokensOut`/`cacheRead`. I did **not** choose
   this silently because a ledger row is the *task*'s sum over several sessions, so it cannot be held
   against one session's series (the module's own docstring says so); it would also hide the gap.

Also confirm the day rule for option 1/2: compare `Σ costRub` with `spendTodayRub` (and expect a
standing gap), or drop the day comparison to a reported number with no verdict, as it is now.



---
