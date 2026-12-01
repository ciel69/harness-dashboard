#!/usr/bin/env python3
"""Owner test for the dispatch model route and the model -> lane table (proxy-budgets task 6).

    uv run --with pytest --with pyyaml python -m pytest tests/test_routing.py -q

Two things are pinned here, and neither of them opens a socket:

* `orca-orch.ps1 route -Model <id>` answers `{"in","out","lane","routing"}` and, under `proxy`,
  the model -> lane pair is exactly the table of Requirement 4: `claude-sonnet-*`/`claude-opus-*`
  -> `litellm-deep`/`pv-deep`, `deepseek-v4.1-flash*` -> `litellm-flash`/`pv-flash`,
  `deepseek-flash` -> `litellm-bots`/`bots`. Under `direct` the model goes out exactly as it came
  in, and `opencode-go/*` (the subscription) is never rerouted either way.
* `Assert-PlusVibeBudget` still refuses a PlusVibe call once the day's spend reaches the cap, with
  code `plusvibe-daily-cap`, and the guard is skipped for a model that is not `plusvibe/*`.

`orca-orch.ps1` is outside this repository, so the table and the cap are driven out of the review
copy `.opencode/specs/proxy-budgets/producer-route.ps1`: the functions are extracted from it and
dot-sourced into a scratch script whose only other content is the two helpers they call
(`Add-Warning`, `Fail`). The scratch script needs no network and no live file, and the copy itself
is compared against the live script so the two cannot drift. The end-to-end `route` command is
additionally driven as the CLI a conductor actually calls, and skipped when the live script is not
on this machine.

The PlusVibe counter is read from the provider (`GET /api/key/usage`) and is therefore not
testable offline - `ORCA_ORCH_PLUSVIBE_SPEND_RUB` pins it, and the tests assert that the pinned
value leaves no "spend unavailable" warning behind, which is what proves the network branch was
never taken.

The config side of the same table (`opencode.jsonc`, Requirement 4.6) is pinned by
`tests/test_providers_config.py`; the cross-check that the two tables agree is here, in
`ConfigAgreementTests`, because it needs this table to answer.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCER = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-route.ps1"
LIVE_SCRIPTS = Path.home() / ".config" / "opencode" / "scripts"
ORCH = LIVE_SCRIPTS / "orca-orch.ps1"
CONFIG = Path.home() / ".config" / "opencode" / "opencode.jsonc"
POWERSHELL = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass"]

FUNCTIONS = [
    "Get-PlusVibeSpendTodayRub",
    "Assert-PlusVibeBudget",
    "Get-ModelRouting",
    "Get-ModelLane",
    "Get-ModelRoute",
]

# The two helpers the extracted functions call. They are the live ones' contract, not the live
# code: a stub that throws with `Data['code']` is exactly what `Fail` does, so a test can read the
# machine code out of the exception instead of parsing a message.
STUBS = """$script:Warnings = New-Object System.Collections.ArrayList
function Add-Warning([string]$Text) {
  [void]$script:Warnings.Add($Text)
  [Console]::Error.WriteLine("warning: $Text")
}
function Fail {
  param([string]$Code, [string]$Message, [string]$Hint = '', $Extra = $null)
  $ex = New-Object System.Exception($Message)
  $ex.Data['code'] = $Code
  $ex.Data['hint'] = $Hint
  throw $ex
}
"""

# Requirement 4's table: model -> (provider, lane). The whole point of the file is that this list is
# the only place the pairs are written down twice (here and in opencode.jsonc).
TABLE = [
    ("plusvibe/claude-sonnet-5.5", "litellm-deep/claude-sonnet-5.5", "pv-deep"),
    ("plusvibe/claude-opus-5.5", "litellm-deep/claude-opus-5.5", "pv-deep"),
    ("plusvibe/deepseek-v4.1-flash-1017", "litellm-flash/deepseek-v4.1-flash-1017", "pv-flash"),
    ("deepseek/deepseek-flash", "litellm-bots/deepseek-flash", "bots"),
]

ROUTING_ENV = ("ORCA_ORCH_MODEL_ROUTING", "ORCA_ORCH_PLUSVIBE_SPEND_RUB", "ORCA_ORCH_PLUSVIBE_DAILY_RUB")


def extract_function(text, name):
    """One function of a PowerShell file, from `function NAME` to the first `}` in column 0."""
    start = re.search(r"^function %s\b" % re.escape(name), text, re.M)
    if not start:
        raise AssertionError("%s is not defined in the producer copy" % name)
    lines = [line.rstrip("\r") for line in text[start.start():].split("\n")]
    for index, line in enumerate(lines):
        if index and line == "}":
            return "\n".join(lines[:index + 1])
    raise AssertionError("%s has no closing brace in column 0" % name)


def producer_text():
    return PRODUCER.read_text(encoding="utf-8")


def script_with(driver):
    """The producer copy's functions plus a driver line, ready to run as one throwaway script."""
    body = producer_text()
    parts = [STUBS]
    parts.extend(extract_function(body, name) for name in FUNCTIONS)
    parts.append(driver)
    return "\n\n".join(parts)


