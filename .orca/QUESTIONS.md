# Questions for the coordinator — otel-metrics task 1 (otel-1)

Task: otel-metrics task 1 — Grafana stack (four services, validated, smoke-tested, queue-proven).
Brief: `harness-dashboard-otel-1 / brief-d-20261123063114164-28c1c4.txt`.
Everything below is a spec-level contradiction my brief forbids me to work around silently.
Green and committed; these two are the only blockers.

---

## 1. R6.2 queue: metrics are dropped when Prometheus is down (pinned exporter has no queue)

**Blocks:** acceptance #9 (`queue scenario`: 20 metrics + 20 spans survive `otelcol` restart and are
found within 120 s) and R6.2 / design D3.

**Measured (twice, reproducible, runId `0106c7a3a4aa47a3921d0fbaebf281c3`):**
- Spans: **20/20** found in Tempo after `docker compose restart otelcol` with Prometheus stopped — the
  `otlp/tempo` exporter's `sending_queue: { storage: file_storage }` persists. ✅
- Metrics: **0/20** in Prometheus. Collector log:
  `internal/queue_sender.go:57 Exporting failed. Dropping data. ... "otelcol.component.id":"prometheusremotewrite" ...
   "error":"Post http://prometheus:9090/api/v1/write: ... Client.Timeout exceeded" ... "dropped_items": 20`
- Root cause: on the pinned **`otelcol-contrib 0.165.0`** the `prometheusremotewrite` exporter **has no
  `sending_queue` key** (`validate` rejects it: `'prometheusremotewriteexporter.Config' has invalid keys:
  sending_queue`). The spec's own `otelcol.yaml` snippet (`design.md` §`otelcol.yaml`) shows
  `sending_queue: { storage: file_storage }` on `prometheusremotewrite` — that snippet is invalid on the
  version the same spec pins. So the metric path is fire-and-forget: while Prometheus is down every point
  is dropped.

**Why it blocks.** The spec cannot both pin 0.165.0 and require a persistent metric queue via
`prometheusremotewrite.sending_queue`; and per the project rule a spec number that cannot be met is a
stop-point, not a bypass.

**Recommended answer (pick one):**
- **(A, recommended) Accept the metric-loss window, narrow R6.2 to traces.** Record that metrics hold no
  queue on this pinned stack; the queue scenario proves 20/20 spans only. Requires editing R6.2 / the
  brief's #9 wording to "spans 20/20; metrics are fire-and-forget and may be lost while Prometheus is
  down". No code change; the current `ops/` files already reflect reality.
- **(B) Give metrics a persistent queue on a queue-capable path.** E.g. point `prometheusremotewrite`
  through the second `otlphttp` exporter, or switch the metric exporter to `otlphttp` to a Prometheus OTLP
  receiver with `sending_queue: { storage: file_storage }`. Small config change, but it changes D3's named
  exporter (`prometheusremotewrite`) and must be re-gated.
- **(C) Pin an older collector tag where PRW still had `sending_queue`.** Changes the pinned version in
  R1.6/D3; must be re-validated and re-gated.

I have not chosen among these — it changes the spec contract. No workaround was applied.

---

## 2. AC #11 "`rg -i langfuse ops/` empty" contradicts the mandated D9 redaction regex

**Blocks:** acceptance #11 (`rg -n -i -e langfuse -e clickstack ops/` must be empty and non-vacuous).

**Measured:**
```
PS> rg -n -i -e langfuse -e clickstack ops/
ops/otel/otelcol.yaml:23: ... 'delete_matching_keys(attributes, "(?i)^(...|langfuse\.observation\.(input|output))$")'
ops/otel/otelcol.yaml:26: ... 'delete_matching_keys(attributes, "(?i)^(...|langfuse\.observation\.(input|output))$")'
```
`clickstack` is absent everywhere; only `langfuse` appears, and only because the D9 redaction pattern
that task 1's own scope mandates (`transform/redact`, «три уровня», taken verbatim from `design.md`)
includes `langfuse\.observation\.(input|output)` as a key to strip defensively.

**Why it blocks.** The same task requires the redaction regex (which names `langfuse`) *and* a grep that
must find no `langfuse` anywhere under `ops/`. The two acceptance lines are mutually exclusive on the
current file.

**Recommended answer (pick one):**
- **(A, recommended) Drop the two `langfuse\…` alternatives from the redact regex.** Langfuse is a deferred
  option (D3b) no exporter emits today, so stripping its keys is speculative; removing them makes #11
  green and loses nothing real. The regex keeps every other redaction key. Requires a one-line spec tweak
  to D9's pattern so the code and the gate agree.
- **(B) Keep the regex and add an explicit carve-out to #11:** the search is allowed to match the
  redaction line in `otelcol.yaml`, everything else must be clean. This keeps the defensive pattern but
  weakens the gate wording.

I have **not** edited the regex yet — it is a spec-level contract (D9), not mine to change unilaterally.

---

## Note (not blocking): two smaller mismatches, handled and documented

- `prometheus_tsdb_storage_blocks_bytes` needs Prometheus to scrape itself; added a `prometheus ->
  localhost:9090` scrape job (a metrics surface, in scope for R6.4/#10). Value is `0` on a fresh TSDB
  (no compacted blocks yet) — recorded in `docs/otel-stack.md` «Объёмы».
- R1.1/#6 name `otelcol_receiver_accepted_spans_total`; on 0.165.0 the series is
  `otelcol_receiver_accepted_spans` (no `_total`). `increase(...[15m]) = 1.03 > 0` proven on the real name;
  documented in `docs/otel-stack.md`.
- Acceptance #5 asks for a **Windows reboot** verification; I cannot reboot this headless host, but
  autostart is configured (Docker Desktop `AutoStart=true` in `settings-store.json` + `HKLM` Run key +
  `restart: unless-stopped`) and `Test-NetConnection 127.0.0.1 -Port 4318` is `True` now. The post-reboot
  check needs a human or a scheduled reboot.
- Docker Desktop's engine dropped twice mid-session (~15 min apart) and restarted on its own; all four
  containers came back via `restart: unless-stopped`. Environment instability, not our config.
