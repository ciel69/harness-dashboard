# Kiro event-stream samples: what a Kiro session looks like on disk

`docs/telemetry-plane.md` section 1.2 names Kiro's store, and task 8 of
`.opencode/specs/telemetry-plane/tasks.md` asks for the adapter that reads it.
These two samples are the real shape, cut down so the parser is exercised against
what Kiro actually writes rather than an invented blob.

## Where the real stream lives

On this machine Kiro keeps each session as a directory:

    %USERPROFILE%\.kiro\sessions\<workspace-hash>\<sess_id>\session.json
    %USERPROFILE%\.kiro\sessions\<workspace-hash>\<sess_id>\messages.jsonl

Measured 22.11.2026: 443 session directories under `~/.kiro/sessions/`.
`messages.jsonl` is newline-delimited JSON, one event per line, in the envelope
``{"id": ..., "timestamp": ..., "payload": {"type": ..., ...}}`` - the event kind
is `payload.type`. There is also a legacy CLI store at `~/.kiro/sessions/cli/`
(`<uuid>.json` + `<uuid>.jsonl`, kinds `Prompt`/`AssistantMessage`) which the
adapter does not read; the directory form is what `orca-orch` dispatches write.

The event kinds the adapter reads, each becoming one span (section 3.1):

| `payload.type` | span | fields used |
|---|---|---|
| `turn_start` / `turn_end` | `turn` | `turnId`, `timestamp`, `stopReason` |
| `tool_call` / `tool_result` | `tool` | `toolCallId`, `toolName`, `success`, `durationMs` |
| `pending_interaction` | `interaction` | `toolCallId`, `interactionType`, `question` |
| `usage_summary` | (session credits) | `promptTurnSummaries[].usage` |
| `session_metadata` `key: creditSplit` | (session credits) | `value.main` |

## How they were truncated

They are not invented. Each started as a real stream read on this machine and was
cut down to the handful of events an adapter needs:

* `sess_11111111-...` is cut from `sess_cc8526ea-f360-444d-94b4-b18c723d403a`
  (`~/.kiro/sessions/ccb495dfe0e2432d/`): two turns, three tool calls with one
  failure, one `pending_interaction` with its `interaction_resolved`, two
  `usage_summary` events and the `creditSplit` running total Kiro writes. 22
  events.
* `sess_33333333-...` is cut from `sess_52de6b9f-bff4-4373-b819-1363e4ae2694`
  (`~/.kiro/sessions/148933ac59920635/`): the same shape minus `creditSplit` -
  the 342 of 406 sessions on this machine that carry `usage_summary` but no
  running total. 7 events.

Session ids, workspace paths, tool arguments and titles are rewritten to neutral
values. Event ids, key names, nesting and the field set are kept exactly as Kiro
writes them, and the timestamps are the real ones, so every duration in the tests
(the 55 270 ms first turn, the 1 334 ms `durationMs`) is the number the file
itself yields.

## What the fixture exercises, and what stays unproven

Exercised: the envelope shape, `payload.type` as the kind, turn pairing by
`turnId`, tool linkage to a turn by `turnId`/`executionId`, `success`/`durationMs`
and the timestamp fallback, the `pending_interaction` -> `interaction` mapping,
the credit running total (`creditSplit`) and the `usage_summary`-sum fallback,
both `measured` and told apart by `credit_source`.

Unproven by these fixtures: a stream read *while* a run is live (a growing file, a
`turn_start` with no `turn_end` yet), a model whose stream carries token counters
(the design says Kiro's token column is "—"), and the `~/.kiro/sessions/cli/`
store, which the adapter does not read at all.

## Reading them

`harness/sources/runtimes/kiro.py` is the adapter; its reading half is
`harness/sources/runtimes/_kiro_events.py`. `tests/test_adapter_kiro.py` pins the
span count per kind, the tool-error flag, the credits rule and the malformed-line
handling against these files, so a change to the format fails the test instead of
silently undercounting.
