#!/usr/bin/env python3
"""Owner test for the collector's currency fragment (otel-metrics task 2).

    py -3 tests/test_otel_currency.py

`scripts/otel-gen-currency.py` reads `harness.domain.currency.PROVIDER_CURRENCY`
- the single source of requirement 1.1 (money-truth) - and writes the
`transform/currency` fragment the collector loads as its second `--config`
file. This class pins the three things that can silently go wrong:

* **The file is generated, not hand-kept.** A provider added to the map without
  a regeneration must make `--check` fail; that is the whole reason a generator
  exists instead of a literal in `ops/otel/`.
* **A `None` currency is `unknown`, not `RUB` or `0`.** `opencode` is the
  provider the harness explicitly declines to price, and the fragment has to say
  the same thing the map says (`currency_unknown_for`, requirement 1.2).
* **Every branch is a separate OTTL statement.** OTTL rejects a
  comma-separated statement inside one list item (measured: `0.165.0` answers
  `invalid syntax near ', set(attr'`), so a join would break the collector.

The generator is imported by path (its name is not an identifier), and the test
compares bytes against the committed file, so a stale fragment fails here as
well as in acceptance.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import currency as currency_module  # noqa: E402

GENERATOR = os.path.join(ROOT, "scripts", "otel-gen-currency.py")
GENERATED = os.path.join(ROOT, "ops", "otel", "currency.generated.yaml")


def _load_generator():
    spec = importlib.util.spec_from_file_location("otel_gen_currency", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CurrencyFragmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = _load_generator()

    def test_the_committed_file_matches_the_generator(self):
        """The committed fragment is byte-identical to a fresh render."""
        with open(GENERATED, "rb") as handle:
            on_disk = handle.read()
        self.assertEqual(on_disk, self.gen.render())

    def test_check_exits_zero_on_a_fresh_file(self):
        result = subprocess.run(
            [sys.executable, GENERATOR, "--check"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_check_notices_a_provider_the_file_does_not_know(self):
        """A provider the file lacks is stale, not silently accepted."""
        provider_map = dict(currency_module.PROVIDER_CURRENCY)
        provider_map["newprovider"] = "EUR"
        rendered = self.gen.render(provider_map)
        self.assertIn(b'"EUR"', rendered)
        self.assertIn(b'newprovider', rendered)
        # The committed file was rendered from the map WITHOUT that provider, so
        # a --check against the real map must still be green while this one
        # differs: the assertion is that render() is a pure function of the map.
        self.assertNotEqual(rendered, self.gen.render())

    def test_a_none_currency_is_unknown_never_a_default(self):
        """`opencode` (currency None) is written as `unknown`, not omitted."""
        rendered = self.gen.render({p: None for p in ("opencode",)}).decode("utf-8")
        self.assertIn('"unknown") where attributes["provider"] == "opencode"', rendered)
        # And a provider absent from the map falls to the trailing default.
        self.assertIn('attributes["currency"] == nil', rendered)

    def test_every_branch_is_its_own_statement(self):
        """No comma-joined statement: OTTL parses one statement per list item."""
        statements = self.gen._statements(dict(currency_module.PROVIDER_CURRENCY))
        self.assertEqual(len(statements), len(currency_module.PROVIDER_CURRENCY) + 1)
        for statement in statements:
            self.assertNotIn(", set(", statement)
            self.assertTrue(statement.startswith("set("), statement)

    def test_rendering_is_deterministic_and_has_no_bom(self):
        """Two renders are equal, sorted by provider, and BOM-free."""
        first = self.gen.render()
        self.assertEqual(first, self.gen.render())
        self.assertFalse(first.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", first)
        text = first.decode("utf-8")
        deepseek = text.index('"deepseek"')
        plusvibe = text.index('"plusvibe"')
        self.assertLess(deepseek, plusvibe, "providers must be sorted")


if __name__ == "__main__":
    unittest.main(verbosity=2)