def run_ps(script_body, env_extra=None):
    env = dict(os.environ)
    for key in ROUTING_ENV:
        env.pop(key, None)
    if env_extra:
        env.update(env_extra)
    with tempfile.TemporaryDirectory(prefix="route-test-") as tmp:
        path = os.path.join(tmp, "harness.ps1")
        with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(script_body)
        return subprocess.run(POWERSHELL + ["-File", path], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env)


def last_json_line(stdout):
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise AssertionError("no JSON document in the output: %r" % stdout)


def route(model, routing=None):
    """One `Get-ModelRoute` answer out of the review copy, with the routing mode made explicit."""
    driver = ("$r = Get-ModelRoute '%s'\nWrite-Output (ConvertTo-Json -InputObject $r -Compress)"
              % model)
    extra = {"ORCA_ORCH_MODEL_ROUTING": routing} if routing else None
    proc = run_ps(script_with(driver), extra)
    if proc.returncode != 0:
        raise AssertionError("harness failed for %r:\n%s\n%s" % (model, proc.stdout, proc.stderr))
    return last_json_line(proc.stdout)


def budget(model="plusvibe/claude-opus-5.5", spend=None, cap=None):
    """`Assert-PlusVibeBudget` against a pinned counter: the machine code, or NO-FAIL."""
    driver = """
try {
  Assert-PlusVibeBudget '%s'
  Write-Output 'NO-FAIL'
} catch {
  Write-Output ('CODE=' + [string]$_.Exception.Data['code'])
}
""" % model
    extra = {}
    if spend is not None:
        extra["ORCA_ORCH_PLUSVIBE_SPEND_RUB"] = str(spend)
    if cap is not None:
        extra["ORCA_ORCH_PLUSVIBE_DAILY_RUB"] = str(cap)
    proc = run_ps(script_with(driver), extra)
    if proc.returncode != 0:
        raise AssertionError("harness failed:\n%s\n%s" % (proc.stdout, proc.stderr))
    return proc.stdout.strip().splitlines()[-1], proc.stderr


def jsonc_load(path):
    """The config as a document: `//` comments outside strings and trailing commas stripped.

    The same two transformations `scripts/config-check.js` performs before it validates the live
    file, so a document that loads here is a document OpenCode's parser accepts.
    """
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


class ProducerCopyTests(unittest.TestCase):
    """The review copy must carry every function the live script routes with, verbatim."""

    def test_the_copy_defines_every_routing_function(self):
        body = producer_text()

        for name in FUNCTIONS:
            with self.subTest(function=name):
                self.assertIn("function %s" % name, extract_function(body, name))

    @unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
    def test_the_copy_matches_the_live_script(self):
        # A copy that drifted is worse than no copy: the gate would approve code that is not there.
        live = ORCH.read_text(encoding="utf-8")
        body = producer_text()

        for name in FUNCTIONS:
            with self.subTest(function=name):
                self.assertEqual(
                    extract_function(body, name),
                    extract_function(live, name).replace("\r\n", "\n"),
                    "%s drifted between the review copy and the live script" % name,
                )


