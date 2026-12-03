#!/usr/bin/env python3
"""Owner test for the stack address table in `harness/config.py` (harness-in-vm, task 1).

    py -3 tests/test_config_stack.py

The table is the single source of every client address (`design.md`, «Адреса и
порты»), so the cases are its decisions, one behaviour each: the documented
defaults; a `*_PORT` variable moving the address `stack_base` builds; a full
`HARNESS_*_BASE` URL beating that port; `HARNESS_GRAFANA_BASE=""` answering
`None` because Grafana is not shipped; the state/eval directories following
`HARNESS_STATE_DIR`/`HARNESS_EVALS`; the eval script following `HARNESS_EVAL_SCRIPT`;
and the one negative - a port variable that is not a number raises `ValueError`
instead of falling back to the table.
"""
import importlib
import os
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import harness.config as config  # noqa: E402

# Every variable the module reads at import; cleared per case so a case sees the
# table and nothing left over from the shell or an earlier case.
READ_AT_IMPORT = ("STACK_HOST", "OTLP_HTTP_PORT", "OTLP_GRPC_PORT", "PROMETHEUS_PORT",
                  "TEMPO_PORT", "GRAFANA_PORT", "HARNESS_PORT", "HARNESS_PROMETHEUS_BASE",
                  "HARNESS_TEMPO_BASE", "HARNESS_COLLECTOR_BASE", "HARNESS_GRAFANA_BASE",
                  "HARNESS_EVALS", "HARNESS_EVAL_SCRIPT", "HARNESS_STATE_DIR")


class ConfigCase(unittest.TestCase):
    @contextmanager
    def env(self, **values):
        """`harness.config` as a fresh interpreter would import it with `values` set."""
        clean = {name: value for name, value in os.environ.items()
                 if name not in READ_AT_IMPORT}
        clean.update(values)
        with mock.patch.dict(os.environ, clean, clear=True):
            self.addCleanup(importlib.reload, config)
            yield importlib.reload(config)


class StackTableTests(ConfigCase):
    def test_the_documented_defaults_are_the_table(self):
        with self.env() as config:
            self.assertEqual(set(config.STACK_PORTS), set(config.STACK_PORT_ENV))
            self.assertEqual(config.stack_base("prometheus"), "http://127.0.0.1:9090")
            self.assertEqual((config.PROMETHEUS_BASE, config.TEMPO_BASE),
                             ("http://127.0.0.1:9090", "http://127.0.0.1:3200"))
            self.assertEqual((config.COLLECTOR_BASE, config.GRAFANA_BASE),
                             ("http://127.0.0.1:4318", "http://127.0.0.1:3300"))

    def test_a_port_variable_moves_the_built_address(self):
        with self.env(PROMETHEUS_PORT="9191") as config:
            self.assertEqual(config.stack_port("prometheus"), 9191)
            self.assertEqual(config.stack_base("prometheus"), "http://127.0.0.1:9191")
            self.assertEqual(config.PROMETHEUS_BASE, "http://127.0.0.1:9191")

    def test_a_full_base_url_beats_the_port(self):
        with self.env(PROMETHEUS_PORT="9191",
                      HARNESS_PROMETHEUS_BASE="http://prometheus:9090") as config:
            self.assertEqual(config.PROMETHEUS_BASE, "http://prometheus:9090")
            self.assertEqual(config.stack_base("prometheus"), "http://127.0.0.1:9191")

    def test_an_empty_grafana_base_means_no_grafana(self):
        with self.env(HARNESS_GRAFANA_BASE="") as config:
            self.assertIsNone(config.GRAFANA_BASE)

    def test_the_state_and_evals_directories_read_their_variables(self):
        with self.env() as config:
            self.assertEqual(Path(config.DEFAULT_STATE_DIR).parts[-3:],
                             (".config", "opencode", "state"))
            self.assertEqual(Path(config.DEFAULT_EVALS).parts[-2:],
                             ("harness-lab", "evals.jsonl"))
        with self.env(HARNESS_STATE_DIR="/srv/state",
                      HARNESS_EVALS="/srv/evals.jsonl") as config:
            self.assertEqual((config.DEFAULT_STATE_DIR, config.DEFAULT_EVALS),
                             ("/srv/state", "/srv/evals.jsonl"))

    def test_the_eval_script_reads_its_variable(self):
        with self.env() as config:
            self.assertEqual(Path(config.EVAL_SCRIPT).parts[-2:],
                             ("harness-lab", "run_eval.ps1"))
        with self.env(HARNESS_EVAL_SCRIPT="/srv/lab/run_eval.ps1") as config:
            self.assertEqual(config.EVAL_SCRIPT, "/srv/lab/run_eval.ps1")

    def test_a_port_that_is_not_a_number_raises(self):
        with self.env(HARNESS_PROMETHEUS_BASE="http://prometheus:9090",
                      PROMETHEUS_PORT="abc") as config:
            with self.assertRaises(ValueError):
                config.stack_port("prometheus")
            with self.assertRaises(ValueError):
                config.stack_base("prometheus")


if __name__ == "__main__":
    unittest.main(verbosity=2)
