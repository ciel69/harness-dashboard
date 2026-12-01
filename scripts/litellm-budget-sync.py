#!/usr/bin/env python3
"""litellm-budget-sync.py - the lane budgets in LiteLLM's store, reconciled from the config.

LiteLLM keeps budgets in its own PostgreSQL store (`LiteLLM_BudgetTable`) and checks
them on every request; nothing reads the `budget:` block of `litellm.config.yaml`
directly. Rewriting the YAML therefore does NOT move a limit - the limit moves only
through the proxy API. This script is that call, plus the read-back that keeps the
file honest:

    py -3 scripts/litellm-budget-sync.py                    # create-or-update, read back
    py -3 scripts/litellm-budget-sync.py --install-callback # deploy the refusal hook too
    py -3 scripts/litellm-budget-sync.py --reissue-keys    # also restore the lane keys
    py -3 scripts/litellm-budget-sync.py --config <path> --base-url <url>
    py -3 scripts/litellm-budget-sync.py --check           # no writes, compare only

Exit 0 only when every lane's row matches the file on `max_budget` and
`budget_duration` after the sync. A difference exits 1 and names the lane, the file
value and the store value.

Idempotency, and why the reset window stays put
-----------------------------------------------
For each lane the script reads the row (`POST /budget/info`), creates it when absent
(`POST /budget/new`), and updates only the fields whose value differs
(`POST /budget/update`). `budget_duration` is sent in an update ONLY when it differs:
LiteLLM 1.111.1 recomputes `budget_reset_at` on every update whose body carries
`budget_duration` (`budget_management_endpoints.update_budget`), so a sync that sent
it each run would push the reset forward each run and the window would never roll
over. A second run therefore writes nothing at all - same `max_budget`, same
`budget_duration`, same `budget_reset_at`, exit 0.

The three lanes and their numbers come from the file and are never computed here:
`pv-deep` (120 RUB/day), `pv-flash` (180 RUB/day), `bots` (20 RUB/day), each in USD
with `budget_duration: "1d"`; `opencode-go` is outside the proxy and absent here.

The refusal line names the model
--------------------------------
LiteLLM's own refusal names the key alias, the spend and the max budget, not the model
(a key budget is checked before the request reaches the route). The config registers
`litellm_budget_refusal.proxy_handler_instance`, a hook on that failure path, which
writes the missing fourth field:

    PB budget refusal lane=pv-flash model=deepseek-v4.1-flash-1017 spend=1e-06 max_budget=1e-06 status=429

LiteLLM resolves a callback module against the config file's directory, so the hook
must sit next to the live config. `--install-callback` copies it from
`scripts/litellm_budget_refusal.py`; without the flag the sync still verifies that the
file exists and fails loudly with the command when it does not, because a missing
module is a proxy startup failure, not a logging nicety.

Reissue after the store is lost
-------------------------------
The lane key a client sends is a LiteLLM virtual key, bound to the lane's budget and
model list; its only copy lives in `secrets/litellm-<lane>.key`. If the store is
lost, that file holds a key the proxy no longer knows, so the recovery is a command:

    py -3 scripts/litellm-budget-sync.py --reissue-keys

It keeps a lane whose key file is still valid and bound to the right budget and
models, and otherwise deletes any key left under the lane alias, generates a new one
(`POST /key/generate` with `key_alias`, `budget_id` and the lane's `models`), writes
it to the key file without a trailing newline, and reads it back before reporting ok.
The alias is `lane-<budget_id>`; the file names are the ones task 1 created and
`litellm-run.ps1` loads: `pv-deep` -> `litellm-deep.key`, `pv-flash` ->
`litellm-flash.key`, `bots` -> `litellm-bots.key`.

Proving the window actually rolls over (procedure, expected output)
------------------------------------------------------------------
The budget is "full again" only when the period advances and the lane answers requests
again; a 429 alone proves the cap fires, not that the period ends. LiteLLM's
`reset_budget_job` runs every ~600 s (`PROXY_BUDGET_RESCHEDULER_MIN_TIME`), and
`budget_reset_at` is the moment it rolls a budget's window. Measured 2026-12-01 against
LiteLLM 1.111.1 with a 10 s tick (`PROXY_BUDGET_RESCHEDULER_MIN_TIME=10`,
`PROXY_BUDGET_RESCHEDULER_MAX_TIME=12`), a fake upstream and a throwaway lane - never
one of the three real lanes:

 1. Create the throwaway lane:
      POST /budget/new {"budget_id":"pb-reset-proof","max_budget":0.000001,
                        "budget_duration":"1d"}
    Expected: 200 with `"budget_reset_at": "2026-12-02T00:00:00Z"`, `"budget_reset_count": 0`.
 2. Bind a key to it (`POST /key/generate` with `budget_id` and `models`), send one
    request, then a second.
    Expected: the first is 200; the second is
      HTTP 429 {"error":{"message":"Budget has been exceeded! Key=lane-pb-reset-proof
      (sk-...OCLQ) Current cost: 1.0000000000000002e-06, Max budget: 1e-06",
      "type":"budget_exceeded","code":"429"}}
    and `state/litellm.log` carries the model-naming line:
      PB budget refusal lane=pb-reset-proof model=deepseek-flash spend=3.12e-05 max_budget=1e-06 status=429
 3. Wait until the spend is committed, `GET /key/info?key=<sha256>` -> `"spend": 3.12e-05`
    (the batch writer lands it within tens of seconds). This wait is part of the
    procedure, not politeness: the reset cascades only into rows whose spend is already
    in the database, so moving the window end first advances the budget while the key
    row still reads 0, its counter re-seeds from the old spend, and the lane stays 429.
    Measured 2026-12-01: without the wait the same key was still refused 96 s after
    `budget_reset_count` had already advanced.
 4. Move the window end into the past - the same state the clock reaches at 00:00 (the
    endpoint documents `budget_reset_at` as "when the budget was last reset"):
      POST /budget/update {"budget_id":"pb-reset-proof",
                           "budget_reset_at":"<iso-8601 one minute ago>"}
    Expected: 200 echoing the past timestamp.
 5. Wait one reset tick, then read back:
      POST /budget/info {"budgets":["pb-reset-proof"]}
    Expected: `"budget_reset_at": "2026-12-02T00:00:00Z"` (the next window end),
    `"budget_reset_count": 1`, `GET /key/info` -> `"spend": 0.0`, and **the same
    request from step 2 is now answered 200** - the lane has its full amount again.
 6. Delete the throwaway key and budget (`POST /key/delete` with `key_aliases`,
    `POST /budget/delete` with `id`); `POST /budget/info` then returns `[]`, and
    `litellm-budget-sync.py --check` still exits 0 for the three real lanes.

Stdlib only (`urllib`, `json`, `hashlib`, `argparse`) plus PyYAML for the config;
no network beyond the loopback proxy unless `--base-url` says otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import yaml

HOME = os.path.expanduser("~")
DEFAULT_CONFIG = os.path.join(HOME, ".config", "opencode", "scripts", "litellm.config.yaml")
DEFAULT_SECRETS = os.path.join(HOME, ".config", "opencode", "secrets")
DEFAULT_BASE_URL = "http://127.0.0.1:4000"

# Lane -> key file, exactly the names task 1 wrote. A fourth lane is a decision, not
# a guess: an unknown id fails instead of inventing a file name.
KEY_FILES = {
    "pv-deep": "litellm-deep.key",
    "pv-flash": "litellm-flash.key",
    "bots": "litellm-bots.key",
}

KEY_ALIAS = "lane-%s"
REQUEST_TIMEOUT = 15

# The refusal hook the config registers; LiteLLM resolves it next to the config file.
CALLBACK_MODULE = "litellm_budget_refusal"
CALLBACK_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), CALLBACK_MODULE + ".py")
CALLBACK_ENTRY = CALLBACK_MODULE + ".proxy_handler_instance"


class SyncError(Exception):
    """A lane whose store row could not be made to match the file."""


class ProxyError(Exception):
    """The proxy answered something the script cannot interpret."""


class Lane:
    def __init__(self, budget_id, max_budget, budget_duration):
        self.budget_id = budget_id
        self.max_budget = max_budget
        self.budget_duration = budget_duration
        self.models = []

    def __repr__(self):
        return "Lane(%s, %s, %s)" % (self.budget_id, self.max_budget, self.budget_duration)


def load_config(path):
    with open(path, "r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    if not isinstance(config, dict):
        raise SystemExit("%s: not a mapping" % path)
    return config


def load_lanes(config, path):
    """The `budget:` block as `Lane` objects, and the models each lane carries.

    A budget without a period is a config defect (requirement 3.3), so it is refused
    here, before any HTTP call: a lane without `budget_duration` closes for good after
    its first 120/180/20 RUB and no sync can reopen it.
    """
    raw_budgets = config.get("budget")
    if not isinstance(raw_budgets, list) or not raw_budgets:
        raise SystemExit("%s: no `budget:` list" % path)

    lanes = []
    seen = set()
    for entry in raw_budgets:
        if not isinstance(entry, dict):
            raise SystemExit("%s: a budget entry is not a mapping" % path)
        budget_id = entry.get("budget_id")
        if not isinstance(budget_id, str) or not budget_id:
            raise SystemExit("%s: a budget entry has no budget_id" % path)
        if budget_id in seen:
            raise SystemExit("%s: budget_id %r appears twice" % (path, budget_id))
        seen.add(budget_id)
        max_budget = entry.get("max_budget")
        if (
            isinstance(max_budget, bool)
            or not isinstance(max_budget, (int, float))
            or not math.isfinite(float(max_budget))
            or float(max_budget) <= 0
        ):
            raise SystemExit("%s: %s has no positive max_budget" % (path, budget_id))
        duration = entry.get("budget_duration")
        if not isinstance(duration, str) or not duration.strip():
            raise SystemExit(
                "%s: %s has no budget_duration - a budget without a period never resets"
                % (path, budget_id)
            )
        lanes.append(Lane(budget_id, float(max_budget), duration))

    models = {}
    for entry in config.get("model_list") or []:
        if not isinstance(entry, dict):
            continue
        info = entry.get("model_info") or {}
        lane = info.get("lane")
        name = entry.get("model_name")
        if lane in seen and isinstance(name, str):
            models.setdefault(lane, []).append(name)
    for lane in lanes:
        lane.models = sorted(models.get(lane.budget_id, []))
    return lanes


class Proxy:
    """The five endpoints this script needs, with the master key in the header."""

    def __init__(self, base_url, master_key, opener=None):
        self.base_url = base_url.rstrip("/")
        self.master_key = master_key
        # `opener` lets the test drive the script without a socket; a callable
        # (method, path, body) -> (status, payload).
        self._opener = opener
        self.writes = []  # (method, path, body) that actually changed something

    def _call(self, method, path, body=None, query=None):
        if query:
            path = path + "?" + urllib.parse.urlencode(query)
        if self._opener is not None:
            status, payload = self._opener(method, path, body)
        else:
            url = self.base_url + path
            data = None if body is None else json.dumps(body).encode("utf-8")
            request = urllib.request.Request(url, data=data, method=method)
            request.add_header("Authorization", "Bearer " + self.master_key)
            if data is not None:
                request.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                    status = response.status
                    raw = response.read()
            except urllib.error.HTTPError as error:
                status = error.code
                try:
                    raw = error.read()
                finally:
                    error.close()
            except urllib.error.URLError as error:
                raise ProxyError("%s %s: %s" % (method, path, error.reason)) from error
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except ValueError as error:
                raise ProxyError("%s %s: answer is not JSON (%r)" % (method, path, raw[:200])) from error
        if status >= 500:
            raise ProxyError("%s %s: HTTP %s %s" % (method, path, status, payload))
        return status, payload

    def get_budget(self, budget_id):
        status, payload = self._call("POST", "/budget/info", {"budgets": [budget_id]})
        if status != 200:
            raise ProxyError("/budget/info %s: HTTP %s %s" % (budget_id, status, payload))
        for row in payload or []:
            if isinstance(row, dict) and row.get("budget_id") == budget_id:
                return row
        return None

    def create_budget(self, lane):
        body = {
            "budget_id": lane.budget_id,
            "max_budget": lane.max_budget,
            "budget_duration": lane.budget_duration,
        }
        status, payload = self._call("POST", "/budget/new", body)
        if status != 200:
            raise ProxyError("/budget/new %s: HTTP %s %s" % (lane.budget_id, status, payload))
        self.writes.append(("POST", "/budget/new", body))
        return payload

    def update_budget(self, budget_id, changes):
        body = {"budget_id": budget_id}
        body.update(changes)
        status, payload = self._call("POST", "/budget/update", body)
        if status != 200:
            raise ProxyError("/budget/update %s: HTTP %s %s" % (budget_id, status, payload))
        self.writes.append(("POST", "/budget/update", body))
        return payload

    def delete_budget(self, budget_id):
        status, payload = self._call("POST", "/budget/delete", {"id": budget_id})
        if status != 200:
            raise ProxyError("/budget/delete %s: HTTP %s %s" % (budget_id, status, payload))
        self.writes.append(("POST", "/budget/delete", {"id": budget_id}))
        return payload

    def keys_by_alias(self, alias):
        status, payload = self._call(
            "GET", "/key/list", query={"key_alias": alias, "return_full_object": "true", "size": "100"}
        )
        if status != 200:
            raise ProxyError("/key/list %s: HTTP %s %s" % (alias, status, payload))
        return (payload or {}).get("keys") or []

    def delete_key_aliases(self, aliases):
        status, payload = self._call("POST", "/key/delete", {"key_aliases": list(aliases)})
        if status != 200:
            raise ProxyError("/key/delete %s: HTTP %s %s" % (aliases, status, payload))
        self.writes.append(("POST", "/key/delete", {"key_aliases": list(aliases)}))
        return payload

    def generate_key(self, lane, alias):
        body = {"key_alias": alias, "budget_id": lane.budget_id, "models": list(lane.models)}
        status, payload = self._call("POST", "/key/generate", body)
        if status != 200:
            raise ProxyError("/key/generate %s: HTTP %s %s" % (alias, status, payload))
        self.writes.append(("POST", "/key/generate", body))
        key = (payload or {}).get("key")
        if not isinstance(key, str) or not key.startswith("sk-"):
            raise ProxyError("/key/generate %s: no sk- key in the answer" % alias)
        return key

    def key_info(self, key):
        """The key's row, or None when the proxy does not know it (store lost)."""
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        status, payload = self._call("GET", "/key/info", query={"key": digest})
        if status == 404:
            return None
        if status != 200:
            raise ProxyError("/key/info: HTTP %s %s" % (status, payload))
        return (payload or {}).get("info") or {}


