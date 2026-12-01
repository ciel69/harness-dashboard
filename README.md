# Harness dashboard

A local, **read-only** dashboard for the agent-harness feedback loop: it answers *is the harness
healthy, and what is degrading?* It reads the harness ledger, the rule registry, the weekly review
files and the eval runs, then renders an overview, a task table, the rule registry, an eval matrix
and the latest review.

The interface speaks **Russian or English** (switch in the header, remembered per browser), and every
task shows what it **cost in rubles** and how many **tokens** it burned — in the table, in the detail
panel, on the Money tab and in the efficiency block on the Overview. Money is summed over priced rows
only and always travels with its coverage: a row whose billing could not be priced is unknown, never
free.

**Combined pricing:** The tasks table shows **one approximate total per task** (≈ N ₽) that combines the
exact OpenCode price and the Kiro estimate when both are known. Hover the value to see the split. When
only one price exists, the ≈ sign disappears. Sorting by price uses the measured OpenCode cost only,
ignoring the estimate. **All numeric columns name their unit** in the header (`₽`, `мин`, `токены`), and
every duration value carries its unit (`мин` or `ч` at ≥ 60 min). A cell without a measurement shows a
dash, never `0`.

Kiro credits are a third unit with no ruble price of their own, so they are valued **separately**, as a
dated estimate read from an owner-authored price file. The **Overview hero value** includes the Kiro
estimate when present (≈ sign appears), while sub-lines keep the measured split and add one Kiro estimate
line. The estimate is also shown in the task price column when available. See *The money block* and *Kiro
credit valuation* for details.

No CDN. Python 3 standard library server plus a Vue 3 + TypeScript client in `web/`, built with
Vite into `dist/`, charts drawn with ECharts. Works fully offline. Architecture, layers, commands
and the "no data is not zero" rules are in [`docs/frontend.md`](docs/frontend.md).

## Build the client

```powershell
npm install        # once
npm run build      # web/src/app/main.ts -> dist/app.js, dist/app.css (+ .map), dist/build.json
npm run watch      # rebuild on every source change
npm test           # Vitest (jsdom) over web/**/*.test.ts
npm run typecheck  # vue-tsc --noEmit
npm run check:fsd  # FSD layers and slice boundaries in web/src
```

`dist/` is **not committed**: it is a generated bundle, the gate reviews sources rather than a
single artefact, and a commit that only re-bundles would bury the real change. The page shows
a banner instead when the bundle is missing or older than its sources, and `/app.js` or `/app.css`
answers 503 with the command to run. `npm run build` stays the only build command: `scripts/build.mjs`
is a thin wrapper over the Vite JS API and writes the same `dist/app.js` and `dist/build.json`
contract, so `serve.py` and `build_status()` are unchanged.

## Run

```powershell
cd E:\my-projects\harness-dashboard
py -3 serve.py                       # http://127.0.0.1:8787
py -3 serve.py --port 9000 --host 127.0.0.1
py -3 serve.py --state-dir C:\Users\me\.config\opencode\state
py -3 serve.py --evals E:\my-projects\harness-lab\evals.jsonl
py -3 serve.py --credits-pricing .\tests\fixtures\credits\credits.pricing.sample.json
py -3 serve.py --selftest            # parse every source, print counts, exit 1 on a problem
py -3 serve.py --dump-state %USERPROFILE%\.config\opencode\state   # one JSON document on stdout, no port
py -3 serve.py --dump-state .\tests\fixtures\state-dir --blocks overview.kpi,tasks.rows --now 2026-11-20T12:00:00Z
```

`--dump-state <dir>` prints one JSON document and exits without binding a port: every block of the
registry is collected once into memory, the blocks' `data` fragments are merged into one object, and
`generatedAt` plus `summary.generatedAt` are stamped with the dump clock. `warnings` is the union of
the blocks' own warnings - not the old snapshot's list. The document is not a reproduction of any
previous route; it is the blocks' union.

`--blocks a,b` (with `--dump-state`) narrows the dump to the named block ids (`tasks.rows`,
`overview.kpi`, …); the default is every block. `--now <ISO8601>` fixes the reference clock, so a
dump is repeatable across runs; without it the real UTC clock is used.

The state directory also carries the block sources below. The server opens every file
`mode=ro`-style with `open(..., "r")` and caches each by `(mtime_ns, size)`, so a block re-reads only
what moved. A dump and a server share the same readers.

`--credits-pricing <path>` points the valuation at another price file than the default one in the state
directory. That is how a run is checked against the sample fixture without the owner's live file.

**The server reads the orchestrator's SQLite.** `%USERPROFILE%\.config\opencode\state\harness.db` is the
journal the orchestrator writes at the moment of each event (created, dispatched, gated, closed), and it is
the source of every task row when it has any: `tasks`, `dispatches`, `gates` and the `spec_items` markers
build the rows, `costs` carries the money and the credits, and the journal's own read records where the
rows came from (`db` / `files`) and how many seconds behind the last event it is - the source of the
`stale-claim` rule below. The file is opened `mode=ro` and is
never created or written; a missing database is a state, not an error, and the file snapshot (ledger +
`orca-orch.json`) remains both the fallback when it is absent and the money source for any task `backfill`
has not priced yet. A `[~]` task with no commit after its dispatch raises a `stale-claim`
violation.

`--selftest` prints one line per source (ledger, rules, reviews, evals, overhead, credits-pricing,
specs-on-disk) and fails on a malformed line, a missing required field or a missing ledger/rules file. A
missing `evals.jsonl`, `harness-overhead.jsonl` or `harness-credits-pricing.json` is not a failure: all
three views are documented to start empty.

The `specs-on-disk` lines are a contract check on the fixture in `tests/fixtures/specs/` - three spec
directories, one of them a `tasks.md` that is not UTF-8 at all - not a count of the live tree. One line
per correctness property: an entry for every directory with a `tasks.md`, the counters closing, a
shared spec name across two repositories raising `spec-name-collision`, a broken file giving zeros plus
`spec-unreadable` instead of an exception, and `stale` clearing once the ledger has a row. The live scan
depends on the owner's `orca-orch.json` and is not part of `--selftest`, so a missing repository shows
up as a warning on the page, not as an exit code.

The `credits-pricing` line is a contract check, not a count. It reports the live file (`ok` with its
tier and FX counts, `not found - empty state allowed`, or a failure when the live file is invalid), then
checks the fixtures: three packages on one date with two FX dates in the sample, the expected refusal
`credits-pricing-invalid:fx.validFrom` from the broken one, synthetic rows before the first period and
without a date, the coverage arithmetic, the key list of `summary.credits.valuation`, both rate groups
carrying their own tier and FX numbers, and a tier appended at a later date leaving earlier rows
unchanged to the kopeck. It also compares a snapshot of `summary.cost` and `summary.overhead.totalRub`
with and without a price file: the estimate may not move measured money.

Money the producer lost can be repaired without re-running a worker:

| Command | What it does |
|---|---|
| `orca-orch.ps1 reprice [-Task <repo>/<task>]` | restores a dispatch's `model` from the OpenCode session of its worktree when the dispatch was started without `-Model`, then prices it once through the PlusVibe window; a dispatch that already has `costRub` is never touched, with or without `-Task` |

Default sources:

| Source | Path | Required |
|---|---|---|
| Ledger | `%USERPROFILE%\.config\opencode\state\harness-ledger.jsonl` | yes |
| Rule registry | `%USERPROFILE%\.config\opencode\state\harness-rules.jsonl` | yes |
| Reviews | `%USERPROFILE%\.config\opencode\state\harness-reviews\harness-review-*.json` | yes (may be zero files) |
| Eval runs | `E:\my-projects\harness-lab\evals.jsonl` | no |
| Overhead | `%USERPROFILE%\.config\opencode\state\harness-overhead.jsonl` | if present - a missing file is an empty state, not an error |
| Kiro price file | `%USERPROFILE%\.config\opencode\state\harness-credits-pricing.json` (override: `--credits-pricing <path>`) | no - read-only, absent means `valuationStatus = "missing"`, which is an empty state |
| Spec directories | `<repo>\.kiro\specs\<name>\tasks.md` and `<repo>\.opencode\specs\<name>\tasks.md` for every repository in `%USERPROFILE%\.config\opencode\state\orca-orch.json` | no - read-only and derived, nothing is written (see *Spec directories on disk*) |
| Journal | `%USERPROFILE%\.config\opencode\state\harness.db` (SQLite, opened `mode=ro`) | no - absent means the journal reads `files` as its source, and the ledger is then the task source |

Endpoints: `GET /`, `/index.html`, `/app.js` and `/app.css` (the bundle in `dist/`), `/app.js.map`,
`/README.md`, `/health`, the block socket `/api/live`, and the `/api/otel/*` surface below. There is no
snapshot route: every page draws its blocks from the boot block in `/` and then from `/api/live`, so
**Refresh** exists only because a reload reads a fresh boot block. See *The live channel - `/api/live`*.

### The OTEL stack proxy - `/api/otel/*`

The page shows Grafana, Prometheus and Tempo numbers, and those three answer on
three ports. Rather than let the browser talk to three origins, one prefix
forwards to them: `/api/otel/prometheus/<rest>`, `/api/otel/tempo/<rest>` and
`/api/otel/grafana/<rest>` reach the upstream named by the first segment, with
everything after it as the upstream's own path and query. The addresses are
`PROMETHEUS_BASE`, `TEMPO_BASE` and `GRAFANA_BASE` in `harness/config.py`
(`--prometheus-url` / `--tempo-url` move the first two for one process).

Only `GET` is proxied (`HEAD` mirrors it); anything else is `405`. The error
contract never pretends the stack is empty:

| Situation | Status | `code` |
|---|---|---|
| upstream refuses the connection | `502` | `upstream_unreachable` |
| upstream accepts but does not answer in 10 s | `504` | `upstream_timeout` |
| first segment is not `prometheus` / `tempo` / `grafana` | `404` | `unknown_upstream` |
| a `..` segment, before any request is built | `400` | `bad_path` |
| method other than `GET`/`HEAD` | `405` | `method_not_allowed` |

