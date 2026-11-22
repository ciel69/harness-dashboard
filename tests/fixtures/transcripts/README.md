# Transcript samples: what a `claude` and a `codex` session looks like on disk

`docs/telemetry-plane.md` section 1.2 names the two stores the deferred adapters
will read, and task 4 of `.opencode/specs/telemetry-plane/tasks.md` asks for a
sample of each so the test harness has something to read *before* the parser
exists. The samples here are the point at which adding one runtime stops being a
rework of the tests and becomes one file.

## Shape

`claude/session-*.jsonl` is Claude Code's session file: one JSON object per line
in `~/.claude/projects/<project>/<session>.jsonl`, with the record `type` on the
top level (`user`, `assistant`, `system`, `api-request`, `tools-used`, `mode`,
`ai-title`). Tokens live in `assistant.message.usage`
(`input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`,
`output_tokens`, `output_tokens_details.thinking_tokens`), the model in
`assistant.message.model` and `api-request.params.model`, a tool call in an
`assistant` `content[]` block of `type: "tool_use"` and its result in the next
`user` record's `content[]` block of `type: "tool_result"`.
`system/turn_duration` and `system/stop_hook_summary` close a turn.

`codex/session-*.jsonl` is Codex's rollout transcript: one JSON object per line,
each a `{timestamp, ordinal, type, payload}` envelope where `type` is
`session_meta`, `turn_context`, `response_item` or `event_msg` and the record
itself is in `payload`. Token counters are `event_msg/token_count`
`…info.last_token_usage.{input_tokens, cached_input_tokens,
cache_write_input_tokens, output_tokens, reasoning_output_tokens}`; a tool call is
`response_item` `custom_tool_call` (`name`, `call_id`, `input`) and its result
`custom_tool_call_output` (`call_id`, `output`); `event_msg/task_complete` carries
`duration_ms` and `time_to_first_token_ms`.

## How they were truncated

They are not invented: each file started as a real transcript read on this
machine (a Claude Code session under `~/.claude/projects/` and a Codex rollout
under `~/.codex/sessions/`) and was cut down to the handful of records an adapter
needs - one prompt, one turn, one tool call with its result, the token counter
and the turn boundary. Codex rollouts ship as `rollout-*.jsonl.zst`; the sample is
the decompressed text (Python 3.14 reads zstd with `compression.zstd`, so nothing
is lost by committing plain JSONL). Identifiers, timestamps, session titles and
prompt text are rewritten to neutral values; record shapes, key names and nesting
are kept exactly as the tools write them.

## Reading them

`harness/sources/runtimes/reader.py` (`load_records`) turns a directory of these
files into the list of raw records, and both stubs expose it as `records(dir)`.
A missing directory is `[]`, not an exception - an unavailable runtime is a
normal answer. `tests/test_adapter_contract.py` pins the record count and the
shape fields above, so a change to the format fails the test instead of the
future adapter.
