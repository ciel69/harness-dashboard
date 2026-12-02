#!/usr/bin/env python3
"""Owner test for `scripts/harness-env.ps1`.

    py -3 -m pytest tests/test_harness_env.py -q

`scripts/harness-env.ps1` is the only writer of `ops/harness/.env`, the single file the
`litellm` container reads its provider keys from and Compose interpolates
`${LITELLM_CONFIG_DIR:?}` out of. Two failures here are expensive and silent, so the test
pins them:

* exactly nine variables, the names the design fixes, and the three provider keys carrying
  the *provider* credentials read from `secrets/*` - on 2026-12-01 a virtual lane key went
  upstream and every paid call answered 401 while the proxy reported healthy;
* a missing or empty secret file refuses with exit 1 and leaves a previous `.env`
  byte-identical, because a half-written env file would start the proxy with a wrong key.

The script writes the file through the `.tmp` sibling (`New content -> .env.tmp -> .env`), so
both names have to be gitignored; the test asks `git check-ignore` rather than reading the rule
text, because the pattern can be rewritten without the coverage changing and vice versa.

The script derives the repository root from its own location, so the test drives the real
file copied into a temp tree and never touches the working copy's `ops/harness/.env`.
No test opens the real secrets directory.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "harness-env.ps1"

# The nine variables, in the order design.md lists them.
NAME_ORDER = [
    "LITELLM_DEEP_KEY",
    "LITELLM_FLASH_KEY",
    "LITELLM_BOTS_KEY",
    "LITELLM_MASTER_KEY",
    "LITELLM_DATABASE_URL",
    "LITELLM_CONFIG_DIR",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
]

PV_SENTINEL = "pv-sentinel-0001"
DS_SENTINEL = "ds-sentinel-0002"
MASTER_SENTINEL = "master-sentinel-0003"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class HarnessEnvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="harness-env-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # The script resolves the repository root from its own directory.
        self.scripts = self.tmp / "scripts"
        self.scripts.mkdir()
        self.script = self.scripts / SCRIPT.name
        shutil.copyfile(SCRIPT, self.script)
        self.env_path = self.tmp / "ops" / "harness" / ".env"
        self.secrets = self.tmp / "secrets"
        self.secrets.mkdir()

    def write_secret(self, name: str, value: str) -> None:
        # A trailing newline is what the editor leaves; the script must trim it.
        (self.secrets / name).write_text(value + "\n", encoding="utf-8")

    def write_all_secrets(self) -> None:
        self.write_secret("plusvibe.key", PV_SENTINEL)
        self.write_secret("deepseek.key", DS_SENTINEL)
        self.write_secret("litellm-master.key", MASTER_SENTINEL)

    def run_script(self, *extra: str) -> subprocess.CompletedProcess:
        command = [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(self.script), "-SecretsDir", str(self.secrets), *extra,
        ]
        return subprocess.run(command, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)

    def read_env(self) -> list[str]:
        text = self.env_path.read_text(encoding="utf-8")
        self.assertFalse(text.startswith("\ufeff"), ".env must be written without a BOM")
        return text.splitlines()

    def test_renders_nine_variables_and_never_prints_a_value(self):
        self.write_all_secrets()
        first = self.run_script()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)

        lines = self.read_env()
        self.assertEqual(len(lines), 9, lines)
        self.assertEqual([line.split("=", 1)[0] for line in lines], NAME_ORDER)
        values = dict(line.split("=", 1) for line in lines)
        self.assertEqual(values["LITELLM_DEEP_KEY"], PV_SENTINEL)
        self.assertEqual(values["LITELLM_FLASH_KEY"], PV_SENTINEL)
        self.assertEqual(values["LITELLM_BOTS_KEY"], DS_SENTINEL)
        self.assertEqual(values["LITELLM_MASTER_KEY"], MASTER_SENTINEL)
        self.assertEqual(values["LITELLM_DATABASE_URL"],
                         "postgresql://litellm:litellm@litellm-db:5432/litellm")
        config_dir = Path(os.environ["USERPROFILE"]) / ".config" / "opencode" / "scripts"
        self.assertEqual(values["LITELLM_CONFIG_DIR"], str(config_dir).replace("\\", "/"))
        self.assertEqual(values["POSTGRES_USER"], "litellm")
        self.assertEqual(values["POSTGRES_PASSWORD"], "litellm")
        self.assertEqual(values["POSTGRES_DB"], "litellm")

        # The report names variables and source files; a secret value never reaches stdout.
        for name in NAME_ORDER:
            self.assertIn(name, first.stdout)
        for secret in (PV_SENTINEL, DS_SENTINEL, MASTER_SENTINEL):
            self.assertNotIn(secret, first.stdout)
            self.assertNotIn(secret, first.stderr)

        # A second run is byte-identical: the file is regenerated, not appended to.
        before = digest(self.env_path)
        second = self.run_script()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(digest(self.env_path), before)

    def test_missing_or_empty_secret_refuses_and_keeps_the_previous_file(self):
        self.write_all_secrets()
        self.assertEqual(self.run_script().returncode, 0)
        before = digest(self.env_path)

        (self.secrets / "deepseek.key").unlink()
        self.write_secret("plusvibe.key", "   ")

        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(digest(self.env_path), before, "a refused run must not touch .env")
        self.assertIn("LITELLM_BOTS_KEY", result.stdout)
        self.assertIn("LITELLM_DEEP_KEY", result.stdout)
        self.assertIn("deepseek.key", result.stdout)
        self.assertNotIn(DS_SENTINEL, result.stdout)
        self.assertNotIn(PV_SENTINEL, result.stdout)

    def test_refuses_before_creating_a_file_when_nothing_is_readable(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse(self.env_path.exists(), "no partial .env may be created")

    def test_gitignore_covers_the_env_and_its_temp_sibling(self):
        # The script builds the content in `ops/harness/.env.tmp` and moves it into place,
        # so for a moment nine provider keys live under a name the ignore rules must cover
        # too: a commit in that window would ship them. `git check-ignore` is the authority.
        if shutil.which("git") is None:
            self.skipTest("git is not on PATH")
        for name in (".env", ".env.tmp"):
            result = subprocess.run(
                ["git", "check-ignore", "-v", f"ops/harness/{name}"],
                cwd=ROOT, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(result.returncode, 0,
                             f"ops/harness/{name} is not ignored: {result.stdout}{result.stderr}")
            self.assertIn(".gitignore", result.stdout,
                          f"ops/harness/{name} must be ignored by .gitignore: {result.stdout}")


if __name__ == "__main__":
    unittest.main()