Every error body is JSON with `error` (a message) and `kind: "upstream"`, so a
page can tell a dead stack from a switched-off panel. An upstream's own `4xx` /
`5xx` is forwarded as that upstream's answer, body and status unchanged.

## Read-only by construction

The server opens every source with `open(..., "r")`. There is no write path, no POST handler, no
form, no "apply" button: `do_GET` is the only request handler and the only mutating thing in the
process is an in-memory parse cache. The rule registry view shows the revoke command as copyable
text instead of running it. Deleting or editing data stays a human action in the owning tooling
(`harness-ledger.ps1`, `harness-review.ps1`).

## Views

The client is a single Vue application: one page slice per route, and the tab strip is collected
from `web/src/pages/*/index.ts` at build time, so the list below is the router's own list.

| Page | Route | What it is |
|---|---|---|
| Overview | `#/overview` | the money block, five KPI cards, the efficiency trend and the weekly/daily bars |
| Tasks | `#/tasks/<key>` | the ledger table, filters and the task panel |
| Money | `#/money` | the bill by day or week, the three role cards, cost per spec |
| Projects | `#/projects/<repo>` | the project index, a page per project, specs on disk |
| Agents | `#/agents` | who works now, role productivity, declared vs last-run models, the agent × project map |
| Rules | `#/rules` | the rule registry and the newest review's decisions |
| Evals | `#/evals` | the eval matrix, the regression check panel, Orca fixture spaces |
| Review | `#/review` | the newest review report |
| Session | `#/session/<id>` | the two links for one session: Grafana `otel-tokens` and Tempo Explore |
| Observability | `#/observability` | the six OTel metric views, one shared period, the Grafana cards |

Old hashes written without the leading slash (`#tasks/<key>`, `#projects/<repo>`,
`#projects/<repo>/spec/<name>`) are normalised to the current form before the router is installed,
so existing links keep working.

**Overview** - the money block first: one hero card **Total spent (measured)** that spans the row (see
*The money block*), then five KPI cards (merged tasks, work p90 against 30 min, fix-round share against
10%, violations against a target of 0, rubles spent per merged task), all with a red/yellow/green border
and a chip that only appears when something needs attention, a verdict line with the colour
legend, an **efficiency trend** (harness efficiency in percent per day, its median as a dashed
reference, teal above the median and amber below; hovering a day opens a tip with its facts and a
copyable brief), the median / last-day / rework / cost-per-merge / priced-coverage stats under it, a
weekly bar chart of tasks merged vs tasks with a fix round (toggle to daily), and a violation bar
list by rule. Under the KPI cards one caption line names the specs that exist only as files -
«спеки на диске: N, из них без задач M, из них устарели K» / "specs on disk: … undispatched … stale …"
- with a link to Projects; the stale clause and its amber tone appear only when something is stale, and
the line is hidden when there are no spec directories at all.

**Tasks** - every ledger row in a sortable table (click a header). The default *Compact* view answers one
question - what a task cost - and shows five columns: task, repo, outcome, price with the Kiro estimate,
and the creation date. **All fields** adds the time and detail columns (longest worker attempt, time to
first review, task lifetime, reworks, verdict), plus mode, runtime, attempts, continuations, gate rounds,
work/gate rubles, Kiro
credits, input/output/cached tokens and total minutes. Filters cover repo, spec, outcome, mode,
runtime, work-minutes range and free text; a filter with no values in the ledger is not rendered. Clicking a
row opens a side panel with every field, labelled in plain language with the raw key as a tooltip:
money split into worker time, routine gates and deep gates with a dispatch-coverage row, exact tokens,
and Kiro credits in their own group. Nulls are marked "missing", an unpriced row says "not priced",
and red marks stay on `workMinutesMax > 30`, `continuations > 0`, `minutesToFirstGate > 90`.
Deep link: `#/tasks/<key>`.

**Money** - the bill on its own screen, bucketed by day (toggle to weekly): the money block first (one
hero card, see below), the task bill split into three role cards - worker time / routine gates / deep
gates - under a caption that names the same `cost.totalRub` and its row coverage, so none of the three
is a total of its own, the spend-per-bucket chart with the rubles-per-merge line when two buckets carry
a price, rubles per merged task in the panel head, the ten most expensive tasks (click a row to open it
in Tasks), and **cost per spec** - tasks, merges, priced tasks, rubles spent, rubles per merge and
tokens for every spec in the ledger, with the average per priced spec in the header. A spec is
identified by its directory name, so the three ways the ledger spells the same path collapse into one
row; a spec without a priced task shows a dash. With no priced row the whole view is one empty state
that says so. Kiro credits and the count of tasks whose role split is approximate appear on the caption
line under the KPI grid, never added to rubles.

### The money block

One hero card, the same component on Money and Overview: «Всего потрачено (измерено)» / *Total spent
(measured)*. Its value is

```
summary.cost.totalRub + summary.overhead.totalRub
```

the task bill plus the spend that no task record owns. Only measured parts are added: a part that is
`null` does not become a `0`, it is named in a «Нет данных: …» / "No data: …" line under the value, and
with both parts unknown the card prints a dash.

Under the value the two parts are separate lines, each with its coverage:

* the task bill - «задачи {cost.totalRub} · цена у {overhead.taskPricedRows} из {overhead.taskRows}
  строк» / "tasks … · priced … of … rows";
* the spend no task record owns - «не привязано к задачам {overhead.totalRub} · {share} общего счёта ·
  сессии {overhead.pricedSessions}/{overhead.sessions − overhead.coveredSessions}» / "not linked to
  tasks … · … of the whole bill · sessions …". The share is computed in the UI from the two numbers
  printed beside it and is a dash when the hero value is not positive, so the line can never contradict
  the number above it. The server's `summary.cost.shareOfBillPct` stays in the API for callers but is
  not used here: it is measured over the dispatch window, while the hero is summed over the ledger.

The **Kiro estimate** is a third line, apart and labelled, and it is drawn whenever the price file is
`ok` with credits to value or when it is `missing`/`invalid`: «Kiro ≈ {estimatedRub} · оценка ·
{estimatedCredits}/{credits} кредитов · {estimatedRows}/{rows} строк» / "Kiro ≈ … · estimate · …
credits · … rows", followed by a short scope note ("dispatches + Kiro outside tasks; hand-opened
sessions in a worktree are not counted", see *Known gap*). Hovering the line shows the USD per credit
with its tier date and the RUB per USD with its FX date, taken from `valuation.rateRefs[]` and never
recomputed in the client. When no rate covers the dates the line reads «Kiro: оценки нет · кредиты есть
({credits}), но ни один тариф не покрывает их даты» / "no estimate …". This line is **never** part of
`summary.cost`: the measured money and the estimate are disjoint figures. With an estimate present the headline becomes `hero.value = measured + estimatedRub` and carries the `≈` sign; without one it stays the measured number. `costRub`, `totalRub`, `billTotalRub`, `shareOfBillPct` and `perMergedRub` never include the estimate.

A `<details>` block under the card carries the rest: what the bucket without a task record is, the full
estimate scope, one line per rate group with the rate, both dates and the rubles that group produced,
and the credits left unpriced with their reasons ("no rate for the date", "no date"). Its open/closed
state survives a re-render.

When the price file is absent the third line names the path from `sources.pricing` («Файл тарифов не
найден: {path}» / "Pricing file not found: …"); when it is invalid the line names the path and the field
out of `credits-pricing-invalid:<field>`. Neither case prints `0 ₽`, and no default rate is ever
substituted.

The overhead panels below the card are unchanged - the two tables keep their own rows:

* **Топ сессий overhead** / *Top overhead sessions* - the ten most expensive sessions: date, agent,
  model, repo, title, ₽, tokens in / out / cache and the row's share of the bucket. A session at
  `costRub >= 10` carries the chip «дорого» / *hot*; a `covered-by-residual` row reads «в остатке» /
  *in residual*, any other unpriced row «не измерено» / *not measured* - never `0 ₽`, and its share
  is a dash.
* **Разрывы: провайдер vs задачи** / *Gaps: provider vs tasks* - every day whose provider total was
  measured: date, provider, task bill, residual. A negative residual is printed as it is and marked
  red.

The balance line moved into the caption under the KPI grid: «Баланс {balance} на {date} · провайдер за
окно {total}» / *Balance … on … · provider total … for the window*, plus «остаток измерен за {n} сут.»
/ *Residual measured for n day(s)* for the number of priced days.

The spend chart stacks the overhead series on the task bars, adds an `overhead` legend swatch and a
separate tooltip row, and leaves `rubles per merge` untouched. With no overhead file both panels stay
hidden while the hero still renders - it is then exactly the task bill, and the missing part is named in
the "No data" line instead of being drawn as `0 ₽`. A panel with nothing to show prints «Продюсер
overhead не собирал» / *The producer did not collect overhead* and the producer command under it.

**Projects** - an index of repositories (one card each: spent, rubles per merged task, priced count,
spec count, tokens) and a **separate page per project** at `#/projects/<repo>`: four KPIs for that
project, its specs as a table, a **specs on disk** table, and a daily chart of merged tasks where the
tooltip carries that day's spend. The disk table lists one row per spec directory of that repository:
spec, `done/total` (a spec with `inProgress > 0` is bold), mode, modification date and the markers
«не диспатчена» / *not dispatched*, «устарела» / *stale* and «в работе» / *in progress*. The deep link
`#/projects/<repo>/spec/<name>` opens that page, highlights the row, scrolls to it and says so when the
name is not in this project. Unknown repository falls back to the index with a line saying so. The split
exists so a project can grow its own charts later without touching the index.

**Agents** - the page at `#/agents`: three tabs over two blocks. «Сейчас работают» / *Now working* is
the presence journal row by row - state word, agent, role, runtime, models, repository and the
spec/task pair, the row's own `liveness`, active against the block's `thresholdMinutes`.
«Продуктивность» / *Productivity* is the role table over the block's `windowDays` (dispatches,
failures, p50/p90 latency, tasks and merges, rubles and credits, gate approval, tool errors per
session, last used), and under it «Профили и модели» / *Profiles and models* sets each role's declared
model beside the one it last ran on, marks a difference and lists every profile path with its own model
and skills. «Проекты» / *Projects* is the agent × repository matrix of sessions and live rows. Each
section waits, fails or empties on its own block, so one silent block never blanks the page, and the
active tab lives in the address (`#/agents?tab=projects`).