class LaneTableTests(unittest.TestCase):
    """Requirement 4.7: under `proxy` the model -> lane pair is the table, and nothing else moves."""

    def test_the_proxy_table_is_requirement_four(self):
        for model, routed, lane in TABLE:
            with self.subTest(model=model):
                self.assertEqual(route(model, "proxy"), {
                    "in": model, "out": routed, "lane": lane, "routing": "proxy",
                })

    def test_the_payload_has_exactly_the_four_keys(self):
        answer = route("plusvibe/claude-opus-5.5", "proxy")

        self.assertEqual(sorted(answer), ["in", "lane", "out", "routing"])

    def test_direct_keeps_the_model_it_was_given(self):
        for model, _routed, _lane in TABLE:
            with self.subTest(model=model):
                answer = route(model, "direct")
                self.assertEqual(answer["out"], model)
                self.assertEqual(answer["in"], model)
                self.assertEqual(answer["routing"], "direct")

    def test_the_subscription_is_never_rerouted(self):
        # `opencode-go/*` is paid by the subscription and has no lane: rerouting it would bill a
        # daily budget for a call that was never meant to come out of one.
        for model in ("opencode-go/deepseek-v4.1-flash", "opencode-go/claude-haiku-5-5"):
            with self.subTest(model=model):
                answer = route(model, "proxy")
                self.assertEqual(answer["out"], model)
                self.assertEqual(answer["lane"], "")

    def test_a_bare_kiro_model_id_is_left_alone(self):
        # Kiro dispatches carry `claude-sonnet-4.5` with no provider prefix; it is a Kiro model,
        # not a paid PlusVibe one, and a prefix would make Kiro reject the id.
        answer = route("claude-sonnet-4.5", "proxy")

        self.assertEqual(answer["out"], "claude-sonnet-4.5")
        self.assertEqual(answer["lane"], "")

    def test_a_paid_model_without_a_lane_is_not_invented(self):
        # `plusvibe/gpt-6.1-sol` is in the PlusVibe catalogue but no lane carries it; the route
        # says so by leaving the id alone instead of naming a provider the proxy would 400 on.
        answer = route("plusvibe/gpt-6.1-sol", "proxy")

        self.assertEqual(answer["out"], "plusvibe/gpt-6.1-sol")
        self.assertEqual(answer["lane"], "")

    def test_routing_is_idempotent(self):
        # Set-WorktreeModel routes, then the launcher routes again; a double prefix would be a
        # silent 404 from the proxy.
        for model, routed, lane in TABLE:
            with self.subTest(model=model):
                self.assertEqual(route(routed, "proxy"), {
                    "in": routed, "out": routed, "lane": lane, "routing": "proxy",
                })


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class ConfigAgreementTests(unittest.TestCase):
    """Requirement 4.7: the config's pair and this table's pair are the same pair."""

    @staticmethod
    def paid():
        return jsonc_load(CONFIG).get("modelRouting", {}).get("paid")

    def test_the_route_reads_the_config_switch(self):
        # No override at all: the answer has to follow `modelRouting.paid`, not a default here.
        paid = self.paid()
        self.assertIn(paid, ("proxy", "direct"), "modelRouting.paid is missing or unknown")

        answer = route("plusvibe/claude-opus-5.5")
        self.assertEqual(answer["routing"], paid)
        expected = "litellm-deep/claude-opus-5.5" if paid == "proxy" else "plusvibe/claude-opus-5.5"
        self.assertEqual(answer["out"], expected)

    def test_every_configured_proxy_model_routes_to_its_own_provider(self):
        # The two tables drift the moment one of them gains a model; this is the test that fails
        # then, instead of a dispatch that silently bills the wrong lane.
        for path, value in model_lines(jsonc_load(CONFIG)):
            if not value.startswith("litellm-"):
                continue
            with self.subTest(model=value, at=path):
                answer = route(value, "proxy")
                self.assertEqual(answer["lane"] in ("pv-deep", "pv-flash", "bots"), True,
                                 "%s has no lane in the route table" % value)
                self.assertEqual(answer["out"], value,
                                 "%s is already a proxy id and must not be rerouted" % value)


