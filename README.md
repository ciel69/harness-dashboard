# Harness dashboard

A local, **read-only** dashboard for the agent-harness feedback loop: it answers *is the harness
healthy, and what is degrading?* It reads the harness ledger, the rule registry, the weekly review
files and the eval runs, then renders an overview, a task table, the rule registry, an eval matrix
and the latest review.

The interface speaks **Russian or English** (switch in the header, remembered per browser), and every
task shows what it **cost in rubles** — in the table, in the detail panel and as a KPI. The ledger has
no token field, so tokens are reported as not recorded rather than invented.

No frameworks, no npm, no CDN. Python 3 standard library server + vanilla HTML/CSS/JS, hand-built
inline SVG charts. Works fully offline.

## Run

```powershell
cd E:\my-projects\harness-dashboard
py -3 serve.py                       # http://127.0.0.1:8787
py -3 serve.py --port 9000 --host 127.0.0.1
py -3 serve.py --state-dir C:\Users\me\.config\opencode\state
py -3 serve.py --evals E:\my-projects\harness-lab\evals.jsonl
py -3 serve.py --selftest            # parse every source, print counts, exit 1 on a problem
```

`--selftest` prints one line per source (ledger, rules, reviews, evals) and fails on a malformed
line, a missing required field or a missing ledger/rules file. A missing `evals.jsonl` is not a
failure: the eval matrix is documented to start empty.

Default sources:

| Source | Path | Required |
|---|---|---|
| Ledger | `%USERPROFILE%\.config\opencode\state\harness-ledger.jsonl` | yes |
| Rule registry | `%USERPROFILE%\.config\opencode\state\harness-rules.jsonl` | yes |
| Reviews | `%USERPROFILE%\.config\opencode\state\harness-reviews\harness-review-*.json` | yes (may be zero files) |
| Eval runs | `E:\my-projects\harness-lab\evals.jsonl` | no |

Endpoints: `GET /`, `/index.html`, `/app.js`, `/styles.css`, `/README.md`, `/api/state`, `/health`.
`/api/state` caches each file by `(mtime_ns, size)`, so pressing **Refresh** re-parses only what moved.

## Read-only by construction

The server opens every source with `open(..., "r")`. There is no write path, no POST handler, no
form, no "apply" button: `do_GET` is the only request handler and the only mutating thing in the
process is an in-memory parse cache. The rule registry view shows the revoke command as copyable
text instead of running it. Deleting or editing data stays a human action in the owning tooling
(`harness-ledger.ps1`, `harness-review.ps1`).

## Views

**Overview** - five KPI cards (merged tasks, work p90 against 30 min, fix-round share against 10%,
violations against a target of 0, cost in rubles) with a red/yellow/green border and a chip that only
appears when something needs attention, a verdict line with the colour legend, a weekly SVG bar chart
of tasks merged vs tasks with a fix round (toggle to daily), and a violation bar list by rule.

**Tasks** - every ledger row in a sortable table (click a header). The default *Compact* view is nine
columns: task, repo, outcome, cost in rubles, work max, time to first gate, fix rounds, verdict and
creation date. **All fields** adds mode, runtime, attempts, continuations, gate rounds and total
minutes. Filters cover repo, outcome, mode, runtime, work-minutes range and free text; a filter with
no values in the ledger is not rendered. Clicking a row opens a side panel with every field, labelled
in plain language with the raw key as a tooltip, money formatted in rubles, nulls marked "missing"
instead of zero, and red marks on `workMinutesMax > 30`, `continuations > 0`,
`minutesToFirstGate > 90`. Deep link: `#tasks/<repo>/<task>`.

**Rules** - the registry with status, metric, before -> after from the newest review's `decide`
block, a verdict badge (keep / revert / gathering / unmeasured / awaiting-probe) with the reviewer's
reason, cost per task in rubles and thresholds. A row whose verdict is `revert` is red and carries
`harness-review.ps1 -Revoke <id> -Apply` as selectable text with a copy button. The UI never writes.

**Evals** - a matrix of tasks (rows) against runs (columns, chronological), each cell pass/fail plus
minutes; a pass followed by a fail on the same task is highlighted as a regression and listed below.
With no `evals.jsonl` the view explains that a baseline run is needed and prints the command.

