# The gate machine: what `otel-baseline.md` is, and what writes it

`scripts/otel_gates.py` answers one question per mode and nothing else: **is this claim true
of the repository and the stores, right now?** The modes are closed at six (R12.5): a
seventh one is a paragraph here, not code. The stack's own page is `docs/otel-stack.md`;
this file is the machine-written half (one `## group:` section per deletion group, below)
and the prose that says what each mode means.

## The interface

The harness reaches the machine through one dispatch line:

```
py -3 scripts/otel-accept.py --gates check-proof
py -3 scripts/otel-accept.py --gates "deletion-baseline:live"
py -3 scripts/otel-accept.py --gates "deletion-proof:live"
py -3 scripts/otel-accept.py --gates golden-diff
py -3 scripts/otel-accept.py --gates "scenario:redaction"
py -3 scripts/otel-accept.py --gates require-tag
```

`--gates <mode>` takes one argument, so a group travels as `<mode>:<group>`. Exit codes are
the harness's own: **0** the claim holds, **1** a claim did not hold, **2** the claim cannot
be judged (a store down, `rg` missing, a base that does not exist yet). Every mode also runs
standalone (`py -3 scripts/otel_gates.py --check-proof`).

## The six modes

| Mode | Reads | Passes when | Fails when | Unavailable when |
|---|---|---|---|---|
| `--check-proof` | `docs/otel-proof.md`, Tempo, `ops/otel/proof-archive/`, git | `PROOF sha=`, two task6 lines of different runtimes (one `opencode`), `PASS task10 compared=N=1.. disagree=0`, every trace computes its R4.4 link with the claimed runtime, the sha is an ancestor of `HEAD` | a claim is missing or false | Tempo does not answer, or the task10 reconcile (a stub until task 10) cannot be re-run |
| `--deletion-baseline <group>` | `ops/otel/deletion-patterns.json`, `rg`, git | at least one alternative is not `vacuous`; its `## group:` section is written | every alternative is `vacuous` | `rg` missing |
| `--deletion-proof <group>` | this file, `rg`, git | every baseline alternative that was not `vacuous` now matches 0, `must_not_exist` paths are gone, `size_guard` files shrank | the section is missing, its sha is not an ancestor, anything still matches, a path is still there, `rg` exit 2 | `rg` missing |
| `--golden-diff [--base <ref>]` | `git show <base>:tests/fixtures/golden/state.json`, the **working** file | no path outside `efficiency`/`agents` changed | any other path changed | the base does not exist |
| `--scenario redaction` | collector `:4318`, Tempo `:3200` | no `gen_ai.prompt`/`content`/`text` key or body copy survives at span level or event level, and the run's own `scenario.run` marker arrived | any level leaks | the collector or Tempo does not answer |
| `--require-tag` | git | `pre-otel-delete` exists and is an ancestor of `HEAD` | it does not exist, or is not an ancestor | - |

## `--check-proof`: the proof's content, not its prose

```
PROOF sha=<commit>
PASS task6 opencode (nested) trace_id=<id>
PASS task6 kiro (attribute) trace_id=<id>
PASS task10 compared=<N> disagree=0 since=<ts> until=<ts>
archive-expires=<date>
```

* `RESULT task6 codex alone` is not a `PASS` and fails as an unrecognised claim; so does an
  `OWNER-DECISION` line without `min_runtimes=... date=... reason=...`.
* One task6 line is enough only under `OWNER-DECISION min_runtimes=1`, and the chosen line
  must still be an `opencode` one (measured: a single `kiro` line fails).
* Each line is re-read from Tempo: the trace's **resource** must carry `harness.runtime`
  equal to the claim; the trace must hold a dispatch span (`gen_ai.operation.name =
  invoke_agent`, through `otel-accept.py`'s own reader, so a probe span sharing the operation
  is not a dispatch); and R4.4 must hold for the claimed link - `nested`: an LLM span **and**
  a tool span whose `parentSpanId` is the dispatch span's id; `attribute`: another span whose
  **resource** carries this dispatch id. `harness.link_kind` on the dispatch span is never
  compared - the trace is the evidence.