def callback_target(config_path, entry=CALLBACK_ENTRY):
    """Where LiteLLM looks for a callback module named in `litellm_settings.callbacks`."""
    module = entry.rsplit(".", 1)[0]
    return os.path.join(os.path.dirname(os.path.abspath(config_path)), *module.split(".")) + ".py"


def install_callback(config_path):
    """Copy the refusal hook next to the config; returns (action, path)."""
    target = callback_target(config_path)
    with open(CALLBACK_SOURCE, "rb") as handle:
        source = handle.read()
    current = None
    if os.path.exists(target):
        with open(target, "rb") as handle:
            current = handle.read()
    if current == source:
        return "unchanged", target
    tmp = target + ".tmp"
    with open(tmp, "wb") as handle:
        handle.write(source)
    os.replace(tmp, target)
    return ("replaced" if current is not None else "installed"), target


def verify_callback(config, config_path):
    """Fail loudly when a callback the config names is not next to the config.

    LiteLLM imports callbacks while starting, so a missing file is a proxy that does not
    come up, i.e. every paid call refused - the check belongs here, before the restart.
    """
    settings = config.get("litellm_settings") or {}
    entries = settings.get("callbacks") or []
    if isinstance(entries, str):
        entries = [entries]
    for entry in entries:
        if not isinstance(entry, str) or "." not in entry:
            continue
        target = callback_target(config_path, entry)
        if not os.path.exists(target):
            raise SystemExit(
                "missing callback %s for %r - run: py -3 scripts/litellm-budget-sync.py --install-callback"
                % (target, entry)
            )
    return [entry for entry in entries if isinstance(entry, str)]