**Session** - the route `#/session/<id>` gives the two places a session lives outside this page: the
`otel-tokens` dashboard in Grafana (`?var-session_id=<id>`) and Tempo Explore with
`{ span.session_id = "<id>" }`. When `grafanaBase` is unavailable both links are hidden and the block
says so.

**Rules** - the registry with status, metric, before -> after from the newest review's `decide`
block, a verdict badge (keep / revert / gathering / unmeasured / awaiting-probe) with the reviewer's
reason, cost per task in rubles and thresholds. A row whose verdict is `revert` is red and carries
`harness-review.ps1 -Revoke <id> -Apply` as selectable text with a copy button. The UI never writes.

**Evals** - a matrix of tasks (rows) against runs (columns, chronological), each cell pass/fail plus
minutes; a pass followed by a fail on the same task is highlighted as a regression and listed below.
Above it sits the **regression check** panel with one row per mode and a **Run** button on each:

| Mode | What it does | Cost |
|---|---|---|
| `-Control` | proves the checks still separate a reference solution from the untouched fixture | free |
| `-Live` | dispatches one worker to the fixture for the chosen task and records the run | paid |
| `-CheckResult` | judges the worker's worktree for the chosen task; the *write result* tick appends the row | free |
| `-Compare` | reads the history and flags a pass-to-fail change | free |

Every row also shows the exact command with a copy button, so the same run can be repeated in a
terminal. Live asks for a second click in the button itself before it spends anything. Runs are
executed by the server through a whitelist — a mode, a task id validated against `tasks.json`, one
boolean — so a request can never become arbitrary command text. They are allowed only while the server
is bound to loopback, and `--no-run` turns them off entirely.

A run is a **background job**: `POST /api/eval-run` answers 202 with a job id in milliseconds, the page
polls `GET /api/eval-job/<id>`, and a ten minute `-Live` therefore survives a reload or a dropped
connection — the run continues and the result stays readable. A client that walks away mid-response is
a normal disconnect: the server logs the request and closes, it does not print a traceback.

**Nothing is left running.** A job owns its whole process tree: the child is started in its own process
group, and a timeout, a `Stop` click (`POST /api/eval-job/<id>/cancel`) or a dashboard shutdown all run
`taskkill /F /T` on that pid. Killing the dashboard therefore kills the eval it started, and a hung
`run_eval.ps1` cannot keep a worktree or a paid session alive behind the page.

**Orca workspaces are shown, not leaked.** `-Live` creates a workspace for `harness-lab-fixture/<task>`
and never removes it, so the panel lists every fixture workspace from `orca-orch.json` — task, status,
path, and whether the directory still exists — with a **Close space** button that runs
`orca-orch.ps1 close -Repo harness-lab-fixture -Task <id>`. Closed spaces stay visible as history. A
worker that is still alive can re-create its workspace under a `-2` suffix; the path column makes that
obvious, and the close should be pressed after the run is judged.

**Orca spaces are visible and closable.** A `-Live` run creates `harness-lab-fixture/<task>` in Orca
through `orca-orch new-task` and the runner never removes it, so the Evals view lists every fixture
space from `orca-orch.json` — task, status, workspace path, whether the directory still exists — and a
**Close space** button on each, which runs the same `orca-orch.ps1 close -Repo harness-lab-fixture
-Task <id>` the script only prints as advice. The list refreshes after every run and after every close.

**Review** - the newest `harness-review-*.json` rendered: history stats, propose / decide / revert
buckets, regressions, and next actions. Next actions come from the companion `.md` when present,
otherwise they are derived from the registry and the ledger (marked as derived). With no review file
the view shows the command that generates one.

**Observability** - the six OTel views over one shared period (`1h | 6h | 24h | 7d`, default `6h`)
and one step: **Cost** (`sum by (currency) (increase(...))`, never summing currencies),
**Tool latency** (p50/p95/p99 by `histogram_quantile`, plus p95 per tool), **Retries** («no data»
until the counter fires), **TTFT** («the producer does not emit TTFT» and no query at all),
**Sessions** (by `agent`, `model` or `runtime`) and **Coverage** (the catalogue answer, the one
runtime cut and the collapsed runtime × field matrix with the four cell states). Each view polls
every 30 s, pauses on a hidden tab and reacts to the shared
period. Above them sit the Grafana cards: the `otel-tokens` dashboard and Explore over Prometheus and
Tempo; there is deliberately no free-form PromQL box, because that would be a second, worse Explore.
Series names come only from `ops/otel/series-map.json`, checked by `scripts/otel-series-probe.py`.
The full rules (informer, «no data ≠ 0», the proxy and the catalog) are in
[`docs/frontend.md`](docs/frontend.md).

## Data contract

Everything the server needs, field by field. **Any numeric field may be `null`; null means "unknown"
and is never coerced to 0.** The server keeps the raw value and adds derived fields.

### `harness-ledger.jsonl` - one JSON object per task

Required: `key`, `repo`, `task`, `outcome`, `createdAt`.
`outcome` is one of `merged | closed | active | open`.

Numeric fields (null allowed): `attempts`, `continuations`, `workFailed`, `workWithExit`,
`gateRounds`, `fixRounds`, `deepGates`, `minutesToFirstGate`, `minutesTotal`, `workMinutesSum`,
`workMinutesMax`, `credits`, `creditsWork`, `creditsGate`, `creditCap`, `tokensIn`, `tokensOut`,
`cacheRead`, `costRub`, `costReported`, `costWorkRub`, `costGateRoutineRub`, `costGateDeepRub`,
`costPriced`, `costUnpriced`, `costForeign`. Older rows may carry none of the money or token fields;
that is a missing value, not a failure.
Booleans: `tzUnknown`, `overCap`. Text: `taskNum`, `spec`, `base`, `baseCommit`, `mergeHead`,
`runId`, `mode`, `parent`, `finalVerdict`, `runtime`, `model`, `agent`, `effort`.

Added by the server per row: `createdAtParsed` (UTC ISO or null) and `violationKinds` (array of the
rule kinds this row breaks). Added by the client per row: `isPriced` (`costReported > 0`) and
`costGateRub` (`costGateRoutineRub + costGateDeepRub`, null when unpriced).

### `harness-rules.jsonl` - one JSON object per rule

Required: `id`, `status`, `metric`, `text`. `status` is `legacy | proposed | active | reverted`.
`metric` is `violations:<kind>` or `manual`. Optional: `where`, `adopted`, `thresholds`
(`min_tasks`, `min_drop`, `max_fix_rise`), `cost_per_task_min`, `watch_from`, `evidence`,
`revertedAt`. The server adds `kind` (the part after `violations:`) and `costPerTaskMin`.

### `harness-reviews/harness-review-*.json`

`{date, history{merged,workP90,fixShare,violations}, propose[], decide[], revert[], regressions[],
evals{runs,rows}}`. `decide[]` entries carry `{id,status,metric,verdict,before,after,tasks_after,
reason,where,cost}`; `verdict` is `keep | revert | gathering | unmeasured | awaiting-probe`.
A same-named `.md` is optional and, when present, its `## Next actions` list is shown verbatim.

### `evals.jsonl`

Required: `run`, `task`, `result`, `at`. `result` is `pass | fail`. Optional numeric: `minutes`,
`credits`, `gateRounds`; text: `runtime`, `agent`, `model`. Missing file = empty matrix.

### `harness-overhead.jsonl` - one JSON object per row

Sessions that no task record owns: sessions that ran somewhere other than a task worktree, plus the
PlusVibe residual the provider billed beyond what the dispatches already carry. Measured on 2026-11-18,
1582 of 1604 session rows (3 633 of 3 637 RUB) predate 2026-11-17, the day per-task money and tokens
started being recorded, so the bucket is mostly ordinary worker and gate work from before that - the
same work, without attribution, not a separate cost centre. The producer writes the file next to the
ledger in the same run, so it is **required if present** - a missing file is an empty state, not an
error.

Required: `key`, `kind`, `at` (`YYYY-MM-DD`, UTC). `kind` is one of
`session | residual | kiro | account`. Common optional: `repo`, `priced`, `costRub`,
`unpricedReason`. A duplicate `key` keeps the last row and raises a warning; the producer rewrites
the `account` row in place instead of appending a second one.

| `kind` | One row per | Own fields |
|---|---|---|
| `session` | session whose `dir` is not a task worktree | `dir`, `agent`, `model`, `provider`, `startedAt`, `title`, `tokensIn`, `tokensOut`, `cacheRead` |
| `residual` | UTC day of the provider window | `providerTotalRub`, `dispatchesRub`, `requests` |
| `kiro` | Kiro session outside a task | `dir`, `credits`, `turns`, `automation` |
| `account` | producer run, fixed key `account` | `balanceRub`, `providerTotalRub`, `windowFrom`, `ranAt` |

Null rules:

* `priced: false` always means `costRub: null`. A price is never coerced to `0`: a row that claims
  `priced: true` without a cost, or a cost without a price, is a malformed line and `--selftest`
  exits 1.
* A provider `count = 0` is a **measured zero** - the window really billed nothing, so the residual
  is computed from it and can go negative. A session `cost = 0` is **not measured** - the session
  endpoint on a direct provider reports no price, so the producer writes
  `unpricedReason: "session-cost-missing"` and the row stays unpriced. Same digit, opposite
  meaning: the provider counted its own requests, the session only failed to price them.
* `PROVIDER_HISTORY_START = 2026-11-17`: every earlier day gets `priced: false`,
  `unpricedReason: "before-provider-history"`, because those requests went through RouterAI and
  PlusVibe does not know them. The day is written rather than skipped, so a gap never reads as a
  day without spend.
* `unpricedReason: "covered-by-residual"`: a session on a PlusVibe model. Its money is already
  inside the residual row, so it counts as covered, not as unpriced.
* `residual.costRub` may be negative when a dispatch started late on one day and the provider
  booked its requests on the next. A negative residual is shown as it is.
* `residual.costRub: null` - `paged-out`, `provider-unavailable` or `before-provider-history`: the
  day is present, its money is unknown.

### The money numbers in the payload

