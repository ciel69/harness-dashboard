"""Configuration surface: where the harness state and the lab outputs live.

The file names are owned by the sources that open them, so this module is the
one place a caller looks for "which directory, which file":

* `DEFAULT_STATE_DIR` is the real state directory, and `DEFAULT_EVALS` /
  `EVAL_SCRIPT` point at the harness lab;
* `GRAFANA_BASE` is the stack's address, read once by `scripts/build.mjs` and
  inlined into the client bundle, so `src/` carries no copy of it;
* `PROMETHEUS_BASE` and `TEMPO_BASE` are the other two stack addresses, read by
  `handlers/otel.py` to answer `/api/otel/*` - the page reaches all three
  upstreams through that one prefix instead of three ports;
* `PRICING_FILE`, `LEDGER_FILE`, `RULES_FILE`, `REVIEWS_DIR`, `OVERHEAD_FILE`,
  `ORCA_FILE`, `ACCOUNT_FILE` and `DB_FILE` are the names of the files inside
  it, re-exported from `harness/sources/` so a reader never spells one twice;
* `resolve_paths` turns a state directory into the whole map at once, which is
  what the CLI and the server context take.

W5a moved `resolve_paths` here verbatim from the carrier: it reads the eight
names above and nothing else, so it belongs with them - and the CLI no longer
has to import the carrier just to find out where a file lives.
"""
import os

from harness.sources.account import ACCOUNT_FILE
from harness.sources.journal import DB_FILE
from harness.sources.ledger import LEDGER_FILE
from harness.sources.orca import ORCA_FILE
from harness.sources.overhead import OVERHEAD_FILE
from harness.sources.pricing import PRICING_FILE
from harness.sources.reviews import REVIEWS_DIR
from harness.sources.rules import RULES_FILE

# Both directories are the VM's concern, not the host's: the container mounts its
# own state dir and eval log, so the defaults are only what a bare host run uses.
DEFAULT_STATE_DIR = os.environ.get("HARNESS_STATE_DIR") or os.path.join(
    os.path.expanduser("~"), ".config", "opencode", "state")
# The lab lives outside the repository. The forward slashes keep the host default
# the same absolute path it always was while keeping the drive-letter-plus-
# backslash literal out of a file the VM image must not carry.
DEFAULT_EVALS = os.environ.get("HARNESS_EVALS") or "E:/my-projects/harness-lab/evals.jsonl"
EVAL_SCRIPT = os.environ.get("HARNESS_EVAL_SCRIPT") or "E:/my-projects/harness-lab/run_eval.ps1"

# One table for every port the stack answers on. `harness-in-vm` design.md,
# «Адреса и порты»: the container addresses are literals in `compose.yaml` and
# this table is the single source of the numbers; a `*_PORT` variable moves the
# address a caller builds here, never the published port.
STACK_PORTS = {"otlp_http": 4318, "otlp_grpc": 4317, "prometheus": 9090,
               "tempo": 3200, "grafana": 3300, "harness": 8787}
STACK_PORT_ENV = {"otlp_http": "OTLP_HTTP_PORT", "otlp_grpc": "OTLP_GRPC_PORT",
                  "prometheus": "PROMETHEUS_PORT", "tempo": "TEMPO_PORT",
                  "grafana": "GRAFANA_PORT", "harness": "HARNESS_PORT"}
STACK_HOST = os.environ.get("STACK_HOST", "127.0.0.1")


def stack_port(name):
    """The port of stack member `name`: its `*_PORT` variable, else the table.

    A variable that is set must be a number; anything else raises `ValueError`
    instead of silently falling back, because a typo in a port is exactly the
    kind of mistake a default would hide.
    """
    raw = os.environ.get(STACK_PORT_ENV[name])
    if raw is None:
        return STACK_PORTS[name]
    try:
        return int(raw)
    except ValueError:
        raise ValueError("%s=%r is not a port of %r"
                         % (STACK_PORT_ENV[name], raw, name)) from None


def stack_base(name):
    """`http://<STACK_HOST>:<port>` for stack member `name`, port from the table."""
    return "http://%s:%d" % (STACK_HOST, stack_port(name))


# The upstreams behind `/api/otel/*` (item 4 of the frontend spec): the page never
# talks to three ports itself, so the proxy needs all three addresses spelled
# once, here. Each `HARNESS_*_BASE` names the whole URL, for a container that
# reaches its neighbours by service name; unset, the table above builds it.
PROMETHEUS_BASE = os.environ.get("HARNESS_PROMETHEUS_BASE") or stack_base("prometheus")
TEMPO_BASE = os.environ.get("HARNESS_TEMPO_BASE") or stack_base("tempo")
COLLECTOR_BASE = os.environ.get("HARNESS_COLLECTOR_BASE") or stack_base("otlp_http")
# Where the owner's Grafana answers. The one spelling of it: `scripts/build.mjs`
# reads this assignment at build time and inlines the value into `dist/app.js`,
# so the static page and any Python caller cannot disagree about the address.
# Port 3300, not Grafana's default 3000: 3000 on this host belongs to an
# unrelated `nestjs-app` project, and a link to 3000 would reach that instead.
# Exactly one assignment (the `frontend-vue` condition), and `""` means `None`:
# Grafana is not shipped, and a page with no link is better than a dead one.
GRAFANA_BASE = (os.environ["HARNESS_GRAFANA_BASE"] or None) if "HARNESS_GRAFANA_BASE" in os.environ else stack_base("grafana")

# The repository root: `config.py` sits one level down, so this is the directory
# `serve.py` itself lives in. It is exactly what `dirname(abspath(__file__))`
# returned while the carrier was `serve.py`, and the carrier spelled it the same
# way from its own directory, so static files and fixtures resolved to one root
# either way. W5b removed the carrier and not one of them shifted.
BASE_DIR = os.path.dirname(os.path.abspath(os.path.dirname(__file__)))


def resolve_paths(state_dir, evals_path, pricing_path=None):
    """The path map one board run reads: the state dir and every file in it."""
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, LEDGER_FILE),
        "rules": os.path.join(state_dir, RULES_FILE),
        "reviews_dir": os.path.join(state_dir, REVIEWS_DIR),
        "evals": evals_path,
        # Overhead sits next to the ledger: the producer writes both in one run,
        # and the dispatches it already subtracted come from the same state dir.
        "overhead": os.path.join(state_dir, OVERHEAD_FILE),
        "orca": os.path.join(state_dir, ORCA_FILE),
        # The provider's own account line, rewritten every 15 minutes by the
        # sync wrapper. Read-only and optional: `summary.spend.provider` is null
        # until it exists, and nothing else in the board changes.
        "account": os.path.join(state_dir, ACCOUNT_FILE),
        # The price file is owner-authored and optional: without it the summary
        # says "missing" and prints no ruble estimate at all.
        "pricing": os.path.abspath(pricing_path) if pricing_path
        else os.path.join(state_dir, PRICING_FILE),
        # The orchestrator's journal. Read-only and optional: without it every
        # task row comes from the ledger snapshot, exactly as before.
        "db": os.path.join(state_dir, DB_FILE),
    }