def _budget_matches(value, expected):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isclose(float(value), expected, rel_tol=0, abs_tol=1e-9)
    )


def _diff(lane, row):
    """The fields whose store value differs from the file, and nothing else."""
    changes = {}
    if not _budget_matches(row.get("max_budget"), lane.max_budget):
        changes["max_budget"] = lane.max_budget
    if row.get("budget_duration") != lane.budget_duration:
        changes["budget_duration"] = lane.budget_duration
    return changes


def _compare(lane, row):
    """Raise `SyncError` when the read-back disagrees with the file."""
    if not _budget_matches(row.get("max_budget"), lane.max_budget):
        raise SyncError(
            "%s: max_budget is %r in the store, %r in the file"
            % (lane.budget_id, row.get("max_budget"), lane.max_budget)
        )
    if row.get("budget_duration") != lane.budget_duration:
        raise SyncError(
            "%s: budget_duration is %r in the store, %r in the file"
            % (lane.budget_id, row.get("budget_duration"), lane.budget_duration)
        )


def sync_lane(proxy, lane, check_only=False):
    """Create-or-update one lane and prove the row matches the file."""
    row = proxy.get_budget(lane.budget_id)
    if row is None:
        if check_only:
            raise SyncError("%s: no budget in the store (the file has one)" % lane.budget_id)
        proxy.create_budget(lane)
        action = "created"
    else:
        changes = _diff(lane, row)
        if changes and not check_only:
            proxy.update_budget(lane.budget_id, changes)
            action = "updated " + ",".join(sorted(changes))
        elif changes:
            raise SyncError(
                "%s: store differs from the file (%s); run without --check"
                % (lane.budget_id, json.dumps(changes, sort_keys=True))
            )
        else:
            action = "unchanged"
    row = proxy.get_budget(lane.budget_id)
    if row is None:
        raise SyncError("%s: the store does not return the budget after the write" % lane.budget_id)
    _compare(lane, row)
    return action, row