**This section summarises; it does not define.** The normative rules (M1–M17) live in
[`docs/money-rules.md`](docs/money-rules.md), and every sentence here is a pointer to them rather
than a second wording of them - a rule restated in two places drifts in one of the two.

`summary.money` is what the account was billed, one row per provider. `confirmedRub` sums the rows
whose `kind` is `measured`, `estimatedRub` sums the rows whose `kind` is `estimate`, and
`upperBoundRub` is the exact sum of `rows[].amountRub`. `summary.spendByProject` is a different
question: it says how much of that money the OpenCode store saw through a project's sessions.
`rows[]` splits it per project with its ruble figure, and `residual` names the part the store cannot
see at all (`confirmedRub` minus `storeRub` in `unexplainedRub`, with the reason in `note`).

#### The four sorts of a number

* **`measured`** - the provider named the figure itself: a bill, a counter it published, or its own
  per-request price. Only `measured` enters `confirmedRub` (M1, M11).
* **`estimate`** - tokens or credits times a rate: a catalogue price, or the Kiro credit valuation.
  It sits beside the measured money, labelled with its coverage, and **never enters a sum that is
  `measured`** (M7, M9): `estimatedRub`, `summary.cost.totalRub` and `billTotalRub` are disjoint.
* **`weight`** - a dimensionless quantity used to spread a bill over sessions (`ccusage.totalCost`).
  It has no currency, never enters a sum, and lives only in the denominator of the allocation
  formula (M8).
* **`unknown`** - there is no data. The field is `null` plus the word «неизвестно» / *unknown*,
  **never `0 ₽`** (M4): "not measured" and "measured as zero" are different statements.

#### Providers

Read from `summary.money.rows` of the dump taken **2026-11-21 22:03 UTC** (`serve.py --dump-state`,
`generatedAt` `2026-11-21T22:03:27Z`):

| Provider | Currency | How its number is obtained | Counter |
|---|---|---|---|
| `deepseek` | USD | the producer's own price of every request, converted at the rate of its day | none - `no-counter:deepseek` |
| `lmstudio` | RUB | local model: a genuine `0` | none - `no-counter:lmstudio` |
| `plusvibe` | RUB | the month's bill spread over its sessions by weight, `source: "bill"` | yes — `spendMonthRub` |
| `routerai` | RUB | its own per-request prices, `source: "bill"`, compared month against month | yes — `/api/v1/key` `usage` |
| `opencode` | - | old rows with no provider: no currency, no rate, no rubles | none - `kind: "unknown"` |

**The owner's ruling (2026-11-21) is what the sort follows:** a number the provider itself named is
`measured` and stays inside `confirmedRub`, and a missing counter (`no-counter`) is a warning and a
gap to close - never a reason to move that money out of the confirmed total. `estimatedRub` therefore
holds only what nothing measured, which today is nothing, so it is `null`.

#### `upperBoundRub`

`upperBoundRub` is the exact sum of `rows[].amountRub` - no row counted twice, no row dropped
(`upperBoundRub == sum(rows[].amountRub)` is an invariant the tests pin). It exceeds `confirmedRub`
only when an `estimate` row contributes rubles; with a `null` `estimatedRub` the two figures are
equal.

#### Live figures

Taken from the dump of **2026-11-21 22:03 UTC** - a snapshot, not a contract, because the numbers
move with every dispatch:

| Field | Value |
|---|---|
| `summary.money.confirmedRub` | **31 555,518 ₽** |
| `summary.money.estimatedRub` | `null` |
| `summary.money.upperBoundRub` | **31 555,518 ₽** |
| `summary.money.rows[]` | 5 rows: deepseek 24 563,2685 / lmstudio 0,2771 / plusvibe 2 991,9658 / routerai 4 000,0066 / opencode `null` |
| `summary.spendByProject.residual.unexplainedRub` | **14 920,48 ₽** of a `storeRub` of 16 635,04 ₽ |

The reasons for the `null` on `opencode` and for the residual are in the payload itself - the row's
`kind`, the residual's `note` - not in this line, which is only a reading of it.

### `harness-credits-pricing.json` - the Kiro price file

Owner-authored, **read-only**, optional: the server opens it with `open(..., "r")` like every other
source and never writes it. It lives next to the ledger in the state directory (or wherever
`--credits-pricing` points), and it holds the two things a Kiro credit cannot know about itself: what a
credit costs in USD and what a USD costs in rubles.

```json
{
  "currency": "USD",
  "tiers": [
    { "id": "sub-1000", "credits": 1000, "usd": 20,  "validFrom": "2026-10-01" },
    { "id": "sub-2000", "credits": 2000, "usd": 40,  "validFrom": "2026-10-01" },
    { "id": "sub-5000", "credits": 5000, "usd": 100, "validFrom": "2026-10-01" }
  ],
  "overage": null,
  "fx": [ { "rubPerUsd": 92.5, "validFrom": "2026-10-01" } ]
}
```

`harness-credits-pricing.example.json` in this repository is a copyable template; the live file is the
owner's, with the owner's numbers.

Shape:

* `tiers[]` - `id`, `credits`, `usd`, `validFrom`. The rate is `usdPerCredit = usd / credits`.
* `fx[]` - `rubPerUsd`, `validFrom`.
* `subscriptions[]` - optional, `{id, name, usd, period: "month", validFrom, activeUntil?}`: a monthly
  bill no LLM endpoint reports (today Codex, $20/month). Each day of the window pays its share as
  `usd x fx / days in the month`; `activeUntil` stops the charge, and a file without the key is valid
  and simply warns `subscriptions-not-declared`.
* `overage` - reserved. It is accepted by validation and carried through, but nothing reads it: the
  owner has no overage package today.
* `currency` - informational, kept as written.
* `validFrom` is a `YYYY-MM-DD` **date**, never an instant.

Validation rules. The whole file is refused (`valuationStatus = "invalid"`) if **any** rule breaks:
a wrong rate would silently turn an estimate into a number that reads as measured, so there is no
partial read and no "good enough" fallback. The error names the field:
`credits-pricing-invalid:<field>`.

| Rule | Refusal |
|---|---|
| `tiers` and `fx` are required and must be lists | `credits-pricing-invalid:tiers` / `:fx` |
| a tier carries `id`, a positive `credits`, a positive `usd` | `tiers.id`, `tiers.credits`, `tiers.usd` |
| a missing or malformed `validFrom` is an **error** - there is no "no date means always" | `tiers.validFrom` / `fx.validFrom` |
| `usdPerCredit` inside a tier is an **error**: two sources of truth for one rate would disagree | `tiers.usdPerCredit` |
| several tiers may share one `validFrom`, but only with an equal `usd / credits` | `tiers.validFrom` |
| a duplicate `validFrom` in `fx` is always an **error** | `fx.validFrom` |
| `rubPerUsd` must be positive | `fx.rubPerUsd` |
| `subscriptions`, when present, is a list of `{id, usd > 0, period: "month", validFrom}` | `subscriptions`, `subscriptions.id`, `subscriptions.usd`, `subscriptions.period`, `subscriptions.validFrom`, `subscriptions.activeUntil` |
| the file is not valid JSON | `credits-pricing-invalid:json` |

Two rules are easy to get wrong:

* **Equal rates may share a date.** The owner's three packages (1000/$20, 2000/$40, 5000/$100) are all
  $0.02 per credit, so they sit on one date and are legal. Two *different* rates on one date are a
  refusal, because then `rateRef` - and the estimate - would be a lie. `rateRef` names the
  lexicographically first `id` among the tiers of that date, so the label never depends on the order of
  the file.
* **`validFrom` must not be later than the earliest credit row.** The estimate picks the last entry
  whose `validFrom` is not after the row's day; a file that starts after the history prices nothing and
  the coverage reads 0%, with the warning `credits-pricing-zero-coverage`. The template says so in its
  `_readme` block, and `--selftest` prints the live file's tier and FX counts so a zero-coverage file is
  visible before the UI is opened.

A missing file is not a refusal: `valuationStatus = "missing"`, `valuation = null`, the warning
and the card shows the path to create: a missing file is a state, not a warning, so nothing lands in the
top-level `warnings` for it. Both states are covered by
`--selftest`, which stays green for a missing live file and exits 1 for an invalid one.

### Spec directories on disk

The third source is not a file but a set of directories. For every repository named in `orca-orch.json`
(`tasks[].path` → its root, deduplicated by repo name), the server looks at
`<repo>\.kiro\specs\<name>\tasks.md` and `<repo>\.opencode\specs\<name>\tasks.md`. A spec is a directory
that holds `tasks.md`; a directory without the file is not on the board yet. The source is **read-only
and derived**: the file is opened with `open(..., "r")`, parsed as text and never executed, and nothing
is written back, so a plan that appears between two requests is on the page after the next one. The read
is cached by `(mtime_ns, size)` like every other source file.

`summary.specsOnDisk` is `{items[], count, undispatched, stale, warnings[]}`: `count` is the number of
entries, `undispatched` the number with `dispatched: false`, `stale` the number with `stale: true`, and
`warnings` carries the scan's codes. Measured on 2026-11-18 the live state was `count` 92,
`undispatched` 87, `stale` 67, with `repo-missing:harness-lab-fixture` in `warnings`; those numbers are a
snapshot that moves with every spec directory created or deleted, not a contract.

`items[]`, one entry per spec directory:

| Field | Meaning |
|---|---|
| `repo` | repository name from `orca-orch.json` |
| `spec` | the spec directory name |
| `path` | absolute path of its `tasks.md` |
| `mtime` | ISO modification time of `tasks.md`, `null` when it cannot be stat-ed |
| `mode` | the `Mode:` value, `null` when the file has none |
| `total` | task lines in the file |
| `open` / `inProgress` / `done` | task lines by state |
| `optional` | tasks also counted in one of the three states |
| `ledgerRows` | ledger rows whose `spec` path ends with this directory name |
| `dispatched` | `ledgerRows > 0` |
| `stale` | `mtime` older than 30 days **and** `dispatched: false` |

Counting rules:

* Only lines that start with a checkbox count: `- [x]` is `done`, `- [~]` is `inProgress`, `- [ ]` is
  `open`. A plain bullet, an indented bullet or an upper-case `- [X]` is not a task line and is ignored.
