#!/usr/bin/env python3
"""harness-db.py - the entry point kept for the orchestrator hooks.

The writer itself lives in `harness/journal_writer/` (see its `__init__` for the
module map). This script is on the exact path `orca-orch.ps1` and the hooks call,
so it adds the repository root to `sys.path`, hands the command line to the
package and returns its exit code unchanged: 0 written, 2 bad arguments, 3 the
database is unavailable.

Commands (unchanged):

    harness-db.py init
    harness-db.py task       --key K [--repo --task --spec --task-num --base --base-commit
                                      --branch --parent --status --created-at --closed-at
                                      --merged-at --merge-head --last-commit-at --last-commit-sha]
    harness-db.py dispatch   --id D --task K [--role --agent --runtime --model --brief
                                      --started-at --finished-at --exit-code --status
                                      --credits --cost-rub]
    harness-db.py gate       --id G --task K --kind routine|deep [--model --verdict
                                      --started-at --finished-at --credits]
    harness-db.py spec-item  --repo R --spec S --num N --marker " "|"~"|"x"
    harness-db.py session    --runtime R --session-id S --origin O --capability C [--dispatch-id
                              --task-key --repo --spec --agent --role --models-json --provider
                              --purpose --attribution-json --started-at --ended-at
                              --last-event-at --turns --tool-calls --tool-errors --tokens-in
                              --tokens-out --cache-read --cache-write --reasoning-tokens
                              --cost-rub --cost-kind --credits --credit-kind
                              --parent-session-id --join-kind --join-confidence --liveness
                              --attrs-json]
    harness-db.py span       --span-id K --session-id S --kind session|turn|tool|interaction
                              --capability C [--dispatch-id --task-key --repo --spec --runtime
                              --agent --model --ordinal --parent-span-id --started-at --ended-at
                              --duration-ms --status --error-class --finish-reason --tokens-in
                              --tokens-out --cache-read --cache-write --reasoning-tokens
                              --cost-rub --credits --ttft-ms --ttft-kind --tool-name
                              --tool-call-id --tool-ok --source-path --source-offset
                              --join-kind --join-confidence --attrs-json]
    harness-db.py judgement  --id J [--session-id --span-id --judge-model --rubric
                              --rubric-version --score --verdict --rationale --cost-rub
                              --evidence-path --created-at]
    harness-db.py telemetry-meta --key K --value V
    harness-db.py event      --kind K [--task KEY] [--payload-json JSON | --payload-file PATH]
    harness-db.py backfill   --ledger PATH --overhead PATH --state PATH
    harness-db.py query      --sql SQL | --name tasks-active|dispatching|gates-recent
    harness-db.py <command>  [--db PATH] [--dry-run]

Every writing command prints one line of JSON {"ok": true, "table": ..., "key": ...};
`--dry-run` prints {"ok": true, "dryRun": true, ...} and writes nothing at all.
"""
import os
import sys

# A hook starts this script from anywhere, so the repository root goes first: the
# package it imports lives one level up.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.journal_writer import main

if __name__ == "__main__":
    sys.exit(main())