class PlusVibeGuardTests(unittest.TestCase):
    """R3.6/R3.8: the 300 RUB ceiling still refuses a PlusVibe call, and still only a PlusVibe one."""

    def test_a_counter_over_the_cap_is_refused(self):
        outcome, _stderr = budget(spend=301)

        self.assertEqual(outcome, "CODE=plusvibe-daily-cap")

    def test_a_counter_exactly_at_the_cap_is_refused(self):
        # `>=`, not `>`: the cap is spent at 300, so the next call has no budget at all.
        outcome, _stderr = budget(spend=300)

        self.assertEqual(outcome, "CODE=plusvibe-daily-cap")

    def test_a_counter_under_the_cap_passes(self):
        outcome, stderr = budget(spend=299.99)

        self.assertEqual(outcome, "NO-FAIL")
        self.assertNotIn("plusvibe spend unavailable", stderr)

    def test_the_network_is_never_touched_when_the_counter_is_pinned(self):
        # A pinned counter that still went to the provider would print the "unavailable" warning
        # (the deliberate failure path) and take a timeout; neither happens here.
        outcome, stderr = budget(spend=0)

        self.assertEqual(outcome, "NO-FAIL")
        self.assertEqual(stderr.strip(), "")

    def test_the_cap_can_be_lowered_for_one_run(self):
        outcome, _stderr = budget(spend=150, cap=100)

        self.assertEqual(outcome, "CODE=plusvibe-daily-cap")

    def test_a_proxied_model_is_not_guarded(self):
        # Under `proxy` the lane budget in LiteLLM enforces the ceiling; the PlusVibe guard is for
        # the direct path only, and must not block a call that is not billed to PlusVibe at all.
        outcome, _stderr = budget(model="litellm-deep/claude-opus-5.5", spend=1000)

        self.assertEqual(outcome, "NO-FAIL")


@unittest.skipUnless(CONFIG.exists(), "opencode.jsonc lives outside this repository")
class PlusVibeProviderTests(unittest.TestCase):
    """R4.7 as stated in the task: the `plusvibe` provider stays declared and reachable."""

    def test_plusvibe_is_still_declared_with_its_base_url(self):
        doc = jsonc_load(CONFIG)
        providers = dict(doc.get("provider") or {})
        providers.update(doc.get("providers") or {})

        self.assertIn("plusvibe", providers)
        self.assertEqual(providers["plusvibe"]["settings"]["baseURL"], "https://plusvibeapi.ru/v1")


@unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
class RouteCommandTests(unittest.TestCase):
    """The command a conductor calls, end to end: `orca-orch.ps1 route -Model <id>`."""

    def run_route(self, *args, env_extra=None, expect=0):
        env = dict(os.environ)
        for key in ROUTING_ENV:
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(POWERSHELL + ["-File", str(ORCH), "route"] + [str(arg) for arg in args],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        self.assertEqual(proc.returncode, expect,
                         "exit %s for %r\nstdout: %s\nstderr: %s"
                         % (proc.returncode, args, proc.stdout, proc.stderr))
        return proc.stdout

    def test_the_command_answers_the_same_pair_as_the_table(self):
        for model, routed, lane in TABLE:
            with self.subTest(model=model):
                answer = json.loads(self.run_route("-Model", model,
                                                  env_extra={"ORCA_ORCH_MODEL_ROUTING": "proxy"}))
                self.assertEqual(answer, {
                    "in": model, "out": routed, "lane": lane, "routing": "proxy",
                })

    def test_the_direct_override_reaches_the_command(self):
        answer = json.loads(self.run_route("-Model", "plusvibe/claude-opus-5.5",
                                          env_extra={"ORCA_ORCH_MODEL_ROUTING": "direct"}))

        self.assertEqual(answer["out"], "plusvibe/claude-opus-5.5")
        self.assertEqual(answer["routing"], "direct")

    def test_a_missing_model_is_refused(self):
        payload = json.loads(self.run_route(expect=1))

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "bad-args")


if __name__ == "__main__":
    unittest.main()
