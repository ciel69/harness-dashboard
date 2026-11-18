# Questions for the coordinator

Task: add money and tokens to the harness dashboard, and show on the main page whether the harness got
more efficient relative to what it spends.

---

## 1. RESOLVED — where do per-task tokens and rubles come from?

The ledger now carries `tokensIn`, `tokensOut`, `cacheRead`, `costRub`, `costReported`,
`costWorkRub`, `costGateRoutineRub`, `costGateDeepRub`, `costPriced`, `costUnpriced`, `costForeign`.
The dashboard reads them straight from `harness-ledger.jsonl`, sums rubles over `costReported > 0`
only, and never derives rubles from tokens. Reference numbers verified against the brief:

| Task | total | work | routine | deep | priced / unpriced |
|---|---|---|---|---|---|
| dd-2-1 | 36.5391 | 6.7183 | 1.9528 | 27.868 | 8 / 1 |
| t3_contract | 0.2807 | 0.1763 | 0.1044 | 0 | 2 / 0 |
| t2_behaviour | 0.7434 | 0.7434 | 0 | 0 | 1 / 0 (foreign 3) |
| dd-6-1 | unknown (`costReported = 0`) | — | — | — | 0 / 2 |

---

## 2. How should a stored `0` in `tokensIn` / `tokensOut` be read?

**Blocks:** nothing: the UI ships with an assumption that is reversible in one line.

**The ambiguity.** Some rows store `tokensIn: 0` together with a non-zero `cacheRead` and a real
dispatch history (for example `cinderhold/dd-12`: `tokensIn 0`, `cacheRead 0`, credits 2.198). A task
that ran a worker cannot have consumed zero input tokens, so a stored zero looks like the producer's
"could not map sessions" rather than a measurement.

**What I shipped.** `tokensIn` and `tokensOut` equal to `0` are rendered as "not recorded" (a dash
with a tooltip); `cacheRead` equal to `0` stays a real zero, because a run without a cache hit is
plausible. The aggregates on the server still add the stored values as they are, so a summary total
can include those zeros.

**Recommendation.** Have the ledger producer write `null` instead of `0` when sessions cannot be
mapped, which removes the ambiguity at the source. If that is not possible, tell me to switch the UI
to "show the stored value as it is" and I will drop the special case; the change is two lines
(`tokenCell` and the `TOKEN_KEYS` branch in `fieldValue`).

---

## 3. Price coverage is 5% of the ledger, so the efficiency line is a data point, not a trend

**Blocks:** nothing, but it limits what the main-page chart can honestly say.

Today `costReported > 0` on 10 rows of 188 (37 rows carry the billing field at all), and all ten sit
in one ISO week (W47). The efficiency block therefore draws one bar, suppresses the rubles-per-merge
line (a line needs two buckets), and states the sample size in the caption. As more weeks are priced
the line appears by itself; no code change is needed.

**Recommendation.** Keep the producer pricing every dispatch, and revisit the chart after a second
priced week. If pricing stays partial, the honest fallback is the tokens-per-merge series, which
covers 37 rows today.