* An optional task (an asterisk after the box, or `(optional)` in its text) counts in `optional` **and**
  in its state, so `open + inProgress + done == total` and `optional <= total` hold for every entry. A
  `tasks.md` with no task lines still gets an entry, with every counter at `0`.
* `Mode:` is the first line among the first 40 that starts with `Mode:`; the value is the rest of the
  line, trimmed. A `Mode:` below line 40 is not read, and a file without one is `null`, not an error.
* The ledger join is by the **last path segment** of the recorded `spec` (the rule `spec_name` already
  applies to the spec table), because the ledger stores a path and a disk entry is a directory name.

Failure and edge rules:

* A repository in `orca-orch.json` whose directory is gone is skipped with `repo-missing:<repo>`; a
  repository that simply has neither spec directory is absent without a warning.
* A `tasks.md` that cannot be decoded or read gives an entry with zeros plus `spec-unreadable:<path>`,
  never an exception, so one broken plan cannot hide the rest of the board.
* Two repositories holding a spec of the same name both stay on the board and raise
  `spec-name-collision:<name>`; `ledgerRows` and `dispatched` then cannot say which repository the row
  belongs to.
* A spec the ledger knows but the disk does not is not in `specsOnDisk`: it keeps appearing from the
  ledger as before.

**Why it exists.** A spec being authored has no ledger row yet - the directory is written before the
first dispatch - so before this source the board showed nothing for it. Measured on 2026-11-18, the
`cinderhold` spec `v3-room-assault` was on disk with `done/total` 2/9, `mode` `experiment` and
`dispatched: false`, and the board had no row for it at all; the same request counted 92 specs on disk,
87 undispatched and 67 stale.

**Known limit.** This source shows what is on disk, not what the orchestrator is doing right now: it is
a static file with a date and counters, nothing polls OpenCode, and the active session, the agent
writing the plan and the step in progress are invisible here. A live session view is a separate unit,
not a later field on this one.

### `harness-spec-runs.jsonl` - the spec lifecycle marker

A spec is worked on by a conductor that is not dispatched as a task, so its sessions belong to no
ledger row. The marker file records when a spec's conductor work began and ended, and prices the
sessions inside that window. It lives in the state directory beside the ledger
(`~/.config/opencode/state/harness-spec-runs.jsonl`, override `ORCA_ORCH_SPEC_RUNS`).

The producer is `orca-orch.ps1 spec-run -Spec <tasks.md> -Start|-Done [-Session <id>]`: `-Start`
opens a record, `-Done` closes the open one, prices the conductor's window and rewrites the record in
place (temp file + rename, so a reader never sees half a marker file). One JSON object per line, and
the record carries exactly these keys:

`key`, `repo`, `spec`, `specPath`, `startedAt`, `finishedAt`, `status`, `sessionId`, `sessionIds`,
`conductorRub`, `conductorCredits`, `credits`, `tokensIn`, `tokensOut`, `cacheRead`, `metricsSource`,
`runtime`, `conductorStatus`, `gates`, `sharedSessions`.

Lifecycle rules:

* `status` is `running` from `-Start` until `-Done` sets it to `done`; `finishedAt` is `null` while it
  runs.
* A second `-Start` for the same `specPath` answers `already-running`, returns the open record and
  **writes nothing** - one open marker per spec, so a window can never be doubled.
* `-Done` without an open record for that spec fails with `not-running` and writes nothing: a `-Done`
  without `-Start` is a mistake, not a zero-cost run.
* `conductorStatus` is `ok` when the window measured money, `unknown` when it found sessions but no
  cost - never `0` for "found nothing".

The window and the disjointness rule:

* The conductor's window is `[startedAt - 120s, finishedAt]`. It opens 120 s before the marker because
  the conductor session is created before `-Start` runs, and an exact start would always miss it.
* The window is searched over sessions whose `location.directory` is the repository root. Sessions
  whose directory is a task worktree path from `orca-orch.json` are excluded, which is why the
  conductor's sessions and the tasks' sessions are disjoint and a session is billed to exactly one of
  the three parts of `summary.specBudget`.
* When the record carries a `sessionId` (from `OPENCODE_SESSION_ID` at `-Start`, plus `-Session`), that
  session is read directly and no window search runs. A session that an earlier closed run of the same
  repo already billed is not counted twice: it goes into `sharedSessions` and raises
  `shared-sessions`.
* `metricsSource` names how the figures were obtained (`session-api`, `window`, `kiro-session`,
  `mixed`), and `runtime` is `opencode`, `kiro`, `mixed` or `null`.

Credits versus rubles:

* `conductorCredits` is Kiro consumption - the sum of prompt-turn usage of Kiro sessions inside the
  window. It is its own unit and is **never added to `conductorRub`**, which holds provider-billed
  rubles only (`null` when the window measured none).
* `sessionIds`, `tokensIn`, `tokensOut`, `cacheRead` and `gates` describe the same window; `gates` is
  the number of gate rows of that spec inside it, counted once at `-Done` so a later gate cannot change
  a closed record.

### `summary.specBudget` - the full price of one spec in three parts

Published by the block `budget.summary` (module
`harness/app/blocks/collectors/spec_budget.py`, view `harness/views/spec_budget.py`) under the document
path `summary.specBudget`. The section answers one question - what a spec cost in total - and splits
the answer into three parts that do not overlap:

| Part | What it is | Source |
|---|---|---|
| `tasksRub` | provider billing of the spec's tasks | the ledger's `costRub`, summed over the spec's rows |
| `tasksCreditsRub` | Kiro consumption of the spec's tasks | `creditsEstimate.rub`, summed only over rows with no measured `costRub` |
| `conductorRub` | the conductor's own work | the `harness-spec-runs.jsonl` marker |

The three are disjoint session sets: a ledger row is either provider-billed or Kiro-credited - Kiro
never passes through the provider - and the conductor half comes from the marker's window, which
excludes the task worktrees. A row carrying **both** a measured `costRub` and a `creditsEstimate.rub`
is a producer defect: it adds no credits (the estimate is a comparison figure) and is counted in
`creditsAlsoMeasured` with the warning `credits-also-measured`.

Null and completeness rules:

* `null` means unknown and is never printed as `0`. No Kiro work in the spec's rows leaves
  `tasksCreditsRub` `null`; an unmarked spec leaves `conductorRub` `null` with
  `conductorStatus: "unmarked"`.
* `conductorStatus` is one of `ok`, `unmarked`, `unknown`, `partial` or `running`. `ok` means every
  closed run measured its money; `unknown` means a run measured nothing; `partial` is a spec whose
  closed runs mix measured and unmeasured money - the measured sum is printed, the total is not
  complete; `running` means a marker is still open and `runningSince` carries its start.
* A `running` or `partial` conductor makes `totalComplete` false and `perMergeRub` null.
* `totalRub` is still printed when a part is unknown, but the flag says the sum is missing a piece.
* `perMergeRub` is `totalRub / merged` and always carries `perMergeApprox: true` beside it; it is
  `null` rather than `0` or a partial quotient when nothing was merged or the total is incomplete.
  `merged` counts only rows with a merge stamp (`mergedAt` or `mergeHead`), and `mergedUnstamped`
  names the rest, with the warning `merge-stamp-missing`.

One `items[]` row per `(repo, spec name)` carries the three parts plus `repo`, `spec`, `totalRub`,
`totalComplete`, `merged`, `perMergeRub`, `perMergeApprox`, `conductorStatus`, `runningSince`, `gates`,
`creditsAlsoMeasured`, `mergedUnstamped`, `statusWithoutFinish` and `provenance`. `totals` sums the
three parts, a part left `null` everywhere stays `null`, and `warnings` lists which of the six codes
above fired.

### The live channel - `/api/live`

The dashboard has no snapshot route. Each page draws once from the boot block inlined into `/` and then
from one WebSocket, `GET /api/live`, that pushes the blocks the page subscribes to as their sources
change. The document below is the shape a block frame carries: `data` keeps the same dotted paths the
old document used (`{"summary": {"counts": …}}`), so a page reads `store.data.summary.*` unchanged.

A request to `/api/live` without a WebSocket upgrade (a plain `GET` or `HEAD`) gets **426**; a request
that asked to upgrade and cannot be honoured gets **400**. The client behaviour - one socket per tab,
`have` on re-subscribe, a reconnect backoff of 0.5 → 8 s, a dead connection at 45 s without frames, a
hidden tab closing the socket - is in [`docs/frontend.md`](docs/frontend.md).

Frame shapes (JSON, server → client):

```json
{"type": "hello", "v": 2, "boot": "<id процесса>", "blocks": ["meta.shell", "overview.kpi"], "limits": {"maxSubscriptions": 32, "pingSeconds": 20}}
{"type": "block", "block": "overview.kpi", "revision": 4503599627370495, "at": "2026-11-26T10:00:00Z", "data": {"summary": {"counts": {"rows": 40}}}, "warnings": []}
{"type": "error", "block": "money.by-project", "code": "collector_failed", "message": "OSError: …"}
{"type": "ping", "at": "…"}
{"type": "job", "…": "the eval-job envelope, unchanged"}
```

The client sends `{"op": "subscribe" | "unsubscribe", "blocks": [{"id": "overview.kpi", "have": 4503599627370495}]}`
(≤ 64 KiB). A subscription is idempotent; an unknown block answers `error/unknown_block` for that entry
only; a frame is sent only when the block's revision changes; `revision` is a 53-bit integer
(`0 ≤ r < 2^53`, safe for JS). Job frames (`type: job`) reach every open connection regardless of its
block subscriptions, which is how the Evals run panel still sees a `POST /api/eval-run` finish.

The boot block is a JSON object inlined into `index.html` (`<script id="harness-boot">`) and served
from memory on `GET /`: `{"v": 1, "builtAt", "stale", "blocks": {id: {revision, at, data, stale, warnings?}}}`.
A block older than 300 s carries `stale: true`; before the first build the boot is `{"blocks": {}}` with
`stale: true`. The client applies it before the first render and replaces each block with its first live
frame. The full transport contract is in [`docs/frontend.md`](docs/frontend.md).

