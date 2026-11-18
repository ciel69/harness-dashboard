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

**What ships.** `days[].eff` = `100 − mean(penalty)` over three frictions, each saturating at half the
bucket:

* share of merges that needed rework (`fix / merged`);
* share of rows whose work minutes exceed the 30 min box (`over30 / total`);
* share of rows with a continuation after a gate (`contTasks / total`).

Money and tokens are excluded on purpose: their coverage is 5–20%, so a priced day would score lower
than an identical day whose bill was never collected. They sit in the tooltip and the day card.

For the current ledger the index reads 74.0, 63.8, 45.3, 57.5, 62.2, 66.7 over 13–18 Nov (median 63).

**What to check.** The three frictions are equally weighted and the 50% saturation is my choice, not a
rule from AGENTS.md. If the harness should weight rework higher (it is the one that costs a whole
re-dispatch) or should include violations, that is a one-line change in `bucket_efficiency` plus a
sentence in the README. Recommendation: keep the current three for a week, then compare the index with
the weekly review's verdict — if the two disagree, the weights are wrong.

---

## 3. Price coverage limits the money side of the page

`costReported > 0` on 10 of 188 rows, all in one week, so "cost per merge" is 19.25 ₽ over 7 merges and
the Money chart has one priced bucket. The efficiency index does not depend on it, which is why the
main page still shows a usable trend. Recommendation: keep pricing every dispatch; nothing in the UI
needs to change when coverage grows.
