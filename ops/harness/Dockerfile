# The dashboard image for the harness VM: one stage builds the Vue bundle, one
# stage serves it.
#
#   docker build -f ops/harness/Dockerfile -t harness-dashboard:vm-check .
#
# The image is built here and not run here (the stack belongs to the owner).
# `python:3.14.3-slim` is the development machine's own `py -3 --version`
# (3.14.3), not `3.14-slim`: the runtime is the interpreter the owner measured.
# Node exists in the runtime only because `ccusage` is a node program
# (`harness/sources/external/ccusage.py` runs `ccusage session --json`); npm and
# the build toolchain stay in the builder.

# ---- builder: npm ci -> `dist/` ----------------------------------------------
FROM node:22-slim AS builder

# `npm run build` asks Python for `GRAFANA_BASE` (`scripts/grafana-base.mjs`;
# `py -3` on Windows, `PYTHON` everywhere else) and inlines the answer into
# `dist/app.js`. The image is built with an empty base: the shipped page asks
# `GET /api/otel/config` at runtime (`useGrafanaBase.ts`), and a baked-in
# `127.0.0.1:<port>` would be the host's loopback inside the VM - the one
# address that must not be in the bundle.
ENV PYTHON=python3 \
    HARNESS_GRAFANA_BASE=""

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# Dependencies first: a source edit must not invalidate `npm ci`.
COPY package.json package-lock.json ./
RUN npm ci

# Exactly what the build reads: the bundler script, the Vue tree, the JSON the
# client imports through `@ops`, and `harness/config.py` - the one place the
# Grafana address is written.
COPY scripts ./scripts
COPY harness ./harness
COPY web ./web
COPY ops/otel ./ops/otel

RUN npm run build

# The weight oracle, pinned. Installed under its own prefix so the runtime
# copies a self-contained directory (nested `node_modules`) and never needs npm.
RUN npm install --prefix /opt/ccusage --no-audit --no-fund ccusage@20.1.2

# ---- runtime: python + node + ccusage + only what `serve.py` serves ---------
FROM python:3.14.3-slim AS runtime

ARG HARNESS_UID=1000
ARG HARNESS_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1

# Python images carry no node, and the node binary needs libstdc++.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libstdc++6 \
 && rm -rf /var/lib/apt/lists/*

COPY --from=builder /usr/local/bin/node /usr/local/bin/node
COPY --from=builder /opt/ccusage /opt/ccusage
RUN ln -s /opt/ccusage/node_modules/ccusage/src/cli.js /usr/local/bin/ccusage

WORKDIR /app

# `serve.py` serves `index.html`, the bundle from `dist/`, and the three icons
# from `web/public/` (`STATIC_FILES` in `harness/app/cli.py`). Nothing else from
# the repository is read at runtime.
COPY harness ./harness
COPY serve.py index.html README.md ./
COPY --from=builder /build/dist ./dist
COPY web/public ./web/public

# The named volumes are initialised from these directories: created as root they
# stay `root:root`, the container runs as uid 1000 and the first `harness.db`
# is never written (R6.1, gate QB-05). The uid/gid come from the compose build
# args, so the image and `user:` in compose are one number.
RUN install -d -o "$HARNESS_UID" -g "$HARNESS_GID" /var/lib/harness /var/cache/harness

# `--no-run` is the default binding, and `--host 0.0.0.0` is what makes it
# reachable from the VM's host through the published port. The container's user
# is set by `user:` in compose, not baked here.
ENTRYPOINT ["python3", "serve.py"]
CMD ["--host", "0.0.0.0", "--port", "8787", "--no-run"]