def reissue_key(proxy, lane, secrets_dir):
    """Keep a valid lane key or restore it; returns (action, key file path)."""
    file_name = KEY_FILES.get(lane.budget_id)
    if file_name is None:
        raise SyncError(
            "%s: no key file is defined for this lane; add it to KEY_FILES" % lane.budget_id
        )
    path = os.path.join(secrets_dir, file_name)
    alias = KEY_ALIAS % lane.budget_id
    if not lane.models:
        raise SyncError("%s: the config names no models for this lane" % lane.budget_id)

    key = None
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            key = handle.read().strip()
    info = proxy.key_info(key) if key else None
    if (
        info
        and info.get("budget_id") == lane.budget_id
        and sorted(info.get("models") or []) == lane.models
        and info.get("status", "active") == "active"
    ):
        return "kept", path

    stale = proxy.keys_by_alias(alias)
    if stale:
        proxy.delete_key_aliases([alias])
    new_key = proxy.generate_key(lane, alias)
    info = proxy.key_info(new_key)
    if not info or info.get("budget_id") != lane.budget_id:
        raise SyncError("%s: the generated key does not read back on the lane's budget" % alias)
    if sorted(info.get("models") or []) != lane.models:
        raise SyncError(
            "%s: the generated key allows %r, the lane carries %r"
            % (alias, info.get("models"), lane.models)
        )
    os.makedirs(secrets_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(new_key)
    return ("replaced" if stale else "generated"), path


def _master_key(args):
    if args.master_key:
        return args.master_key.strip()
    env = os.environ.get("LITELLM_MASTER_KEY")
    if env:
        return env.strip()
    with open(args.master_key_file, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reconcile the LiteLLM lane budgets with litellm.config.yaml.")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="proxy config with the `budget:` block")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="proxy root (default %(default)s)")
    parser.add_argument("--secrets", default=DEFAULT_SECRETS, help="directory holding the lane key files")
    parser.add_argument("--master-key", default=None, help="proxy master key (default: env or master-key file)")
    parser.add_argument(
        "--master-key-file",
        default=os.path.join(DEFAULT_SECRETS, "litellm-master.key"),
        help="file with the proxy master key",
    )
    parser.add_argument(
        "--reissue-keys", action="store_true", help="also restore a lane key whose file/store binding is gone"
    )
    parser.add_argument(
        "--install-callback",
        action="store_true",
        help="write the refusal hook next to the config (LiteLLM loads it from there)",
    )
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 when a lane differs")
    args = parser.parse_args(argv)
    if args.check and args.reissue_keys:
        parser.error("--check writes nothing, so it cannot reissue keys")

    config = load_config(args.config)
    if args.install_callback:
        action, path = install_callback(args.config)
        print("callback  %-10s %s" % (action, path))
    verify_callback(config, args.config)
    lanes = load_lanes(config, args.config)
    proxy = Proxy(args.base_url, _master_key(args))
    failed = False
    for lane in lanes:
        try:
            action, row = sync_lane(proxy, lane, check_only=args.check)
        except SyncError as error:
            print("FAIL %s" % error, file=sys.stderr)
            failed = True
            continue
        print(
            "%-8s %-10s max_budget=%s budget_duration=%s reset_at=%s"
            % (
                lane.budget_id,
                action,
                row.get("max_budget"),
                row.get("budget_duration"),
                row.get("budget_reset_at"),
            )
        )
    if failed:
        print("FAILED: the store and %s disagree" % args.config, file=sys.stderr)
        return 1

    if args.reissue_keys:
        for lane in lanes:
            try:
                action, path = reissue_key(proxy, lane, args.secrets)
            except (SyncError, ProxyError) as error:
                print("FAIL %s" % error, file=sys.stderr)
                return 1
            print("%-8s key %-10s %s" % (lane.budget_id, action, path))

    print(
        "ok: %d/%d lanes match %s (%s)"
        % (len(lanes), len(lanes), args.config, "check only" if args.check else "%d writes" % len(proxy.writes))
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ProxyError, OSError) as error:
        print("FAIL %s" % error, file=sys.stderr)
        sys.exit(1)
