#!/usr/bin/env python3
"""Owner test for the lane-key split (proxy-budgets task 8).

    uv run --with pytest --with pyyaml python -m pytest tests/test_lane_keys.py -q

On 2026-12-01 the live routing switch took every paid agent offline: `litellm-run.ps1`
loaded the LiteLLM *virtual* lane key into `LITELLM_DEEP_KEY` / `LITELLM_FLASH_KEY` /
`LITELLM_BOTS_KEY`, and `litellm.config.yaml` sends those same variables **upstream** as
the provider credential, so PlusVibe refused the first paid call while the proxy still
answered `healthy:true`. Two different secrets had been glued under one variable name.

This file pins the invariant that keeps them apart, offline and without a proxy:

* `LITELLM_DEEP_KEY` and `LITELLM_FLASH_KEY` are loaded from `secrets/plusvibe.key`,
  `LITELLM_BOTS_KEY` from `secrets/deepseek.key`; no `LITELLM_*_KEY` is ever loaded from a
  `secrets/litellm-<lane>.key`, and those file names do not appear in the launcher at all;
* every lane of `litellm.config.yaml` reads its provider key from `os.environ/LITELLM_<LANE>_KEY`;
* the client decides by the virtual key: each `litellm-<lane>` provider in `opencode.jsonc`
  reads its own `secrets/litellm-<lane>.key`, never a provider key file.

The live half - the five proofs - is the committed artefact
`.opencode/specs/proxy-budgets/lane-key-proof.md`; a unit test cannot call a proxy, so it
does not pretend to. The offline idempotency of `--reissue-keys` is already owned by
`tests/test_litellm_budget_sync.py` and is deliberately not repeated here.

Stdlib only; PyYAML reads the proxy config.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()
LIVE_SCRIPTS = HOME / ".config" / "opencode" / "scripts"
LIVE_SECRETS = HOME / ".config" / "opencode" / "secrets"
LIVE_CONFIG = HOME / ".config" / "opencode" / "opencode.jsonc"

# Repo copies are what the gate reads; the live file is preferred when it is on the machine.
LAUNCHER_COPY = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-litellm-run.ps1"
CONFIG_COPY = ROOT / ".opencode" / "specs" / "proxy-budgets" / "litellm.config.yaml"
PROOF = ROOT / ".opencode" / "specs" / "proxy-budgets" / "lane-key-proof.md"

LANES = ("deep", "flash", "bots")
LANE_BUDGETS = ("pv-deep", "pv-flash", "bots")
VIRTUAL_KEY_FILES = {"litellm-%s.key" % lane for lane in LANES}

# The one mapping the incident broke: lane budget -> the provider-key variable the proxy sends upstream.
LANE_VARIABLE = {
    "pv-deep": "LITELLM_DEEP_KEY",
    "pv-flash": "LITELLM_FLASH_KEY",
    "bots": "LITELLM_BOTS_KEY",
}
VARIABLE_FILE = {
    "LITELLM_DEEP_KEY": "plusvibe.key",
    "LITELLM_FLASH_KEY": "plusvibe.key",
    "LITELLM_BOTS_KEY": "deepseek.key",
    "LITELLM_MASTER_KEY": "litellm-master.key",
}


def first_existing(*candidates):
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def launch_keys(text):
    """`$KeyFiles` as {variable: file}, parsed from the launcher itself."""
    block = re.search(r"\$KeyFiles\s*=\s*\[ordered\]@\{(.*?)\}", text, re.S)
    if not block:
        raise AssertionError("litellm-run.ps1 has no $KeyFiles block")
    pairs = re.findall(r"'([A-Z0-9_]+)'\s*=\s*'([^']+)'", block.group(1))
    if not pairs:
        raise AssertionError("the $KeyFiles block names no variable")
    return dict(pairs)


def jsonc_load(path):
    """A JSONC document as JSON: `//` comments outside strings and trailing commas removed."""
    raw = path.read_text(encoding="utf-8")
    out = []
    in_string = False
    escaped = False
    index = 0
    while index < len(raw):
        char = raw[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if char == "/" and raw[index + 1 : index + 2] == "/":
            while index < len(raw) and raw[index] != "\n":
                index += 1
            out.append("\n")
            continue
        out.append(char)
        index += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


class LauncherSecretTests(unittest.TestCase):
    """The proxy's environment carries provider keys, never virtual ones."""

    @classmethod
    def setUpClass(cls):
        cls.path = first_existing(LIVE_SCRIPTS / "litellm-run.ps1", LAUNCHER_COPY)
        if cls.path is None:
            raise unittest.SkipTest("no litellm-run.ps1 and no review copy in the repository")
        cls.text = cls.path.read_text(encoding="utf-8")
        cls.keys = launch_keys(cls.text)

    def test_the_provider_variables_come_from_provider_files(self):
        for variable, file_name in VARIABLE_FILE.items():
            with self.subTest(variable=variable):
                self.assertEqual(self.keys.get(variable), file_name)

    def test_the_bots_lane_reads_the_deepseek_provider_key(self):
        self.assertEqual(self.keys["LITELLM_BOTS_KEY"], "deepseek.key")
        self.assertNotEqual(self.keys["LITELLM_BOTS_KEY"], self.keys["LITELLM_DEEP_KEY"])

    def test_no_provider_variable_is_loaded_from_a_virtual_key_file(self):
        for variable, file_name in self.keys.items():
            with self.subTest(variable=variable):
                self.assertNotIn(file_name, VIRTUAL_KEY_FILES)

    def test_the_launcher_does_not_name_a_virtual_key_file_at_all(self):
        for file_name in VIRTUAL_KEY_FILES:
            with self.subTest(file=file_name):
                self.assertNotIn(file_name, self.text)