`data` of `meta.shell` carries the `sources` object: every resolved path - including `pricing` - plus
`evalsPresent`, `overheadPresent` and `pricingPresent`. The price file path is read from
`sources.pricing`, never from a client-side constant, which is what lets `--credits-pricing` redirect the
whole valuation.

`summary` is computed server-side from the ledger, not copied from the review file:

* `counts` - rows and per-outcome counts;
* `workP90` - p90 of `workMinutesMax` over non-null values (linear interpolation), `n`, `missing`,
  `limit` 30, `status`;
* `fixShare` - merged tasks with `fixRounds > 0` divided by merged tasks, in percent, `limit` 10;
* `violations` - `total` (sum over computable kinds), `byKind` (count, computable, registered,
  owning rule ids) and `byRule`;
* `weeks` (12 ISO weeks) and `days` (14 days) - `merged`, `fix` and `total` per bucket;
* `credits` - work/gate/total sums over non-null values, how many tasks report them,
  `valuationStatus` and `valuation` (see *Kiro credit valuation* below);
* `evals` - runs, rows, tasks, last run and its pass rate;
* `specsOnDisk` - the spec directories found on disk, joined with the ledger (see
  *Spec directories on disk*);
* `limits`, `warnings`.

`summary.overhead` is the spend that no task record owns, computed from the overhead source and never
from the ledger. Twenty-three keys, in five groups:

* money and units - `totalRub` (`sessionRub` + `residualRub`), `sessionRub`, `residualRub`,
  `credits` (Kiro, never added to rubles);
* session coverage - `sessions`, `pricedSessions`, `unpricedSessions`, `coveredSessions`,
  `coveragePct`;
* days - `days` (days carrying a residual row), `pricedDays`;
* period bill - `taskBillRub`, `taskRub` (dispatches priced by the provider window only),
  `billTotalRub`, `shareOfBillPct`, `taskPricedRows`, `taskRows`;
* detail - `perRepo`, `perDay`, `topSessions`, `account`, `gaps`, `warnings`.

Counting rules:

* `sessions` and `pricedSessions` count `kind=session` only. `kiro` rows increase neither and live
  in `credits`.
* `coveredSessions` sits outside the coverage denominator:
  `coveragePct = 100 * pricedSessions / (sessions - coveredSessions)`, null when that denominator
  is 0, and `unpricedSessions + coveredSessions + pricedSessions == sessions`.
* The residual is a signed sum: negative days subtract.
* `shareOfBillPct = 100 * totalRub / billTotalRub` over the same period, null when `totalRub` is
  unknown or `billTotalRub <= 0`.
* The period is the span of dates in the file; a dispatch is counted only when its `startedAt` day
  falls inside it, so the share and the gaps compare like with like.
* `topSessions` is the ten most expensive sessions, `hot` set at `costRub >= 10`; `gaps` is every
  day whose provider total is measured.

## Kiro credit valuation

Credits are already in the data: `ledger[].credits` and the `kind = "kiro"` overhead rows. The price
file turns them into rubles as a **dated estimate computed at read time**. Nothing is written: the
ledger keeps credits, the response carries the estimate, and a new tariff re-values the rows on the
next request - the history is never rewritten.

Source rows are `ledger[].credits` - only that field, never `creditsWork + creditsGate` - and overhead
rows with `kind = "kiro"`. A row without credits never enters the estimate. The row's day is the UTC
day of `createdAt` / `at`.

### The dated rate rule

For a row dated D, take the **last tier with `validFrom <= D`** and, **independently**, the **last FX
entry with `validFrom <= D`**. The two are chosen separately on purpose: a row that falls between two
FX dates keeps the older tier and takes the newer rate, and `rateRef` spells out exactly which pair was
used.

```
rubPerCredit = usdPerCredit(tier) × rubPerUsd(fx)
rubEstimate  = credits × rubPerCredit
rateRef      = "tier:<id>@<tierValidFrom>/fx@<fxValidFrom>"
```

so `tier:sub-1000@2026-10-01/fx@2026-10-15` means the tier dated 2026-10-01 priced with the FX rate
dated 2026-10-15. Adding a tariff with `validFrom = D′` changes only rows dated D′ or later; every
earlier row keeps its old `rateRef` and its rubles **to the kopeck**, because the sums accumulate
unrounded and are rounded once on the way out.

`summary.credits.valuation`:

| Field | Meaning |
|---|---|
| `estimatedRub` | the estimate in rubles, `null` **iff** `estimatedCredits == 0` |
| `credits` | all credits the estimate looked at |
| `estimatedCredits` | credits that got a rate |
| `estimatedRows` / `rows` | how many of those rows were priced |
| `coveragePct` | `100 × estimatedCredits / credits`, `null` when `credits == 0` |
| `rateRefs[]` | one group per `rateRef`: `{rateRef, credits, rub, estimateConfidence, usdPerCredit, rubPerUsd, tierValidFrom, fxValidFrom}` - the numbers the rubles came from, not a reading of the label |
| `unpricedCredits` | credits left out of the sum |
| `unpriced[]` | `{date, source, credits, unpricedReason}` for every row that stayed out |
| `estimateConfidence` | always `"estimate"` |
| `periodStart` / `periodEnd` | bounds of **all** accounted rows, priced or not, so a late price file cannot shrink the period |
| `warnings` | `no-credit-rows` when nothing is worth valuing, `credits-pricing-zero-coverage` when rows exist but no period covers them |

`summary.credits.valuationStatus` is `ok`, `missing` or `invalid`. For `missing`/`invalid`,
`valuation = null`; an invalid file's reason travels in the top-level `warnings` as
`credits-pricing-invalid:<field>`, so the status and the code can never disagree.

Null rules:

* `estimatedRub` is `null` **exactly** when `estimatedCredits` is 0 - "nothing was priced" is not "₽0
  was priced", and the UI says that in words instead of printing a number.
* `unpricedReason: "no-pricing-period"` - no entry at or before the row's day, i.e. the price file
  starts too late. That is the failure the `validFrom` warning exists to prevent.
* `unpricedReason: "no-date"` - the row carries no parsable `createdAt` / `at`, so no day can be chosen.
* `coveragePct` is `null` when there are no credits at all; a row with `credits == 0` enters neither
  `credits` nor the coverage.
* `estimateConfidence` is `"estimate"` on the block and on every `rateRefs[]` entry. No estimate field
  is called `costRub` or `totalRub`, and `estimatedRub` never appears inside `summary.cost`.

### The estimate never enters the measured bill

The two numbers live side by side and never merge. `estimatedRub` does not touch `costRub`, `totalRub`,
`billTotalRub`, `shareOfBillPct`, `tasks[].costRub` or `rubles per merge`: the measured money is
computed from dispatches (and the provider residual), the estimate from credits. That is also why
adding, editing or deleting the price file leaves `summary.cost` and `summary.overhead.totalRub`
identical - the `--selftest` property check compares that snapshot with and without a price file.

The UI keeps the separation visible: the measured total is the hero value, and the estimate is its own
line, styled muted and labelled «оценка» / *estimate* with its credit and row coverage. There is no
"measured + estimate" number anywhere on the page.

### Order of magnitude

Credits are large and one credit is worth cents, so the estimate and the measured bill differ by an
order of magnitude. **Example measured on 2026-11-18**: 16 066 credits × $0.02 per credit = $321.32,
about **29 700 ₽** at 92.5 ₽/$, against **4 449 ₽** measured for the same ledger. That gap is the
reason for the two-number rule, not a defect in it: Kiro is a subscription plus credits, its sessions
never pass through OpenCode billing, and folding the two together would move the headline by an order
of magnitude in either direction. The figures are an example snapshot, not a contract - re-read the
live `summary.credits.valuation.estimatedRub` and `summary.cost.totalRub` for today's numbers.

### Known gap

A Kiro session opened **by hand inside a task worktree** is counted nowhere: the producer does not
write it as `kind = "kiro"` overhead (the worktree belongs to a task) and it is not a dispatch, so it
reaches neither `overhead.credits` nor `ledger[].credits`. The estimate therefore undercounts
hand-run work. The card says so on its scope line and in full in the details block, instead of
implying complete coverage.

## The metrics sections: what each block publishes