**Review** - the newest `harness-review-*.json` rendered: history stats, propose / decide / revert
buckets, regressions, and next actions. Next actions come from the companion `.md` when present,
otherwise they are derived from the registry and the ledger (marked as derived). With no review file
the view shows the command that generates one.

## Data contract

Everything the server needs, field by field. **Any numeric field may be `null`; null means "unknown"
and is never coerced to 0.** The server keeps the raw value and adds derived fields.

### `harness-ledger.jsonl` - one JSON object per task

Required: `key`, `repo`, `task`, `outcome`, `createdAt`.
`outcome` is one of `merged | closed | active | open`.

Numeric fields (null allowed): `attempts`, `continuations`, `workFailed`, `workWithExit`,
`gateRounds`, `fixRounds`, `deepGates`, `minutesToFirstGate`, `minutesTotal`, `workMinutesSum`,
`workMinutesMax`, `credits`, `creditsWork`, `creditsGate`, `creditCap`.
Booleans: `tzUnknown`, `overCap`. Text: `taskNum`, `spec`, `base`, `baseCommit`, `mergeHead`,
`runId`, `mode`, `parent`, `finalVerdict`, `runtime`, `model`, `agent`, `effort`.

Added by the server per row: `createdAtParsed` (UTC ISO or null) and `violationKinds` (array of the
rule kinds this row breaks).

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

### `/api/state`

`{generatedAt, sources, ledger[], rules[], reviews[], evals[], summary{}, warnings[]}`.

`summary` is computed server-side from the ledger, not copied from the review file:

* `counts` - rows and per-outcome counts;
* `workP90` - p90 of `workMinutesMax` over non-null values (linear interpolation), `n`, `missing`,
  `limit` 30, `status`;
* `fixShare` - merged tasks with `fixRounds > 0` divided by merged tasks, in percent, `limit` 10;
* `violations` - `total` (sum over computable kinds), `byKind` (count, computable, registered,
  owning rule ids) and `byRule`;
* `weeks` (12 ISO weeks) and `days` (14 days) - `merged`, `fix` and `total` per bucket;
* `credits` - work/gate/total sums over non-null values and how many tasks report them;
* `evals` - runs, rows, tasks, last run and its pass rate;
* `limits`, `warnings`.

## Metric definitions and the chip rule

| Metric | Definition | Limit |
|---|---|---|
| Work p90 | p90 of `workMinutesMax`, nulls excluded | 30 min |
| Fix-round share | merged rows with `fixRounds > 0` / merged rows | 10% |
| Violations | sum of computable rule kinds across rows | 0 |
| `task-over-30min` | `workMinutesMax > 30` | 0 |
| `continue-after-gate` | `continuations > 0` | 0 |
| `over-90min-to-gate` | `minutesToFirstGate > 90` | 0 |
| `experiment-no-tests` | not computable from the ledger (no test field) | shown as `n/a` |

Chip status: **red** above the limit, **yellow** at 80% of the limit or when fewer than five samples
support the number, **green** otherwise, **unknown** with no data. Credits carry no limit and are
shown neutral. The violations target is zero, so any computable violation count is red; a violation
kind with no owning rule is red for the same reason.

## Money and tokens

`credits` is the money the ledger records, and it is denominated in **rubles**. The dashboard sums it
for the KPI, shows it per task in the table (three decimals under 1 ₽), and splits total / work / gate
in the detail panel.

The ledger has **no token field** and neither does orca-orch state, so the dashboard never prints a
token number: the detail panel says tokens are not recorded. Showing them would require the ledger
producer to write `inputTokens` / `outputTokens` / `cacheRead` per task (see `.orca/QUESTIONS.md`).

## Language

The header carries an RU / EN switch. The choice lives in `localStorage` under `harness.lang` and
falls back to the browser language (`ru*` -> Russian). All chrome, captions and field labels are
translated; ledger values, rule ids, agent names and commands stay exactly as stored, because they are
the vocabulary the tooling uses. The column density of the task table is remembered the same way
(`harness.density`).

## Layout

```
serve.py     server, parsing, validation, summary, --selftest
index.html   five view sections (#view-overview, #view-tasks, #view-rules, #view-evals, #view-review)
app.js       fetch + render; SVG helpers; table, matrix and panel builders
styles.css   dark compact theme, monospace numbers, tabular figures
README.md    this file
```

Charts are built with `document.createElementNS`; there are no image assets, no emoji and no
external requests. The only network call the client makes is `fetch('/api/state')`.
