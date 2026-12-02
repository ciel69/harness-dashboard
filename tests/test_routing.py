#!/usr/bin/env python3
"""Owner test for the dispatch model route, the lane table and its callers (proxy-budgets task 6).

    uv run --with pytest --with pyyaml python -m pytest tests/test_routing.py -q

Four things are pinned here, and none of them opens a socket:

* `orca-orch.ps1 route -Model <id>` answers `{"in","out","lane","routing"}` and, under `proxy`,
  the model -> lane pair is exactly the table of Requirement 4: `claude-sonnet-*`/`claude-opus-*`
  and `google/gemini-*` -> `litellm-deep`/`pv-deep`, `deepseek-v4.1-flash*` ->
  `litellm-flash`/`pv-flash`, `deepseek-flash` -> `litellm-bots`/`bots`. Under `direct` the model
  goes out exactly as it came in, and `opencode-go/*` (the subscription) is never rerouted either
  way.
* The table is total. A paid id (`plusvibe/*`, `deepseek/*`, `litellm-*`) that no rule places is
  refused with `model-no-lane`, a family sibling that the lane does not declare
  (`google/gemini-4-argon`, `claude-sonnet-6.0`, `litellm-flash/deepseek-flash`) is refused with
  `model-not-in-lane`, and a prefixed id naming a provider no route declares (`foo/bar`) is refused
  with `model-unknown-provider`. None may pass through to a provider outside the daily budgets, and
  `direct` remains the documented escape. Requirement 4.7 is the row that says so.
* The providers that are billed elsewhere - `opencode-go` (the subscription), `lmstudio` and
  `llama-local` (local runtimes), `routerai` (audio only) - are on an explicit allow-list and pass
  through untouched: the third refusal is deliberately total, and an allow-list kept in the same
  function as the table is what stops it from shooting a provider the config really declares.
* `Assert-PlusVibeBudget` still refuses a PlusVibe call once the day's spend reaches the cap, with
  code `plusvibe-daily-cap`, and the guard is skipped for a model that is not `plusvibe/*`.

`orca-orch.ps1` is outside this repository, so the table and the cap are driven out of the review
copy `.opencode/specs/proxy-budgets/producer-route.ps1`: the functions are extracted from it and
dot-sourced into a scratch script whose only other content is the two helpers they call
(`Add-Warning`, `Fail`). The scratch script needs no network and no live file, and the copy itself
is compared against the live script so the two cannot drift - the functions *and* every call site
that consumes the route or the budget guard: the two launchers (`Set-WorktreeModel` from the
`-Launcher worker` path, the terminal launcher's `Set-WorktreeAttribution` write and its
`--model`), the `-Model` of a dispatch and the model that dispatch resolves to, the gate's
`$gateModel` and one spec call - because a refusal that lives only in a copy nobody calls refuses
nothing.

Three of those call sites are guards whose id is not the one the caller typed, and they are read as
a sequence, not as a bag of lines: `Invoke-Start` guards `$effectiveModel`, bound from the resolver,
`Invoke-Gate` guards its own `$gateModel`, and `Invoke-Spec` guards `$modelId`, resolved from
`-Model` (an absent id becomes the `plusvibe/deepseek-v4.1-flash-1017` default, a bare one gets the
`plusvibe/` prefix) before the guard runs. A guard lifted above its binding, or handed the raw
argument again, is the same defect as no guard at all - it passes while a paid call goes out on
another id - so `test_a_guard_receives_the_id_it_exists_to_check` fails on any of the three.
`tests/test_spec_cap_order.py` pins the same order in the spec block as a flat script, so it also
runs where pytest is not installed.

The call sites are counted out of the live script, not assumed: every `Get-ModelRoute` /
`Assert-PlusVibeBudget` call in `orca-orch.ps1` has to be quoted by the copy, and the one exception
is the `route` command, which `RouteCommandTests` drives end to end as the CLI a conductor actually
calls. Those comparisons are skipped when the live script is not on this machine.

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
    "Get-AttributionJson",
    "Set-WorktreeAttribution",
    "Set-WorktreeModel",
]

# The call sites that consume the route or the budget guard (Requirement 1.1, design.md:120). They
# are statements, not functions, so the copy carries each one as a marker-delimited block and this
# test proves the block is still the live text: `(marker, live line the block starts on, a statement
# the block has to show)`. The line is the one the copy's own header comment quotes, so a block that
# stays verbatim while the live script moved is caught instead of quietly wrong.
CALL_SITES = [
    ("call-site: worker launcher", 2469, "Set-WorktreeModel $Rec $ModelId $id"),
    ("call-site: terminal launcher", 2513, "$routed = Get-ModelRoute $ModelId"),
    ("call-site: start budget guard", 3368, "Assert-PlusVibeBudget ([string]$Model)"),
    ("call-site: start resolved budget guard", 3406, "Assert-PlusVibeBudget $effectiveModel"),
    ("call-site: gate budget guard", 3743, "Assert-PlusVibeBudget $gateModel"),
    ("call-site: spec budget guard", 4230, "Assert-PlusVibeBudget ([string]$modelId)"),
]

# The three guards whose id is not the one the caller typed, and the binding each has to follow:
# `(call site, binding, guard)`. A guard above its own binding checks `$null`; a guard handed the raw
# argument checks an id the dispatch may not run on. Both are the same defect - a cap that passes
# while a paid call goes out - so the drift test reads the block as a sequence, not as a bag of lines.
# The spec call has two bindings that matter: the resolved `$modelId`, and the prefixing that turns a
# bare id into a `plusvibe/` one - the guard has to follow both.
GUARDS = [
    ("call-site: start resolved budget guard", "$effectiveModel = $resolved.model",
     "Assert-PlusVibeBudget $effectiveModel"),
    ("call-site: gate budget guard", "$gateModel = $Model",
     "Assert-PlusVibeBudget $gateModel"),
    ("call-site: spec budget guard", "$modelId = $Model",
     "Assert-PlusVibeBudget ([string]$modelId)"),
    ("call-site: spec budget guard",
     "elseif ($modelId -notlike '*/*') { $modelId = 'plusvibe/' + $modelId }",
     "Assert-PlusVibeBudget ([string]$modelId)"),
]

# A call of the two entry points, never their definition: `function Assert-PlusVibeBudget(...)` has no
# space before its argument list, and `Get-ModelRouting` is a different name.
CALL_RX = re.compile(r"(?<![\w-])(Assert-PlusVibeBudget|Get-ModelRoute)(?![\w-])\s+\S")

# The one call site the copy does not quote. `'route' { ... }` is a fragment of the command switch in
# the live script and is not valid PowerShell on its own, so the copy cannot carry it as a block;
# RouteCommandTests runs that command against the live script instead, which fails if it disappears.
UNQUOTED_CALL = "Write-Json (Get-ModelRoute $Model) 4"

# The lane pairs opencode.jsonc declares. The copy's table has to agree with the config in both
# directions (Requirement 4.7): the config is what the provider actually answers, and the copy is
# what a dispatch is routed by.
LANE_PAIRS = {
    "pv-deep": ("litellm-deep", {"claude-sonnet-5.5", "claude-opus-5.5", "google/gemini-4-carbon"}),
    "pv-flash": ("litellm-flash", {"deepseek-v4.1-flash-1017"}),
    "bots": ("litellm-bots", {"deepseek-flash"}),
}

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
    ("plusvibe/google/gemini-4-carbon", "litellm-deep/google/gemini-4-carbon", "pv-deep"),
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


def extract_block(text, name):
    """One marker-delimited verbatim block of the producer copy, body only.

    `#=== <name> ===` opens it and `#=== end <name> ===` closes it. The markers exist only in the
    copy: the body between them is the live script's text, and comparing it with the live file is
    what proves the call site in the review copy is the call site that runs.
    """
    opening = "#=== %s ===" % name
    closing = "#=== end %s ===" % name
    start = text.find(opening)
    if start < 0:
        raise AssertionError("%s is missing from the producer copy" % name)
    body_start = text.find("\n", start) + 1
    end = text.find(closing, body_start)
    if end < 0:
        raise AssertionError("%s has no closing marker in the producer copy" % name)
    return text[body_start:end].rstrip("\n")


def live_call_sites(text):
    """Every call of the route or the guard in a PowerShell file, as `(line number, statement)`.

    Definitions and comments are not calls: the copy's header prose names both functions, and a test
    that counted those would count its own description. Everything else is a call site the copy has
    to account for, so a new caller in the live script cannot slip past this file.
    """
    sites = []
    for number, line in enumerate(text.split("\n"), 1):
        statement = line.strip()
        if statement.startswith("#"):
            continue
        if CALL_RX.search(statement):
            sites.append((number, statement))
    return sites


def line_of(text, fragment):
    """The 1-based line a fragment starts on, or an assertion failure when it is not there."""
    index = text.find(fragment)
    if index < 0:
        raise AssertionError("not in the live script: %r" % fragment[:80])
    return text.count("\n", 0, index) + 1


def lane_table(text):
    """`{lane: (provider, {model, ...})}` out of the copy's Get-ModelLane table.

    Read as text on purpose: the table is the one place Requirement 4.7 writes the pairs down in the
    dispatch path, and a test that cannot see it cannot prove it agrees with opencode.jsonc.
    """
    row = re.compile(
        r"'(?P<lane>pv-deep|pv-flash|bots)'\s*=\s*@\{\s*provider\s*=\s*'(?P<provider>litellm-[a-z]+)';\s*"
        r"models\s*=\s*@\((?P<models>[^)]*)\)"
    )
    table = {}
    for match in row.finditer(text):
        models = {item.strip().strip("'") for item in match.group("models").split(",") if item.strip()}
        table[match.group("lane")] = (match.group("provider"), models)
    return table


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


def route_refusal(model, routing="proxy"):
    """The machine code `Get-ModelRoute` refuses `model` with, or NO-FAIL:<out> if it does not.

    The code travels on `Exception.Data['code']` because that is what `Fail` writes; a test that
    read the message would pin prose, and prose is allowed to improve.
    """
    driver = """
