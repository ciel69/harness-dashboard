# The harness improvement contract

This is the contract the `harness-analyst` agent works to. It makes a proposal **checkable**: a
reader can tell, without trusting the analyst, whether the proposal is complete, what it claims and how
the claim will be measured. Context: `docs/telemetry-plane.md` section 9.1, requirements 10.5-10.10 of
`.opencode/specs/telemetry-plane`. The agent profile is `harness-analyst-profile.jsonc` in the same
spec directory.

## Where a proposal lives

One file per run: `state/harness-proposals/<date>-<agent>.md`, where `<date>` is `YYYY-MM-DD` and
`<agent>` is the agent the bundle is about. It is the **only** file the analyst may write. A file holds
one to three proposals, each on a different file of the harness.

The input is one bundle built by `harness/telemetry/bundle.py`: `scope`, `numbers`, `evidence`,
`inventory`, `history`. The bundle is offline and deterministic; the analyst reads it, the repository
and the database, never raw session logs.

## The five parts

A proposal has five parts, in this order. **A missing part is a rejection, not a warning.**

1. **Observation with numbers.** What is wrong, measured: the figure, the counts it comes from, and the
   window (`scope.window`) and agent. "The reviewer fails often" is not an observation;
   "8 of 29 `shell` calls failed, window ..., agent `reviewer`" is.
2. **Cause.** The mechanism that produces the number, not the observation said again. If the bundle
   cannot support the cause, write it as `hypothesis:` and name the one lookup that settles it. An
   unlabelled cause the bundle contradicts is a rejection.
3. **The change.** One exact file (a path) and what to change in it: the key, the line, the sentence.
4. **Expected effect.** What the number should become and how it is measured: the same field of the same
   bundle, rebuilt on a later window of comparable size. The threshold is written now, before the change
   is tried.
5. **Cost.** What the change costs to make: the work (one edit, one worker task, one dispatch) and any
   running cost it adds. "Free" is a valid answer only if it is true.

## Rules

- **A proposal without numbers in part 1 is rejected.** The screen marks it `rejected: no numbers` and
  the curator ignores it. It is not "discussed" and it is not repaired by the owner.
- **A proposal names one file.** "Improve the harness", "tighten the prompts" or a list of three files is
  not a proposal. Two files are two proposals.
- **The analyst never edits code.** It proposes; a worker implements, a gate reviews, the owner decides.
  It does not change rules, skills, scripts or configs, and `git status` after a run must be clean.
- **The analyst never approves.** A proposal enters the registry (`harness-rules.jsonl`) as `proposed`
  and becomes `active` only after a before/after measurement on the same window shape. The threshold is
  fixed before the probe.
- **The analyst's model is not the judge.** It runs on `plusvibe/deepseek-v4.1-flash-1017`. A proposal
  whose file belongs to an agent running on that same model is marked `same-model` in its header, and
  only the owner may adopt it.
- **At most once a week.** More often is a machine that manufactures rules. The run's cost is recorded
  in `costs` (rubles, with its kind) and shown on the screen next to the proposals; a run without a
  recorded cost counts as not having happened.
- **No repeats.** The `history` part lists what was tried. Do not propose a rule that is already active;
  do not re-propose a reverted one without new numbers.
- **An empty week is valid.** When nothing in the bundle clears a threshold, the file says so and lists
  the figures checked.

## Proposal file format

```
# <date> <agent> - harness proposals
window: <scope.window.start> .. <scope.window.end>   bundle: <meta.tokens> tokens, truncated: <bool>

## 1. <one-line title>
file: <one path>                 status: proposed          [same-model]

**Observation.** <figure, counts, window, agent>
**Cause.** <mechanism | hypothesis: ... ; lookup: ...>
**Change.** <path> - <what to change>
**Expected effect.** <field> <now> -> <target>, measured by <rebuild the bundle on window ...>
**Cost.** <what it costs to make>
```