class ProxyConfigSecretTests(unittest.TestCase):
    """Each lane's `api_key` reads the provider variable, not a client key."""

    @classmethod
    def setUpClass(cls):
        cls.path = first_existing(LIVE_SCRIPTS / "litellm.config.yaml", CONFIG_COPY)
        if cls.path is None:
            raise unittest.SkipTest("no litellm.config.yaml and no review copy in the repository")
        cls.config = yaml.safe_load(cls.path.read_text(encoding="utf-8"))

    def test_every_lane_reads_its_provider_key_from_the_environment(self):
        seen = set()
        for entry in self.config.get("model_list") or []:
            info = entry.get("model_info") or {}
            lane = info.get("lane")
            if lane not in LANE_VARIABLE:
                continue
            seen.add(lane)
            with self.subTest(model=entry.get("model_name")):
                self.assertEqual(
                    (entry.get("litellm_params") or {}).get("api_key"),
                    "os.environ/" + LANE_VARIABLE[lane],
                )
        self.assertEqual(seen, set(LANE_VARIABLE), "a lane has no model entry")

    def test_no_model_entry_reads_a_client_key_file(self):
        for entry in self.config.get("model_list") or []:
            value = str((entry.get("litellm_params") or {}).get("api_key") or "")
            with self.subTest(model=entry.get("model_name")):
                self.assertNotIn("litellm-", value)
                self.assertNotIn(".key}", value)


@unittest.skipUnless(LIVE_CONFIG.exists(), "opencode.jsonc lives outside this repository")
class ClientKeyTests(unittest.TestCase):
    """The client side is the only reader of the virtual key files."""

    @classmethod
    def setUpClass(cls):
        doc = jsonc_load(LIVE_CONFIG)
        cls.providers = dict(doc.get("provider") or {})
        cls.providers.update(doc.get("providers") or {})

    def test_each_lane_provider_reads_its_own_virtual_key_file(self):
        for lane in LANES:
            entry = self.providers.get("litellm-%s" % lane)
            self.assertIsNotNone(entry, "provider litellm-%s is missing" % lane)
            options = entry.get("options") or entry.get("settings") or {}
            with self.subTest(lane=lane):
                self.assertEqual(
                    options.get("apiKey"),
                    "{file:~/.config/opencode/secrets/litellm-%s.key}" % lane,
                )

    def test_a_lane_provider_never_reads_a_provider_key_file(self):
        for lane in LANES:
            entry = self.providers["litellm-%s" % lane]
            options = entry.get("options") or entry.get("settings") or {}
            with self.subTest(lane=lane):
                for name in ("plusvibe.key", "deepseek.key", "litellm-master.key"):
                    self.assertNotIn(name, str(options.get("apiKey")))


class SecretLeakTests(unittest.TestCase):
    """The proof artefact may quote an alias and a status, never a key value."""

    def test_the_repository_holds_no_key_file(self):
        # Secrets live under ~/.config/opencode/secrets; a .key inside the checkout would be committed.
        secrets = ROOT / "secrets"
        found = list(secrets.rglob("*.key")) if secrets.is_dir() else []
        self.assertEqual(found, [], "a key file lives inside the repository")

    @unittest.skipUnless(LIVE_SECRETS.is_dir(), "the secrets directory is not on this machine")
    def test_the_proof_quotes_no_key_value(self):
        if not PROOF.exists():
            self.skipTest("lane-key-proof.md is written by the live run")
        proof = PROOF.read_text(encoding="utf-8")
        for name in ("plusvibe.key", "deepseek.key") + tuple("litellm-%s.key" % lane for lane in LANES):
            path = LIVE_SECRETS / name
            if not path.exists():
                continue
            value = path.read_text(encoding="utf-8").strip()
            if not value:
                continue
            with self.subTest(file=name):
                self.assertNotIn(value, proof)


if __name__ == "__main__":
    unittest.main(verbosity=2)
