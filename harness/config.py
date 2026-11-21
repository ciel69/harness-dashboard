"""Configuration surface: where the harness state and the lab outputs live.

The file names are owned by the sources that open them, so this module is the
one place a caller looks for "which directory, which file":

* `DEFAULT_STATE_DIR` is the real state directory, and `DEFAULT_EVALS` /
  `EVAL_SCRIPT` point at the harness lab;
* `PRICING_FILE`, `LEDGER_FILE`, `RULES_FILE`, `REVIEWS_DIR`, `OVERHEAD_FILE`,
  `ORCA_FILE`, `ACCOUNT_FILE` and `DB_FILE` are the names of the files inside
  it, re-exported from `harness/sources/` so a reader never spells one twice.

Until W4 the carrier still reads `DEFAULT_EVALS`, `DEFAULT_STATE_DIR` and
`PRICING_FILE` from here, which is why the names and the values are exactly
what they were when they lived in `serve.py`.
"""
import os

# The carrier and this module import each other until W5 removes the carrier
# (`_legacy/serve_core.py` cannot be imported from here at module level: it
# reads `DEFAULT_STATE_DIR` back). The names below therefore stay defined here,
# and the carrier re-exports these very values.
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