## Worked example

Built with `harness/telemetry/bundle.py` from the live `harness.db` (read-only) for agent `reviewer`,
spec `telemetry-plane`: 15 sessions, 255 spans, window `2026-11-22T08:54:50Z .. 2026-11-22T15:33:54Z`,
bundle 2 192 tokens, not truncated. The figures quoted below are from that bundle: `numbers.toolCalls`
140, `numbers.toolErrors` 9, `numbers.toolErrorRate` 6.4286, `numbers.tools` = `glob` 9, `grep` 53,
`read` 49, `shell` 29, and the nine entries of `evidence.toolErrors` (8 `shell`, 1 `grep`).

```
# 2026-11-22 reviewer - harness proposals
window: 2026-11-22T08:54:50Z .. 2026-11-22T15:33:54Z   bundle: 2192 tokens, truncated: false

## 1. Reviewer: shell calls fail more than a quarter of the time
file: ~/.config/opencode/opencode.jsonc (agent.reviewer.system)    status: proposed    same-model

**Observation.** In the window, `reviewer` made 140 tool calls and 9 failed (`toolErrorRate` 6.43 %).
8 of the 9 are `shell`: 8 of the 29 `shell` calls (27.6 %). `read` 0 of 49, `glob` 0 of 9, `grep` 1 of 53.
The shell failures sit in two of the 15 sessions: 5 in one, 3 in the other (the `grep` failure is in the
second). All 9 carry `error_class: unknown`.

**Cause.** hypothesis: the profile denies `shell` by default and allows only a list of `git` read
commands, so every other command the reviewer tries (a test run, `sqlite3`, a `py` call) is refused and
the refusal is logged as a tool error. lookup: the error text of the 8 failed spans is not in the
bundle; read it for the two sessions in `evidence.worstSessions` before adopting.

**Change.** `~/.config/opencode/opencode.jsonc` - in `agent.reviewer.system`, add one sentence stating
the shell allowlist (`git diff|status|log|show|worktree list|rev-parse|branch --show-current`) and that
any other command is refused, so the reviewer reads files instead of trying a command.

**Expected effect.** `reviewer` shell failures from 8 of 29 (27.6 %) to at most 3 of 29 (10 %) on the
next window of at least 15 reviewer sessions, read from `evidence.toolErrors` and `numbers.tools` of a
rebuilt bundle. If the lookup shows the failures are not refusals, the proposal is withdrawn.

**Cost.** One edit of one sentence, then `config-check.js`; no running cost (the prompt grows by about
50 tokens per request). Measuring costs one bundle rebuild, 0 rubles.
```

The example is complete by the rules above: it has a number in part 1, a mechanism in part 2 (labelled
as a hypothesis because the bundle carries no error text), one file in part 3, a target and a
measurement in part 4, and a cost in part 5. Without the figures in part 1 it would be rejected.

## The gate records which spec it judged

Every `orca-orch.ps1 spec` call appends one row to `harness-role-calls.jsonl`, and the `spec` field of
that row names the spec the gate answers for. Nothing is missing in the code: `-Spec` is declared in the
script's shared `param` block, and `Write-RoleCall` inside `Invoke-Spec` already writes the field. What
was missing is the call — **a gate call for a spec passes `-Spec <tasks.md>`**:

```
orca-orch.ps1 spec -Spec .opencode/specs/<name>/tasks.md -Brief @brief.md
```

A call without `-Spec` records `spec: null`, which reads as "not recorded": the field is not
reconstructed afterwards, the two-round cap (`Get-SpecGateRounds`) cannot count that call and says so in
a warning, and a reader cannot tell which spec the verdict belongs to. The convention is checkable on the
next gate without reading this document: the evidence is a new `kind: "spec"` row whose `spec` is not
null. Rows written by `converge` (`kind: "converge"`) always carry it — see
`docs/role-calls-converge.md`.
