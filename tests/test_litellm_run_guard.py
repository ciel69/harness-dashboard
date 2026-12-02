#!/usr/bin/env python3
"""Owner test for the `LITELLM_DATABASE_URL` guard in `litellm-run.ps1`.

    py -3 -m pytest tests/test_litellm_run_guard.py -q

The live launcher is `~/.config/opencode/scripts/litellm-run.ps1`; the review copy
`.opencode/specs/proxy-budgets/producer-litellm-run.ps1` is committed byte-identical to it
(`Get-FileHash` in the task report), so the copy is what this test drives.

The behaviour pinned here is the negative acceptance of harness-compose task 3. Measured
2026-12-02: with `LITELLM_DATABASE_URL` removed, `start` printed a green JSON built from a
proxy somebody else had started, and `state/litellm.log` carried no line naming the missing
variable - a silent success in front of the whole budget store. So: exit 1, `healthy:false`,
the variable *name* in `state/litellm.log`, and no pid file.

The script resolves every path from `$env:USERPROFILE`, so the test points that at a temp
home and never touches the real `state/` or `secrets/`. With the home redirected, the config
path is empty too, so even a regressed guard could not launch a proxy on port 4000.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-litellm-run.ps1"


class LitellmRunGuardTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="litellm-run-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.state = self.home / ".config" / "opencode" / "state"

    def start(self, database_url: str | None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["USERPROFILE"] = str(self.home)
        env.pop("LITELLM_DATABASE_URL", None)
        if database_url is not None:
            env["LITELLM_DATABASE_URL"] = database_url
        command = [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(SCRIPT), "start",
        ]
        return subprocess.run(command, capture_output=True, text=True, env=env,
                              encoding="utf-8", errors="replace", timeout=120)

    def assert_refused(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('"healthy":false', result.stdout.replace(" ", ""),
                      "a refusal must never report healthy:true")
        self.assertIn("LITELLM_DATABASE_URL", result.stdout)
        log = self.state / "litellm.log"
        self.assertTrue(log.exists(), "the refusal reason belongs in state/litellm.log")
        self.assertIn("LITELLM_DATABASE_URL", log.read_text(encoding="utf-8"))
        self.assertFalse((self.state / "litellm.pid").exists(),
                         "a refused start must not record a pid")

    def test_unset_variable_refuses_and_names_it_in_the_log(self):
        self.assert_refused(self.start(None))

    def test_blank_variable_is_the_same_state_as_unset(self):
        # PowerShell 5.1 deletes a variable on an empty assignment, so "empty" reaches the
        # script as "unset"; whitespace is the one blank form an environment block can carry.
        self.assert_refused(self.start("   "))


if __name__ == "__main__":
    unittest.main()
