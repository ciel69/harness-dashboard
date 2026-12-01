#!/usr/bin/env python3
"""Owner test for the proxy providers in `opencode.jsonc` (proxy-budgets task 6).

    uv run --with pytest --with pyyaml python -m pytest tests/test_providers_config.py -q

Requirement 4.2/4.6 pins the global config, which lives outside this repository at
`~/.config/opencode/opencode.jsonc`; the test reads it as OpenCode's parser does (the `//` comments
and trailing commas of a JSONC document are stripped the same way `scripts/config-check.js` strips
them), so a document that loads here is one OpenCode accepts. It is skipped, not failed, on a
machine that has no such file.

What is pinned:

* the three proxy providers exist, each with its own virtual-key file and the loopback base URL;
* `modelRouting.paid` is `"proxy"` - the switch `orca-orch.ps1 route` reads too;
* no `model` / `*_model` line names `plusvibe/*` or `deepseek/*` any more, and `opencode-go/*`
  is still where it was: the subscription is not rerouted, and `plusvibe` stays declared;
* every model line that names a proxy provider names a model that provider actually declares, so
  a typo cannot ship as an agent that resolves to nothing.

The `deepseek` provider is not asserted here: it is not declared in this file at all - OpenCode
builds it from `opencode auth`, and nothing was removed from it. What matters for Requirement 4.6
is that no model line references it any more, which is the check above.

The other half of the same contract - that the route table in `orca-orch.ps1` agrees with these
pairs - is `tests/test_routing.py`.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

HOME = Path.home()
CONFIG = HOME / ".config" / "opencode" / "opencode.jsonc"
SECRETS = HOME / ".config" / "opencode" / "secrets"

LANES = ("deep", "flash", "bots")
PROXY_BASE_URL = "http://127.0.0.1:4000/v1"
PAID_PREFIXES = ("plusvibe/", "deepseek/")

# The models each lane must carry: a model line without a declaration resolves to nothing.
LANE_MODELS = {
    "deep": {"claude-sonnet-5.5", "claude-opus-5.5", "google/gemini-4-carbon"},
    "flash": {"deepseek-v4.1-flash-1017"},
    "bots": {"deepseek-flash"},
}


def jsonc_load(path):
    """The config as a document: `//` comments outside strings and trailing commas stripped."""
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
        if char == "/" and raw[index + 1:index + 2] == "/":
            while index < len(raw) and raw[index] != "\n":
                index += 1
            out.append("\n")
            continue
        out.append(char)
        index += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def providers_of(doc):
    """Both spellings of the provider map, merged: the config uses each for its own block."""
    merged = dict(doc.get("provider") or {})
    merged.update(doc.get("providers") or {})
    return merged


def options_of(entry):
    """Where a provider keeps its transport settings, whichever spelling it was declared in."""
    return entry.get("options") or entry.get("settings") or {}


def model_lines(doc):
    """Every `model` / `*_model` value with the path it sits at, whatever the nesting."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and (key == "model" or key.endswith("_model")):
                    found.append((path + "." + key, value))
                else:
                    walk(value, path + "." + key)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, "%s[%d]" % (path, index))

    walk(doc, "")
    return found


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class ProxyProviderTests(unittest.TestCase):
    """R4.2: three providers, three keys, one loopback proxy."""

    @classmethod
    def setUpClass(cls):
        cls.doc = jsonc_load(CONFIG)
        cls.providers = providers_of(cls.doc)

    def test_the_three_lanes_are_declared(self):
        for lane in LANES:
            with self.subTest(lane=lane):
                self.assertIn("litellm-%s" % lane, self.providers)

    def test_each_lane_has_its_own_key_file(self):
        keys = {}
        for lane in LANES:
            options = options_of(self.providers["litellm-%s" % lane])
            with self.subTest(lane=lane):
                self.assertEqual(
                    options.get("apiKey"),
                    "{file:~/.config/opencode/secrets/litellm-%s.key}" % lane,
                )
                keys[lane] = options.get("apiKey")

        self.assertEqual(len(set(keys.values())), len(LANES), "the lanes must not share a key")

    def test_each_lane_points_at_the_proxy(self):
        for lane in LANES:
            with self.subTest(lane=lane):
                entry = self.providers["litellm-%s" % lane]
                self.assertEqual(options_of(entry).get("baseURL"), PROXY_BASE_URL)
                self.assertEqual(entry.get("npm"), "@ai-sdk/openai-compatible")

    def test_each_lane_declares_the_models_it_is_routed(self):
        for lane in LANES:
            with self.subTest(lane=lane):
                declared = set((self.providers["litellm-%s" % lane].get("models") or {}).keys())
                self.assertEqual(declared, LANE_MODELS[lane])

    def test_the_key_files_exist(self):
        if not SECRETS.is_dir():
            self.skipTest("the secrets directory is not on this machine")
        for lane in LANES:
            with self.subTest(lane=lane):
                self.assertTrue((SECRETS / ("litellm-%s.key" % lane)).exists())


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class RoutingSwitchTests(unittest.TestCase):
    """R4.7: the switch the config shares with `orca-orch.ps1 route`."""

    def test_the_paid_switch_is_proxy(self):
        doc = jsonc_load(CONFIG)

        self.assertEqual((doc.get("modelRouting") or {}).get("paid"), "proxy")


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class ModelLineTests(unittest.TestCase):
    """R4.6: every paid model line names a proxy provider; the subscription stays direct."""

    @classmethod
    def setUpClass(cls):
        cls.doc = jsonc_load(CONFIG)
        cls.lines = model_lines(cls.doc)

    def test_no_model_line_names_a_paid_provider_directly(self):
        direct = [(path, value) for path, value in self.lines
                  if value.startswith(PAID_PREFIXES)]

        self.assertEqual(direct, [], "these lines still bill a provider directly")

    def test_the_subscription_is_still_direct(self):
        # The root model and every agent that is paid by the subscription keep `opencode-go/*`:
        # rerouting them would move a call that the daily budgets were never sized for.
        self.assertEqual(self.doc.get("model"), "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(self.doc.get("small_model"), "opencode-go/deepseek-v4.1-flash")
        subscription = [value for _path, value in self.lines if value.startswith("opencode-go/")]
        self.assertGreater(len(subscription), 0)

    def test_the_bot_agents_moved_to_the_bots_lane(self):
        # The built-in agent list is the `deepseek/deepseek-flash` group (AGENTS.md: bots only,
        # never development); every entry now has to name the proxy lane instead.
        agents = self.doc.get("agent") or {}

        self.assertGreater(len(agents), 0)
        for name, entry in agents.items():
            with self.subTest(agent=name):
                self.assertTrue(entry["model"].startswith("litellm-bots/"),
                                "%s still names %s" % (name, entry["model"]))

    def test_every_proxy_model_line_is_declared_by_its_provider(self):
        # A line naming a model the provider does not declare resolves to nothing at runtime.
        providers = providers_of(self.doc)
        for path, value in self.lines:
            if not value.startswith("litellm-"):
                continue
            provider, _, model = value.partition("/")
            with self.subTest(model=value, at=path):
                self.assertIn(provider, providers)
                self.assertIn(model, providers[provider].get("models") or {})


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class DeclaredProviderTests(unittest.TestCase):
    """R4.6: the providers that are no longer referenced are still declared, not deleted."""

    def test_plusvibe_stays_declared(self):
        entry = providers_of(jsonc_load(CONFIG)).get("plusvibe")

        self.assertIsNotNone(entry, "the plusvibe provider was removed instead of unreferenced")
        self.assertEqual(options_of(entry).get("baseURL"), "https://plusvibeapi.ru/v1")
        self.assertGreater(len(entry.get("models") or {}), 0)


if __name__ == "__main__":
    unittest.main()
