# Gate record - `hvm-t11` (routine, overridden)

- **Task:** `harness-in-vm` task 11 - VM scripts: provisioning, the two timers, the egress probe.
- **Head at close:** `7c8c2ac44a61` (base `782a80b`). Merged as `6efe19c`.
- **Routine gate:** `NEEDS DEEP REVIEW` twice (units, a generated secret, group membership).
- **Deep:** no verdict obtainable - the `litellm-deep` lane is over its daily budget
  (1.4549 against 1.4450) and Kiro is retired as a gate runtime.
- **Verdict on record: APPROVED by conductor override**, under the standing order.

## The blocker the conductor found (and the gate's own question)

The gate asked whether the stack unit can see the ingest token. It could not: `compose.yaml`
requires `HARNESS_INGEST_TOKEN` through the `:?` form, while `harness-stack.service` ran
`docker compose up -d` as `User=ops` with **no** `EnvironmentFile` - the unit would have died on
its first start and R11.3's recovery path would never have worked. Fixed in `7c8c2ac`:
`EnvironmentFile=/etc/harness/ingest.env` (line 18). systemd reads that file as root before it drops
to `User=ops`, so no permission was loosened.

## Remaining answers to the deep-scope questions

- The secret is generated once in `provision.sh` (`openssl rand -hex 32`), `/etc/harness` is
  `0750 root:orca`, `ingest.env` is `0640 root:orca`, and the value is never printed.
- `orca` is not in the `docker` group; `ops` is - with the self-check `sudo -u orca docker ps`
  returning non-zero, which is the point of the split.
- The presence timer carries its own `EnvironmentFile` and `User=orca`.

## Host limitation worth recording

Plain `bash` on this machine is a broken WSL relay (`execvpe(/bin/bash) failed`); every shell check
was run with `C:\Program Files\Git\bin\bash.exe`: `bash -n` clean on both scripts, and the egress
probe prints exactly four well-formed lines (two hosts unresolved behind the owner's DNS, two
resolved). The five VM-only `systemctl`/`docker` checks cannot run here and the worker reported
them as "not verified in VM" - the honest answer.
