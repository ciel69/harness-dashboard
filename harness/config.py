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

DEFAULT_STATE_DIR = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")
DEFAULT_EVALS = r"E:\my-projects\harness-lab\evals.jsonl"
EVAL_SCRIPT = r"E:\my-projects\harness-lab\run_eval.ps1"

# Where the owner's Grafana answers. The one spelling of it: `scripts/build.mjs`
# reads this assignment at build time and inlines the value into `dist/app.js`,
# so the static page and any Python caller cannot disagree about the address.
# Port 3300, not Grafana's default 3000: 3000 on this host belongs to an
# unrelated `nestjs-app` project, and a link to 3000 would reach that instead.
GRAFANA_BASE = os.environ.get("GRAFANA_BASE", "http://127.0.0.1:3300")

# The other two upstreams behind `/api/otel/*` (item 4 of the frontend spec): the
# page never talks to three ports itself, so the proxy needs all three addresses
# spelled once, here. Ports match `ops/otel/compose.yaml`: Prometheus 9090,
# Tempo 3200. `GRAFANA_BASE` above stays the one spelling of Grafana's address,
# and the proxy reads it rather than carrying a fourth copy.
PROMETHEUS_BASE = os.environ.get("PROMETHEUS_BASE", "http://127.0.0.1:9090")
TEMPO_BASE = os.environ.get("TEMPO_BASE", "http://127.0.0.1:3200")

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
