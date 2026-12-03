# Gate record - `hvm-t6` (routine)

- **Task:** `harness-in-vm` task 6 - the `harness` image.
- **Head:** `f6dbad49a5b7` (base `feature/harness-in-vm` `7ead14f`). Merged as `0a2e02d`.
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`), 03.12.2026. **Verdict: `APPROVED`.**

## Conductor's own checks

- Image built and present: `docker image inspect harness-dashboard:vm-check` -> id `5b209aabf907`,
  371 MB, `Entrypoint [python3 serve.py]`, `Cmd [--host 0.0.0.0 --port 8787 --no-run]`,
  `PYTHONDONTWRITEBYTECODE=1`, python 3.14.3.
- Dockerfile: two stages (`node:22-slim` builder with `npm ci` + `npm run build`;
  `python:3.14.3-slim` runtime), `ARG HARNESS_UID/GID=1000` and
  `RUN install -d -o "" -g "" /var/lib/harness /var/cache/harness`
  (line 80 - the QB-05 requirement), `ccusage@20.1.2` in the runtime with `node` symlinked.
- `styles.css` is **not** copied because this repository has no root `styles.css`: the build emits
  `dist/app.css` and static assets live under `web/public`. The spec's copy list was stale.

## Deviations recorded

- The task's `docker run --rm` negative checks cannot run: the owner's Docker rule forbids
  `docker run`. They were replaced by `docker build` exit 0 + `docker image inspect`; the uid
  1000 ownership of the two volume directories is proven by construction (`install -d` runs in the
  build, which exited 0), not by a container.
- `docker save` + `tar -tf` lists layer blobs, not the image filesystem, so it cannot prove file
  absence - that check is not claimed.