try {
  $r = Get-ModelRoute '%s'
  Write-Output ('NO-FAIL:' + [string]$r['out'])
} catch {
  Write-Output ('CODE=' + [string]$_.Exception.Data['code'])
}
""" % model
    proc = run_ps(script_with(driver), {"ORCA_ORCH_MODEL_ROUTING": routing})
    if proc.returncode != 0:
        raise AssertionError("harness failed for %r:\n%s\n%s" % (model, proc.stdout, proc.stderr))
    return proc.stdout.strip().splitlines()[-1]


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


def providers_of(doc):
    """Both spellings of the provider map, merged: the config uses each for its own block."""
    merged = dict(doc.get("provider") or {})
    merged.update(doc.get("providers") or {})
    return merged


class ProducerCopyTests(unittest.TestCase):
    """The review copy must carry every function the live script routes with, and its callers."""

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

    @unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
    def test_the_call_sites_are_the_live_ones(self):
        # The refusal is only worth what reaches a dispatch: every consumer of Get-ModelRoute and of
        # Assert-PlusVibeBudget is compared with the live script at the line it claims, so a copy
        # that keeps the old, unrouted `--model` - or a budget check that only start performs - fails.
        live = ORCH.read_text(encoding="utf-8").replace("\r\n", "\n")
        live_lines = live.split("\n")
        body = producer_text()

        for name, start, statement in CALL_SITES:
            with self.subTest(call_site=name):
                block = extract_block(body, name)
                size = len(block.split("\n"))
                self.assertIn(statement, block,
                              "%s no longer shows the call it exists to prove" % name)
                self.assertEqual(block, "\n".join(live_lines[start - 1:start - 1 + size]),
                                 "%s is not the live text at orca-orch.ps1:%d" % (name, start))

    @unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
    def test_a_guard_receives_the_id_it_exists_to_check(self):
        # Drift of the *meaning*, not the bytes: the resolved-model guard has to follow the binding it
        # checks and receive that binding, and the gate guard has to receive its own `$gateModel`.
        # A guard moved above its binding, or handed `[string]$Model` instead, is a cap that passes
        # while the dispatch runs on another id - the exact defect the two hunks are quoted for.
        body = producer_text()

        for name, binding, guard in GUARDS:
            with self.subTest(call_site=name):
                lines = [line.strip() for line in extract_block(body, name).split("\n")]
                self.assertIn(binding, lines,
                              "%s no longer binds the id its guard checks" % name)
                self.assertIn(guard, lines, "%s no longer guards with %r" % (name, guard))
                self.assertLess(lines.index(binding), lines.index(guard),
                                "%s guards before the id it checks is bound" % name)
                other = [line for line in lines
                         if CALL_RX.search(line) and line != guard]
                self.assertEqual(other, [],
                                 "%s calls the route or the guard with another id as well" % name)

    @unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
    def test_no_call_site_is_left_out_of_the_copy(self):
        # The copy used to quote a subset: the two launchers were there, the gate and spec paths
        # were not, so the gate could not see whether a paid call gets past the cap. Every call the
        # live script makes is now accounted for - quoted by a block or by a function this file
        # compares verbatim - and the only remainder is the `route` command's own answer, which
        # RouteCommandTests drives end to end.
        live = ORCH.read_text(encoding="utf-8").replace("\r\n", "\n")
        body = producer_text()

        quoted = set()
        for name in FUNCTIONS:
            function = extract_function(live, name)
            start = line_of(live, function)
            quoted.update(range(start, start + len(function.split("\n"))))
        for name, start, _statement in CALL_SITES:
            quoted.update(range(start, start + len(extract_block(body, name).split("\n"))))

        uncovered = [statement for number, statement in live_call_sites(live)
                     if number not in quoted]
        self.assertEqual(uncovered, [UNQUOTED_CALL],
                         "a call site of the route or the budget guard is not shown in the copy")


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

    def test_a_paid_model_without_a_rule_is_refused(self):
        # `plusvibe/gpt-6.1-sol` is a documented manual-escalation model and no lane carries it.
        # Sent straight to PlusVibe it would sit outside every daily budget, so under `proxy` the
        # route refuses instead: Requirement 4.7, the same row the table is read from.
        self.assertEqual(route_refusal("plusvibe/gpt-6.1-sol"), "CODE=model-no-lane")

    def test_a_direct_provider_model_without_a_rule_is_refused(self):
        # The same hole on the other paid provider: `deepseek/deepseek-v4-pro` used to leave for
        # api.deepseek.com with `lane=""`, where `Assert-PlusVibeBudget` never looks.
        self.assertEqual(route_refusal("deepseek/deepseek-v4-pro"), "CODE=model-no-lane")

    def test_a_family_sibling_the_lane_does_not_declare_is_refused(self):
        # `^google/gemini-` matched every gemini, but `pv-deep` declares only gemini-4-carbon:
        # `litellm-deep/google/gemini-4-argon` is an id the provider does not have.
        self.assertEqual(route_refusal("plusvibe/google/gemini-4-argon"), "CODE=model-not-in-lane")

    def test_an_unknown_provider_is_refused(self):
        # `foo/bar` used to fall out of both refusals: no rule named a lane, Get-ModelLane returned
        # `$null`, and the id went out as typed - a provider nobody declared, outside every daily
        # budget. It is now the third refusal, and it fires before the two lane ones: the provider is
        # checked first, so the message names the real problem instead of "belongs to no lane".
        self.assertEqual(route_refusal("foo/bar"), "CODE=model-unknown-provider")
        self.assertEqual(route_refusal("litellm-foo/deepseek-flash"), "CODE=model-unknown-provider")

    def test_a_provider_the_route_does_not_bill_passes_through(self):
        # The allow-list that keeps the refusal from breaking what it must not touch: the
        # subscription, the two local runtimes and the audio-only provider are never routed and never
        # refused, because their calls were never sized against a PlusVibe lane.
        for model in ("opencode-go/deepseek-v4.1-flash",
                      "lmstudio/inkling-2-mini",
                      "lmstudio/openai/gpt-oss-20b",
                      "llama-local/inkling-2-mini",
                      "routerai/google/lyria-3-clip-preview"):
            with self.subTest(model=model):
                answer = route(model, "proxy")
                self.assertEqual(answer["out"], model)
                self.assertEqual(answer["lane"], "")

    def test_an_unknown_provider_is_left_alone_under_direct(self):
        # `direct` is the escape hatch for a dead proxy (Requirement 3.6), so the route does not
        # inspect a provider it is not rewriting: the refusal above is proxy-only.
        self.assertEqual(route_refusal("foo/bar", "direct"), "NO-FAIL:foo/bar")

    def test_direct_leaves_a_proxy_id_where_it_is(self):
        # Decision (proxy-budgets 6): under `direct` a `litellm-*` id stays exactly as typed, lane
        # still reported - it is not rewritten back to `plusvibe/*` and it is not refused. The id
        # already names the proxy's own provider, so rewriting it would turn a loopback lane call
        # into a directly billed provider call: a change of destination, not an escape hatch. The
        # comment in Get-ModelRouting carries the reason; this test is what pins it.
        for lane, (provider, models) in LANE_PAIRS.items():
            for model in sorted(models):
                passthrough = provider + "/" + model
                with self.subTest(model=passthrough):
                    answer = route(passthrough, "direct")
                    self.assertEqual(answer["in"], passthrough)
                    self.assertEqual(answer["out"], passthrough)
                    self.assertEqual(answer["routing"], "direct")
                    self.assertEqual(answer["lane"], lane)

    def test_a_version_bump_inside_a_family_is_refused(self):
        # A new Sonnet version must be added to the lane before it can be dispatched; otherwise the
        # family rule would route an id no provider carries.
        for model in ("plusvibe/claude-sonnet-6.0", "plusvibe/deepseek-v4.1-flash-2000"):
            with self.subTest(model=model):
                self.assertEqual(route_refusal(model), "CODE=model-not-in-lane")

    def test_a_proxy_id_may_not_cross_lanes(self):
        # `deepseek-flash` lives in `bots`; asking for it through `litellm-flash` would have the
        # route silently move the call to another lane, and to a model that lane does not declare.
        self.assertEqual(route_refusal("litellm-flash/deepseek-flash"), "CODE=model-not-in-lane")

    def test_direct_is_the_escape_hatch_and_is_not_refused(self):
        # Requirement 3.6: `modelRouting.paid = "direct"` is the documented way to survive a dead
        # proxy. It leaves a paid id exactly as typed, so the refusal above is proxy-only.
        for model in ("plusvibe/gpt-6.1-sol", "deepseek/deepseek-v4-pro"):
            with self.subTest(model=model):
                self.assertEqual(route_refusal(model, "direct"), "NO-FAIL:" + model)

    def test_the_declared_table_matches_the_pinned_pairs(self):
        # The lane table is read as text so a change to it is visible here even when the change is
        # to a model no other test names (a removed entry, a second gemini, a lane pointed at the
        # wrong provider). The config side of the same agreement is ConfigAgreementTests.
        self.assertEqual(lane_table(producer_text()), LANE_PAIRS)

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

    def test_the_route_table_and_the_config_declare_the_same_models(self):
        # Requirement 4.7 puts the pair in two places - the config an interactive session reads and
        # the table a dispatch is routed by - so the two are compared, not trusted. A model this
        # table adds is an id the proxy would 400 on; one it drops is a dispatch that refuses.
        providers = providers_of(jsonc_load(CONFIG))
        table = lane_table(producer_text())

        self.assertTrue(table, "the route table could not be read out of the producer copy")
        for lane, (provider, models) in table.items():
            with self.subTest(lane=lane):
                self.assertIn(provider, providers, "%s is not declared in opencode.jsonc" % provider)
                self.assertEqual(set((providers[provider].get("models") or {}).keys()), models,
                                 "%s and %s disagree about %s" % (provider, lane, sorted(models)))

    def test_every_declared_provider_is_known_to_the_route(self):
        # `model-unknown-provider` must not shoot a provider this machine actually declares: each one
        # is either a paid provider the table places or a member of the untouched allow-list. A
        # provider added to opencode.jsonc and forgotten in Get-ModelLane fails here, not on the next
        # dispatch - the same reason the two tables above are compared instead of trusted.
        providers = providers_of(jsonc_load(CONFIG))

        self.assertTrue(providers, "no provider is declared in opencode.jsonc")
        for name, entry in providers.items():
            models = sorted((entry.get("models") or {}).keys())
            if not models:
                continue
            with self.subTest(provider=name):
                outcome = route_refusal(name + "/" + models[0], "proxy")
                self.assertNotIn("model-unknown-provider", outcome,
                                 "%s is declared in opencode.jsonc and the route calls it unknown"
                                 % name)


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

    def test_the_command_refuses_a_model_no_lane_carries(self):
        # The refusal has to be the live command's, not only the copy's: a conductor that runs
        # `orca-orch.ps1 route` must get exit 1 and the code, never an id to pass on.
        for model, code in (("plusvibe/gpt-6.1-sol", "model-no-lane"),
                            ("deepseek/deepseek-v4-pro", "model-no-lane"),
                            ("plusvibe/google/gemini-4-argon", "model-not-in-lane")):
            with self.subTest(model=model):
                payload = json.loads(self.run_route("-Model", model, expect=1,
                                                   env_extra={"ORCA_ORCH_MODEL_ROUTING": "proxy"}))
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], code)

    def test_the_command_refuses_an_unknown_provider(self):
        # The third refusal has to live in the command a conductor runs, not only in the review copy:
        # `foo/bar` used to come back as a routed id and went out at a provider nobody declared.
        payload = json.loads(self.run_route("-Model", "foo/bar", expect=1,
                                            env_extra={"ORCA_ORCH_MODEL_ROUTING": "proxy"}))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "model-unknown-provider")

    def test_a_missing_model_is_refused(self):
        payload = json.loads(self.run_route(expect=1))

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "bad-args")


if __name__ == "__main__":
    unittest.main()
