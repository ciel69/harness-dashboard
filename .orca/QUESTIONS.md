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
