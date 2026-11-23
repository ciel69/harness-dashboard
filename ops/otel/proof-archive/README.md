# proof-archive

The copies scripts/otel_gates.py --check-proof hashes (WARN archive-stale). The archive keeps the spool (harness-spans.jsonl) as it was when the proof was taken; the live spool keeps growing, so the copy is the only stable thing to hash. One file per date, <date>/harness-spans.jsonl, plus a proof.txt with the run's own output. Nothing here is read by the stack.