Four sections answer the questions the money summary cannot: who ran the sessions, which roles did
the work, where the time went, and what Kiro itself cost. Each one is a **block** in
`harness/app/blocks/registry.py`, published under its own `summary.*` path - no section writes into
another's keys, which is a registry rule (`registry.conflict`) and is pinned by
`tests/test_state_parity.py` (`--blocks <id>` returns that block's paths and the two stamps only).

| Section (payload path) | Block id (`--blocks`) | Built from (read labels) |
|---|---|---|
| `summary.sessions` | `sessions.summary` | `sessionFacts`, `journalSessions` |
| `summary.agents` | `agents.summary` | `profiles`, `journal`, `sessionFacts`, `journalSessions` |
| `summary.stall` | `stall.summary` | `journal` |
| `summary.kiro` | `kiro.summary` | `journalSessions`, `journal`, `ledger`, `overhead`, `pricing` |

A read label is the name a block declares in `needs` and reads through `Reads`; a label it did not
declare is refused (`UndeclaredRead`), so the table above is also the exact set of sources each
section may touch. All four carry `clock="minute"`: a session going stale or a gap opening moves them
with the clock and no write to any source, which is why a tab watching them gets a frame without a
file changing.

* **`summary.sessions`** - the store's session count, origins, the live/stale split, the capability
  mix and the per-repo catalog, plus the caller attribution (`byCaller`, `callerStats`). The journal's
  own `sessions` rows are what lets a runtime outside the store (Kiro) resolve as a parent; they never
  add a row to `count`, which is the store's total.
* **`summary.agents`** - one row per role: its profile (model, prompt size, description), its
  dispatches, fail share, p50/p90 work, rubles, merged tasks, gate approvals, tool errors per session
  and the flags (`F`, `S`, `T`, `G`, `H`, `D`, `M`, `U`) with the reason each one fired. `calls` comes
  from the role-call file and is an empty list when that file is absent.
* **`summary.stall`** - per repo: span, busy and idle hours and percent, the largest idle gaps with how
  many tasks were open when each began, and how many dispatches are still `running` past six hours.
  The window is seven days.
* **`summary.kiro`** - the last thirty days of Kiro sessions grouped by kind (`purpose`), model and
  day, with their credits, an estimated ruble value and a split of sessions whose dispatch failed
  (`failed`) from those with no dispatch to judge them (`ungraded`). `note` carries the rule below.

**Kiro credits never enter `cost.creditsRub`.** `summary.cost` is the measured bill; the Kiro section
values its own credits beside it, from the same `valuation.rateRefs` the money block reads, and the
two figures are never summed. The section says so in `note` on every frame, and the money card draws
the estimate as a separate labelled line - see *The estimate never enters the measured bill*.

Each page subscribes to the block that carries its section on `/api/live` (see *The live channel*):
the Agents page to `agents.summary` and `kiro.summary`; the Overview page to the `overview.*` blocks;
Tasks and Projects to `tasks.rows` and `projects.list`, beside which `sessions.summary` is read. A
page that wants a section its current subscriber does not carry adds that block id to its route's
`blocks` list (`web/src/pages/<name>/index.ts`); the shell then subscribes it and no server file
changes. Until a page declares the block, the section is still in `--dump-state` and in `hbm sections`
- a page that does not subscribe it simply does not draw it yet.

`--dump-state --blocks <id>` prints one section alone: the block's paths, `generatedAt` at the root
and on `summary`, and `warnings`. The whole document is what the golden
(`tests/fixtures/golden/state.json`) pins, and each section's counts are printed by its own flag -
`--selftest-agents`, `--selftest-stall`, `--selftest-kiro-section` (see *Run*) - because a role or a
repo per line would bury the `--selftest` budget.

**Where the blocks are documented.** The block table itself - every block id, its `carries` paths,
its `needs` labels, its clock and whether it is warm - is
`.opencode/specs/live-dashboard/design.md`, «Реестр блоков», and `tests/test_blocks_complete.py` keeps
the registry and that table equal. The four metrics sections above are the rows this spec added to it;
`docs/backend-architecture.md` (section 4) still describes the `/api/state` snapshot and
`SECTION_REGISTRY`, which live-dashboard task 18 deleted - read the design file, not that section,
for the current block map.

## Metric definitions and the chip rule

| Metric | Definition | Limit |
|---|---|---|
| Work p90 | p90 of `workMinutesMax`, nulls excluded | 30 min |
| Fix-round share | merged rows with `fixRounds > 0` / merged rows | 10% |
| Violations | sum of computable rule kinds across rows | 0 |
| `task-over-30min` | `workMinutesMax > 30` | 0 |
| `continue-after-gate` | `continuations > 0` | 0 |
| `over-90min-to-gate` | `minutesToFirstGate > 90` | 0 |
| Overhead | `summary.overhead.totalRub` - sessions outside a worktree plus the provider residual; period-level, never per task | no limit |
| `experiment-no-tests` | not computable from the ledger (no test field) | shown as `n/a` |

Chip status: **red** above the limit, **yellow** at 80% of the limit or when fewer than five samples
support the number, **green** otherwise, **unknown** with no data. Credits carry no limit and are
shown neutral. The violations target is zero, so any computable violation count is red; a violation
kind with no owning rule is red for the same reason.

## Money and tokens

Rubles live in `costRub` and its split (`costWorkRub`, `costGateRoutineRub`, `costGateDeepRub`);
`costReported` counts the dispatches the billing could price, and **`costReported === 0` means the
price is unknown — never 0 ₽**. Every total is computed over priced rows only and every caption states
the coverage (`pricedTasks` of `tasksWithCostField`).

Tokens live in `tokensIn`, `tokensOut` and `cacheRead`. The producer stores `0` where it could not map
a session, which cannot be a real value for a dispatched task, so the UI renders a stored `0` in
`tokensIn`/`tokensOut` as "not recorded" and keeps a `0` cache read as a real zero.

`credits` is a third unit: **Kiro credits**, not rubles. It is shown in its own column, its own panel
group and as its own labelled line inside the money block, next to its dated estimate (see *Kiro credit
valuation*); it is never added to any ruble total.

`summary.cost` (`totalRub`, `workRub`, `gateRoutineRub`, `gateDeepRub`, `pricedTasks`, `rows`,
`unpricedTasks`, `tasksWithCostField`, `coveragePct`, `deepSharePct`, `foreignRequests`,
`unfilteredTasks`, `unfilteredRequests`, `pricedMergedTasks`, `perMergedRub`, plus the overhead
copies `billTotalRub`, `shareOfBillPct`, `taskPricedRows`, `taskRows`) and `summary.tokens`
(`in`, `out`, `cache`, `total`, `tasksWithTokens`, `tasksWithTokensMerged`, `coveragePct`,
`perMerged`) are computed server-side from the ledger. Weekly and daily buckets carry `cost`,
`costWork`, `costGate`, `priced`, `pricedMerged`, `tokens` and `tokensMerged` so the charts use the
same denominator as the KPI: one merged task that actually has a value.

`costUnfiltered` counts requests whose model was unknown: their rubles are counted, but the work/gate
split is a best effort, so the task panel carries the chip "role split is approximate" and the Money
view repeats the count. `costPriced` / `costUnpriced` drive the coverage row ("8 of 9 dispatches").

**Overhead is a separate bucket, not a task cost.** It is spend that no task record owns: measured on
2026-11-18, 1582 of 1604 session rows (3 633 of 3 637 RUB) predate 2026-11-17, the day per-task money
and tokens started being recorded, so almost all of the bucket is ordinary worker and gate work from
before that - the same work, without attribution. It is the money the account paid outside every
task worktree — sessions that ran elsewhere plus the PlusVibe residual — and it is **never added to
`rubles per merge`** or to any other per-task figure: the per-merge number is the task bill only.
The bucket carries the same coverage rule as every other sum: rubles over priced sessions, the count
of priced sessions out of `sessions - coveredSessions`, and the task side as `taskPricedRows` of
`taskRows`. `summary.cost.perMergedRub` and `totalRub` are untouched by the overhead file — the
`billTotalRub`, `shareOfBillPct`, `taskPricedRows` and `taskRows` in `summary.cost` are copies for
the share line, which is why the same ledger reports the same task bill with or without it. The hero
value on Money and Overview is this bucket plus `summary.cost.totalRub`, and nothing else.

## Where the money comes from

One unit on screen - the ruble - and only what can be proven enters it. `summary.spend` is that
number per day and for the window, and `summary.activity` is what happened on the same days.

The two cover different spans on purpose. The calendar reads `summary.activity.year`: 371 days
(53 whole weeks) ending no earlier than today, every date present, with the activity counters of
that day and its `spendRub` — and the spend chart keeps the 14-day report window in
`summary.spend.days` / `summary.activity.days`. Both are built from the same rows: the year calls
`build_spend` once over its own date list, and because that function prices a day by its date the
shared days agree with the window to the kopeck. A wider calendar does not widen the chart.

| Source | Artefact | Currency | To rubles |
|---|---|---|---|
| PlusVibe, work and sessions | ledger `costWorkRub`, overhead `kind=session` | RUB | as written |
| PlusVibe, provider invoice | overhead `kind=residual` | RUB | `providerTotalRub` **instead of** that day's PlusVibe rows |
| Gates | ledger `costGateRoutineRub` / `costGateDeepRub` | RUB | as written |
| RouterAI (tasks, audio) | ledger `costWorkRub`, overhead `kind=session` | RUB | as written |
| DeepSeek direct (work) | ledger `costWorkRub`, overhead `kind=session` | USD | x `rubPerUsd` of the day |
| Kiro (work) | overhead `kind=kiro`, ledger `credits` | credits | x `rate_at(day)` |
| Codex | `subscriptions` in the price file | USD/month | `usd x fx / days in the month` |
| Empty or unknown provider | ledger / overhead | `null` | not summed, counted instead |

**The day rate rules every conversion.** A USD amount is converted with the `rubPerUsd` entry whose
`validFrom` is the last one not after that day, through the same `rate_at` the Kiro estimate uses -
there is no second rate, no average and no current-rate shortcut. Kiro credits are priced with the
tier and the FX rate of their day, and a subscription is `usd x fx / calendar days of the month`, so a
30-day month charges `usd x fx / 30` and adds back exactly `usd x fx` over the month.

**The provider invoice beats the rows.** When the overhead file carries a `kind=residual` row with
`providerTotalRub` for a day, that number *replaces* the ruble PlusVibe rows of the same day
(`basis: "provider"`). It is never added on top of them - the residual already contains them - and
ruble rows of other providers (RouterAI) plus the task bill of the day are added beside it. A day
without an invoice sums its rows and reports `basis: "rows"`.

**A subscription is background, not work.** Codex is recorded as a manual $20/month entry in
`harness-credits-pricing.json` (`{id, name, usd, period: "month", validFrom, activeUntil?}`), because
no API returns that bill. Edit that entry to change the price, add `activeUntil` to stop charging it,
and drop the key entirely to stop the background spend - the server then reports
`subscriptions-not-declared`. A day whose only part is a subscription is not `measured`: the chart
draws it as a background band, not as a day of work.

**Unknown currency is excluded and counted, never guessed.** A row whose provider is empty or unknown
gets `currency: null`, stays out of every ruble sum, and is counted in `unpricedCurrency.rows` with a
`currency-unknown:<n> rows` warning; a row without a `currency` field is an older producer and takes
its currency from the provider name instead. Nothing is converted at a rate the data does not carry:
when the price file is invalid or missing, `usdRub`, `creditsRub` and `subscriptionsRub` are `null` and
the day shows only the rubles it measured.

**A session can switch providers mid-flight, so its cost is split per message.** The producer pages
each session's messages and writes `parts: {rub, usd}` next to the row, and those parts win over the
row's `currency` and `provider`: a session that starts on DeepSeek and ends on PlusVibe contributes
its ruble messages to `rub` and its dollar messages to `usdRub`, converted at the rate of that day.
Whatever the split cannot attribute is not money and is not guessed into either currency - it lands in
`summary.spend.unverified = {units, sessions}` and raises a `mixed-unreconciled:<n>` warning, where
`units` is a unit-less remainder, not rubles, and is deliberately outside `totalRub`. A historical row
that carries no `parts` is checked against the median implied price (`costRub` per million of
`tokensIn + cacheRead`) of its own `(provider, model)` pair, built only from the rows that figure up
cleanly: a pair with fewer than five such rows is skipped with a `median-thin:<n>` warning, and a row
more than five times off the median - or below a fifth of it - keeps its whole `costRub` in
`unverified` instead of in `rub`. A day whose only money is unverified has `rub: null` and is not
`measured`, because a remainder is not a measurement.

## Proxy budgets, the refusal path and the watchdog

Every paid call runs through a local LiteLLM proxy that owns three lanes: `pv-deep` (120 ₽/day,
Sonnet and Opus for the deep gates and T3 work), `pv-flash` (180 ₽/day, the flash models) and `bots`
(20 ₽/day, DeepSeek subagents and probes). The budget is checked on each request, not once per
dispatch: a lane that has spent its day answers HTTP `429` and the request never reaches the
provider, and `~/.config/opencode/state/litellm.log` carries the lane, the model, the actual `spend`
and the `max_budget` it crossed. The config holds prices in dollars, rewritten daily from the ruble
feed and the CBR rate by `scripts/fx-config.py`; the +3 % slippage sits in the price and never in the
budget, so the lane stops inside its 120 / 180 ₽ of real spend instead of the margin cancelling
itself out to nothing.

Two paid lines are **not** proxied, and that is a decision, not a gap. `opencode-go/*` is a
subscription whose authorisation lives inside the CLI and which has neither a key nor a base URL, so
the proxy cannot see its requests at all - the watchdog below covers that line instead. The RouterAI
audio channel (`scripts/audio-gen.ps1`, Lyria and seed-audio) charges a fixed price per request that
never touches the PlusVibe daily budget, so putting audio behind the proxy is a separate job.

**The refusal path is one config key plus our own guard.** The proxy checks the lane before the
request, so a request already in flight still finishes and a lane can overshoot by its own price by
no more than one call. When the proxy is down, the harness keeps running on the direct providers:
`modelRouting.paid: "direct"` in `opencode.jsonc` (or `ORCA_ORCH_MODEL_ROUTING=direct` for a single
test run) makes `orca-orch.ps1` hand the worker the original `plusvibe/<id>` or `deepseek/<id>`
instead of a lane, while the `plusvibe` and `deepseek` providers stay declared and simply unreferenced.
The second line is `Assert-PlusVibeBudget`: it refuses the next PlusVibe dispatch with the code
`plusvibe-daily-cap` once the provider's own counter `spendTodayRub` (`GET
https://plusvibeapi.ru/api/key/usage`) has reached **300 ₽/day**, and a single day can be widened with
`ORCA_ORCH_PLUSVIBE_DAILY_RUB`. It matches `plusvibe/*` model ids - the direct-mode shape - which is
exactly why it is the fallback and not the main line: a sick proxy is repaired with
`litellm-run.ps1 status` and `start`, never by widening the cap. If the counter cannot be read, the
guard warns and lets the dispatch through instead of stopping the harness on a network hiccup.

**The watchdog covers the line the proxy cannot see.** `harness-watchdog.ps1` kills a dispatch at the
first of **40 minutes** of wall clock, **60 turns** or **5 000 000 tokens**, and at **25 minutes** for
the local coder (`runtime = "local"`, llama.cpp). Turns and tokens come from the dispatch's own row in
`sessions`, the token figure being `tokens_in + tokens_out + cache_read + cache_write` - cache reads
are the bulk of this harness's tokens, so a sum without them would leave the five-million line out of
reach. It kills through the launcher (`orca terminal close` plus an `exit-<dispatch>.txt` marker of
`137` for a terminal; `orca orchestration worker-stop --dispatch` for a supervised worker), writes the
`killed` event with `reason` (`minutes` / `turns` / `tokens`), the `threshold` crossed and the
`dispatch` id, and moves the dispatch to the terminal status `timeout` both in the journal and in
`orca-orch.json` - through `orca-orch.ps1 timeout`, because the state file belongs to that script. When
the journal cannot answer the turns or the tokens, those two thresholds are skipped and the minutes
still apply.
Whether the work is republished or investigated is the conductor's call, not the watchdog's;
`-DryRun` prints every decision and touches nothing.

**A kill and an FX refresh are read from the journal.** Both are rows of `events`, and one query
answers for both:

```
py -3 scripts/harness-db.py query --sql "SELECT at, kind, task_key, payload FROM events WHERE kind IN ('killed','fx-refresh') ORDER BY id DESC LIMIT 20"
```

`killed` carries `reason`, `threshold` and `dispatch`; `fx-refresh` carries `date`, `rate` and
`effectiveRate` (the CBR rate times 1.03), or `payload.error` when the CBR was unreachable - and that
failure row is written at most once an hour, so a real refresh cannot drown in 144 identical lines a
day. An `mtime` on the config is only a secondary hint and never the proof, because the CBR publishes
no rate at the weekend; the proof is the `fx-refresh` row.

**`timeout` is a failure, not a success.** The watchdog's kill is a terminal status with a finish but
no finished work, so both readings that grade a dispatch carry `timeout` beside `failed` and `crashed`
in `FAILED_STATUSES` (`harness/views/agents.py`, `harness/views/kiro.py`). The reason is arithmetic: a
timed-out dispatch still spent its money and its wall clock and produced nothing that closed a task,
and counting it as a success would raise the role's completion rate exactly while the harness was
burning budget on a loop - the one case the watchdog exists to make visible. A non-zero exit code is a
failure whatever the status says, and a status outside this frozen vocabulary is not invented as a
failure, is not `done` for the watchdog (it keeps watching such a dispatch), and is not counted as a
finished row when it is the `unknown` the reconcile writes: `tests/test_terminal_statuses.py` pins all
three cases.

## Efficiency index

`days[].eff` and `weeks[].eff` are computed server-side (`bucket_efficiency`): **100% minus a weighted
sum of five frictions**, each measured against the level where it costs the whole bucket:

| Friction | Measured | Zero point | Weight |
|---|---|---|---|
| Rework | share of rows that needed rework | 50% | 0.40 |
| Work time | mean work minutes per task | 60 min | 0.25 |
| Continuations | share of rows continued after a gate | 50% | 0.15 |
| Violations | share of rows that broke a rule | 50% | 0.10 |
| Gate latency | share of rows waiting over 90 min | 50% | 0.10 |

Rework leads because one rework costs a whole extra dispatch. The work-time friction needs at least
five measured rows in the bucket; below that it is skipped, the weights are renormalised over the
remaining frictions, and `effFactors` on the bucket says what counted (`penalty`, `raw`, `weight`).

Money and tokens are deliberately **not** in the index: their coverage is 5–20%, so a day with a priced
bill would score lower than an identical day whose bill was never collected. They are shown in the
hover tip instead, next to the day's other numbers.

The chart plots the index per day and draws the period median as a dashed line. Hovering a day (the
whole column is the target, not the four-pixel dot) opens a tip with the day's score and its rubric
badge, its delta to the median, and its raw numbers — merged/total, rework, work over 30 min,
continuations, violations, cost, tokens.

## Language

The header carries an RU / EN switch. The choice lives in `localStorage` under `harness.lang` and
falls back to the browser language (`ru*` -> Russian). All chrome, captions and field labels are
translated; ledger values, rule ids, agent names and commands stay exactly as stored, because they are
the vocabulary the tooling uses. The column density of the task table is remembered the same way
(`harness.density`).

## Design system

The shell and the charts follow the trading-desk dashboard (`traider-bot`): one accent colour, explicit
pos/neg semantics, hairlines instead of frames, a single duration scale.

* Tokens live in `web/src/app/styles/tokens.css`, imported by `web/src/app/main.ts` ahead of
  `base.css`, `tables.css` and `app.css`: `--bg #0b121a`, `--panel #121c28`, `--panel-2 #1a2634`,
  `--line`, `--line-2`, `--text`, `--muted`,
  `--accent #4db3ff`, `--pos #5fd38d`, `--neg #ff7b7b`, `--warn #f5a524`, plus `--lift`,
  `--radius`/`--radius-sm`, `--ease-out`, `--dur-fast`, `--dur-enter`. Status colours (`--green`,
  `--yellow`, `--red`, `--blue`) are aliases, so chips and KPI borders cannot drift; chips are tinted
  with `rgba()` of the same colour instead of hexes.
* Charts are ECharts options through the one `BaseChart` component (`web/src/shared/ui/chart`), the
  SVG renderer, resized from a `ResizeObserver`, and updated with `setOption` on the same instance
  (see *Informer* in [`docs/frontend.md`](docs/frontend.md)). The efficiency chart keeps the median as
  a dashed zero line, `--pos` above it and `--neg` below, so "better than typical" has a colour.
  Data updates never animate; entrance is a short opacity + rise, removed under
  `prefers-reduced-motion`.
* **Every chart has a tooltip, without exception**, through one component: the card is ECharts' own
  `TooltipComponent` (`web/src/shared/ui/chart/echarts-setup.ts`) driven by each option's `tooltip`
  block — an axis chart answers a hover anywhere in its column, a heatmap any cell — and a native SVG
  `<title>` is never the tip, because it is slow, unstyled and cannot be read comfortably.
* The tip is mouse-driven: `BaseChart.vue` renders a plain `div` with no `tabindex` and no focus or
  `Esc` handler, so a keyboard cannot open or close it.

## Layout

```
serve.py        server, parsing, validation, --selftest, --dump-state
index.html      the shell: /app.css + /app.js and <div id="app"> (boot block inlined)
harness/app/blocks/  the block registry, store, scheduler, hub, collectors and --dump-state
web/src/        the Vue app: app, pages, widgets, features, entities, shared (FSD)
scripts/        build.mjs (Vite wrapper), check-fsd.mjs, otel-series-probe.py
ops/otel/series-map.json   the measured series catalog
docs/frontend.md           the client's layers, commands, informer and rules
README.md       this file
dist/           generated: app.js, app.css, app.js.map, build.json (not committed)
```

There are no image assets, no emoji and no external requests: every dependency is bundled into
`dist/`. The client's network calls are the one WebSocket `/api/live` (block frames and `job` frames)
and the `/api/otel/*` proxy for the Observability, Agents and Session pages. Nothing else on the page
is fetched: the first paint reads the boot block that the HTML already carries.