* `WARN archive-stale` when SHA-256 of `ops/otel/proof-archive/harness-spans.jsonl` differs
  from the live spool's; `WARN archive-expired` when `archive-expires` is in the past.
* The tag is not required here - `--require-tag` is its own mode.

## The deletion ledger, and the copy that must not match itself

`ops/otel/deletion-patterns.json` lives outside every `scope`. Groups: `ui` (`src`),
`plugin` (`scripts`), `readers` (`harness`), `live` (`harness`); one alternative per entry,
plus `exclude_paths`, `must_not_exist` and `size_guard`.

The gate machine names the live spool and `run_live` in its own docstrings, so the `scripts`
group carries `otel_gates.py` in `exclude_paths`. Measured 2026-11-23: the `live`
alternatives counted over `scripts/` with that exclusion cleared match **2** and **1** places,
all inside the machine's own text, and **0** with the exclusion in place; a baseline that
counted them could never reach zero.

`--deletion-baseline` rewrites only its own `

## group: live
sha: a257511e82d46bcf36ec17e0b3daec9791b1cf1e
taken: 2026-11-24T19:01:00Z
- telemetry.live: matches (1 match(es), 0 excluded) pattern `\btelemetry\.live\b`
- from-harness-telemetry-live: vacuous (0 match(es), 0 excluded) pattern `from harness\.telemetry import [^#\n]*\blive\b`
- from-dot-live: vacuous (0 match(es), 0 excluded) pattern `from \. import [^#\n]*\blive\b`
- from-dotlive-import: vacuous (0 match(es), 0 excluded) pattern `from \.live import`
- ingest_spans: matches (4 match(es), 0 excluded) pattern `\bingest_spans\b`
- run_live: matches (2 match(es), 0 excluded) pattern `\brun_live\b`
- SPOOL_FILE: matches (3 match(es), 0 excluded) pattern `\bSPOOL_FILE\b`
- EVENT_KINDS: matches (5 match(es), 0 excluded) pattern `\bEVENT_KINDS\b`
- must-not-exist harness/telemetry/live.py: PRESENT
- must-not-exist tests/test_live_spans.py: PRESENT

## group: plugin
sha: a257511e82d46bcf36ec17e0b3daec9791b1cf1e
taken: 2026-11-24T19:01:00Z
- repair-span-session: matches (7 match(es), 0 excluded) pattern `repair-span-session`
- repair_spans: vacuous (0 match(es), 0 excluded) pattern `repair_spans`
- must-not-exist scripts/repair-span-session.py: PRESENT
- must-not-exist tests/test_repair_spans.py: PRESENT
- must-not-exist .opencode/specs/telemetry-plane/opencode-plugin-snippet.js: PRESENT

## group: ui
sha: a257511e82d46bcf36ec17e0b3daec9791b1cf1e
taken: 2026-11-24T19:25:51Z
- initEffMatrix: matches (3 match(es), 0 excluded) pattern `\binitEffMatrix\b`
- renderEffMatrix: matches (4 match(es), 0 excluded) pattern `\brenderEffMatrix\b`
- effBodyHtml: matches (2 match(es), 0 excluded) pattern `\beffBodyHtml\b`
- sessionsHtml: matches (2 match(es), 0 excluded) pattern `\bsessionsHtml\b`
- renderAgents: matches (4 match(es), 0 excluded) pattern `\brenderAgents\b`
- bindLogs: matches (3 match(es), 0 excluded) pattern `\bbindLogs\b`
- renderSession: matches (3 match(es), 0 excluded) pattern `\brenderSession\b`
- renderLogs: matches (3 match(es), 0 excluded) pattern `\brenderLogs\b`
- must-not-exist src/views/agents.js: PRESENT
- must-not-exist src/views/effmatrix.js: PRESENT
- must-not-exist src/views/logs.js: PRESENT
- must-not-exist src/views/session.js: PRESENT
