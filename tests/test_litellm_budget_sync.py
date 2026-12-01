#!/usr/bin/env python3
"""Owner test for `scripts/litellm-budget-sync.py`.

    py -3 tests/test_litellm_budget_sync.py

The script exists because the file is not the limit: LiteLLM enforces budgets from
its own store, so a lane is only real once the store row matches the `budget:` block
and the read-back says so. The tests drive the real script against an in-process
fake of the five proxy endpoints (no socket, no LiteLLM, no network) and pin:

* the first run creates the three lanes and the second writes nothing at all -
  including `budget_reset_at`, which LiteLLM recomputes on any update that carries
  `budget_duration`, so a sync that sent it every run would move the window forever;
* the daily drift the sync actually runs on - `fx-config.py` rewrote a lane's
  `max_budget` while `budget_duration` stayed the same - updates that lane with
  `max_budget` alone and never sends `budget_duration`, which would move the window;
* the script's own `__main__` handler, not just `main()`: a store that refuses the
  connection, answers 5xx or answers something that is not JSON exits 1 with a `FAIL`
  line and never prints `ok:` - the money path's silent-success guard;
* a store the script cannot make match the file exits 1 and names the lane - the
  read-back is the acceptance, not the 200 of the write;
* a budget without a period is refused before the first HTTP call;
* `--reissue-keys` is the recovery command after the store is lost: it writes the
  three key files, keeps a still-valid key, and replaces a dead one.

Stdlib only.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "litellm-budget-sync.py"
_spec = importlib.util.spec_from_file_location("litellm_budget_sync", SCRIPT)
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)

RESET_AT = "2026-12-02T00:00:00"
NEXT_RESET_AT = "2026-12-03T00:00:00"

CONFIG = """\
model_list:
  - model_name: claude-sonnet-5.5
    model_info: {lane: pv-deep}
  - model_name: claude-opus-5.5
    model_info: {lane: pv-deep}
  - model_name: deepseek-v4.1-flash-1017
    model_info: {lane: pv-flash}
  - model_name: deepseek-flash
    model_info: {lane: bots}
budget:
  - {budget_id: pv-deep, max_budget: 1.456855, budget_duration: "1d"}
  - {budget_id: pv-flash, max_budget: 2.185283, budget_duration: "1d"}
  - {budget_id: bots, max_budget: 0.242809, budget_duration: "1d"}
"""


class FakeStore:
    """The five endpoints, with LiteLLM's reset_at rule on an update."""

    def __init__(self):
        self.budgets = {}
        self.keys = {}
        self.requests = []
        self.ignore_updates = False
        self.lock = threading.Lock()

    def budget_rows(self, ids):
        return [self.budgets[i] for i in ids if i in self.budgets]

    def create(self, body):
        if body["budget_id"] in self.budgets:
            return 400, {"error": "exists"}
        row = {
            "budget_id": body["budget_id"],
            "max_budget": body["max_budget"],
            "budget_duration": body["budget_duration"],
            "budget_reset_at": RESET_AT,
        }
        self.budgets[row["budget_id"]] = row
        return 200, row

    def update(self, body):
        row = self.budgets.get(body["budget_id"])
        if row is None:
            return 404, {"error": "no budget"}
        if not self.ignore_updates:
            for field in ("max_budget", "budget_duration", "budget_reset_at"):
                if field in body:
                    row[field] = body[field]
            if "budget_duration" in body:
                row["budget_reset_at"] = NEXT_RESET_AT
        return 200, row

    def generate(self, body):
        key = "sk-" + ("%022d" % len(self.keys))
        row = {
            "token": hashlib.sha256(key.encode()).hexdigest(),
            "key_alias": body["key_alias"],
            "budget_id": body.get("budget_id"),
            "models": body.get("models"),
            "status": "active",
        }
        self.keys[row["token"]] = row
        return 200, {"key": key}

    def delete_keys(self, aliases):
        aliases = set(aliases)
        dead = [t for t, row in self.keys.items() if row["key_alias"] in aliases]
        for token in dead:
            del self.keys[token]
        return 200, {"deleted_keys": dead}

    def info(self, hashed):
        row = self.keys.get(hashed)
        return (404, {"error": "not found"}) if row is None else (200, {"key": hashed, "info": row})

    def handle(self, method, path, body):
        self.requests.append((method, path, body))
        query = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
        route = path.split("?", 1)[0]
        if route == "/budget/info":
            return 200, self.budget_rows((body or {}).get("budgets") or [])
        if route == "/budget/new":
            return self.create(body)
        if route == "/budget/update":
            return self.update(body)
        if route == "/key/list":
            alias = (query.get("key_alias") or [None])[0]
            rows = [r for r in self.keys.values() if r["key_alias"] == alias]
            return 200, {"keys": rows, "total_count": len(rows)}
        if route == "/key/generate":
            return self.generate(body)
        if route == "/key/delete":
            return self.delete_keys(body["key_aliases"])
        if route == "/key/info":
            return self.info((query.get("key") or [""])[0])
        return 404, {"error": "no route"}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server's names
        self._answer(None)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else None
        self._answer(body)

    def _answer(self, body):
        status, payload = self.server.store.handle(self.command, self.path, body)
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # a test server is silent
        pass


class _CannedHandler(BaseHTTPRequestHandler):
    """One fixed answer for every request, however broken the real store would be.

    `_Handler` always answers valid JSON from `FakeStore`, so it cannot express a
    store that is down, 5xx or speaks something other than JSON - exactly the three
    ways the script must refuse rather than print `ok:`. The answer lives on the
    server (`server.reply`) so a test can pick it after the socket is bound.
    """

    def do_GET(self):  # noqa: N802 - http.server's names
        self._answer()

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self._answer()

    def _answer(self):
        status, raw, content_type = self.server.reply
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # a test server is silent
        pass


class BudgetSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "litellm.config.yaml"
        self.config.write_text(CONFIG, encoding="utf-8")
        self.secrets = self.dir / "secrets"
        self.secrets.mkdir()
        self.store = FakeStore()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.store = self.store
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_sync(self, *extra):
        argv = ["--config", str(self.config), "--base-url", self.base,
                "--secrets", str(self.secrets), "--master-key", "sk-master"] + list(extra)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync.main(argv)
        return code, out.getvalue(), err.getvalue()

    def run_entry_point(self, base_url):
        """The script as an operator runs it: a fresh interpreter, its own exit code.

        Every other test calls `sync.main`; nothing reaches the `except (ProxyError,
        OSError)` handler under `__main__`, which is the last thing standing between a
        broken store and a green run.
        """
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(self.config),
             "--base-url", base_url, "--secrets", str(self.secrets),
             "--master-key", "sk-master"],
            capture_output=True, text=True, timeout=120,
        )

    @staticmethod
    def closed_port_url():
        """A loopback port nothing listens on: the store is down."""
        probe = socket.socket()
        try:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        finally:
            probe.close()
        return "http://127.0.0.1:%d" % port

    def canned_store(self, status, raw, content_type="application/json"):
        """A server that answers every request with the same canned answer."""
        server = ThreadingHTTPServer(("127.0.0.1", 0), _CannedHandler)
        server.reply = (status, raw, content_type)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d" % server.server_address[1]

    def test_second_run_writes_nothing_and_keeps_the_reset_window(self):
        """Three lanes created, then a no-op: same values, same budget_reset_at."""
        code, out, err = self.run_sync()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.store.budgets), 3)
        self.assertEqual(self.store.budgets["pv-deep"]["max_budget"], 1.456855)
        for row in self.store.budgets.values():
            self.assertEqual(row["budget_duration"], "1d")
            self.assertEqual(row["budget_reset_at"], RESET_AT)

        first = len(self.store.requests)
        code, out, err = self.run_sync()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.store.budgets), 3)
        self.assertEqual(self.store.budgets["pv-deep"]["budget_reset_at"], RESET_AT)
        later = self.store.requests[first:]
        self.assertEqual([p for _m, p, _b in later], ["/budget/info"] * 6)
        self.assertIn("0 writes", out)

    def test_max_budget_drift_updates_only_max_budget_and_keeps_the_reset_window(self):
        """The daily run: `fx-config.py` recomputed the file, `budget_duration` matches.

        An update that also carried `budget_duration` would move `budget_reset_at`
        forward on every sync - the window would never roll over, and the lane would
        starve while the suite stayed green.
        """
        expected = {"pv-deep": 1.456855, "pv-flash": 2.185283, "bots": 0.242809}
        for lane, stale in (("pv-deep", 9.99), ("pv-flash", 8.88), ("bots", 7.77)):
            self.store.budgets[lane] = {
                "budget_id": lane, "max_budget": stale,
                "budget_duration": "1d", "budget_reset_at": RESET_AT,
            }

        code, out, err = self.run_sync()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("updated max_budget", out)

        updates = [body for _m, path, body in self.store.requests if path == "/budget/update"]
        self.assertEqual(len(updates), 3)
        for body in updates:
            self.assertEqual(sorted(body), ["budget_id", "max_budget"])
        self.assertNotIn("/budget/new", [path for _m, path, _b in self.store.requests])

        for lane, value in expected.items():
            self.assertEqual(self.store.budgets[lane]["max_budget"], value)
            self.assertEqual(self.store.budgets[lane]["budget_duration"], "1d")
            self.assertEqual(self.store.budgets[lane]["budget_reset_at"], RESET_AT)

    def test_unreachable_store_exits_one_without_a_success_line(self):
        """A closed port: the `__main__` ProxyError/OSError branch, not a traceback."""
        result = self.run_entry_point(self.closed_port_url())
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("ok:", result.stdout)
        self.assertIn("FAIL", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_store_answering_5xx_exits_one_without_a_success_line(self):
        """A store that answers HTTP 503 is down, not an accepted write."""
        result = self.run_entry_point(self.canned_store(503, b'{"error": "the store is down"}'))
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("ok:", result.stdout)
        self.assertIn("503", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_store_answering_non_json_exits_one_without_a_success_line(self):
        """An HTML/proxy error page is not an answer the sync can read as a row."""
        result = self.run_entry_point(self.canned_store(200, b"<html>not json</html>", "text/html"))
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("ok:", result.stdout)
        self.assertIn("not JSON", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_readback_disagreement_exits_one_and_names_the_lane(self):
        """A store that accepts a write but keeps another value is a failure."""
        self.store.budgets["pv-flash"] = {
            "budget_id": "pv-flash", "max_budget": 9.99,
            "budget_duration": "1d", "budget_reset_at": RESET_AT,
        }
        self.store.ignore_updates = True
        code, out, err = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("pv-flash", err)
        self.assertIn("9.99", err)
        self.assertIn("2.185283", err)
        self.assertIn("FAILED", err)

    def test_check_mode_writes_nothing_and_reports_drift(self):
        """`--check` is the read-only comparison the sync's acceptance stands on."""
        self.store.budgets["bots"] = {
            "budget_id": "bots", "max_budget": 0.242809,
            "budget_duration": "30d", "budget_reset_at": RESET_AT,
        }
        code, out, err = self.run_sync("--check")
        self.assertEqual(code, 1)
        self.assertIn("bots", err)
        self.assertIn("budget_duration", err)
        self.assertEqual(self.store.budgets["bots"]["budget_duration"], "30d")
        self.assertNotIn("/budget/update", [p for _m, p, _b in self.store.requests])

    def test_budget_without_a_period_is_refused_before_any_request(self):
        """Requirement 3.3: a budget without `budget_duration` is a config defect."""
        self.config.write_text(
            CONFIG.replace(', budget_duration: "1d"}', "}"), encoding="utf-8"
        )
        with self.assertRaises(SystemExit) as raised:
            self.run_sync()
        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(self.store.requests, [])

    def test_reissue_generates_the_three_key_files_and_then_keeps_them(self):
        """The recovery command: 3 files, each bound to its lane; a second run is a keep."""
        code, out, err = self.run_sync("--reissue-keys")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.store.keys), 3)
        written = {}
        for lane, name in sync.KEY_FILES.items():
            key = (self.secrets / name).read_text(encoding="utf-8")
            self.assertTrue(key.startswith("sk-"), name)
            self.assertFalse(key.endswith("\n"), name)
            row = self.store.keys[hashlib.sha256(key.encode()).hexdigest()]
            self.assertEqual(row["budget_id"], lane)
            written[name] = key
        self.assertEqual(
            self.store.keys[hashlib.sha256(written["litellm-deep.key"].encode()).hexdigest()]["models"],
            ["claude-opus-5.5", "claude-sonnet-5.5"],
        )

        code, out, err = self.run_sync("--reissue-keys")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.store.keys), 3)
        for name, key in written.items():
            self.assertEqual((self.secrets / name).read_text(encoding="utf-8"), key)
            self.assertIn("kept", out)

    def test_reissue_replaces_a_key_the_store_no_longer_knows(self):
        """The store lost the file's key: delete the alias, generate, write, read back."""
        dead = self.secrets / "litellm-flash.key"
        dead.write_text("sk-dead0000000000000000", encoding="utf-8")
        self.store.generate({"key_alias": "lane-pv-flash", "budget_id": "pv-flash",
                             "models": ["deepseek-v4.1-flash-1017"]})
        code, out, err = self.run_sync("--reissue-keys")
        self.assertEqual((code, err), (0, ""))
        fresh = dead.read_text(encoding="utf-8")
        self.assertNotEqual(fresh, "sk-dead0000000000000000")
        self.assertIn(hashlib.sha256(fresh.encode()).hexdigest(), self.store.keys)
        self.assertIn("replaced", out)

    def test_install_callback_writes_the_hook_next_to_the_config(self):
        """LiteLLM resolves a callback against the config directory, so the sync deploys it."""
        self.config.write_text(
            CONFIG + 'litellm_settings:\n  callbacks: ["litellm_budget_refusal.proxy_handler_instance"]\n',
            encoding="utf-8",
        )
        code, out, err = self.run_sync("--install-callback")
        self.assertEqual((code, err), (0, ""))
        target = self.config.parent / "litellm_budget_refusal.py"
        self.assertEqual(
            target.read_bytes(), (ROOT / "scripts" / "litellm_budget_refusal.py").read_bytes()
        )
        code, out, err = self.run_sync("--install-callback")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("callback  unchanged", out)

    def test_missing_callback_is_refused_with_the_command(self):
        """A named callback that is not next to the config would fail proxy startup."""
        self.config.write_text(
            CONFIG + 'litellm_settings:\n  callbacks: ["litellm_budget_refusal.proxy_handler_instance"]\n',
            encoding="utf-8",
        )
        with self.assertRaises(SystemExit) as raised:
            self.run_sync()
        self.assertIn("--install-callback", str(raised.exception.code))
        self.assertEqual(self.store.requests, [])

    def test_refusal_line_names_lane_model_spend_and_budget(self):
        """Requirement 1.4: one line with the lane, the model, the spend and the max budget."""
        module, logger, error_class = load_refusal_module()
        refusal = error_class(current_cost=1e-06, max_budget=1e-06)

        import asyncio

        asyncio.run(
            module.proxy_handler_instance.async_post_call_failure_hook(
                {"model": "deepseek-v4.1-flash-1017"},
                refusal,
                types.SimpleNamespace(budget_id="pv-flash", key_alias="lane-pv-flash"),
            )
        )
        self.assertEqual(
            logger.lines,
            ["PB budget refusal lane=pv-flash model=deepseek-v4.1-flash-1017 "
             "spend=1e-06 max_budget=1e-06 status=429"],
        )
        logger.lines.clear()
        asyncio.run(
            module.proxy_handler_instance.async_post_call_failure_hook(
                {"model": "deepseek-v4.1-flash-1017"},
                ValueError("not a budget refusal"),
                types.SimpleNamespace(budget_id="pv-flash"),
            )
        )
        self.assertEqual(logger.lines, [])

    def test_refusal_line_with_no_cost_reads_none_not_zero(self):
        """An exception that carries no `current_cost` must not print a fake `0`."""
        module, logger, error_class = load_refusal_module()

        class NoCost(error_class):
            def __init__(self):
                Exception.__init__(self, "budget")
                self.max_budget = 1e-06
                self.status_code = 429

        import asyncio

        asyncio.run(
            module.proxy_handler_instance.async_post_call_failure_hook(
                {"model": "deepseek-v4.1-flash-1017"},
                NoCost(),
                types.SimpleNamespace(budget_id="pv-flash", key_alias="lane-pv-flash"),
            )
        )
        self.assertEqual(
            logger.lines,
            ["PB budget refusal lane=pv-flash model=deepseek-v4.1-flash-1017 "
             "spend=None max_budget=1e-06 status=429"],
        )


def load_refusal_module():
    """Import `scripts/litellm_budget_refusal.py` with a stubbed `litellm`, as the proxy would.

    The repo's tests run without LiteLLM installed; the hook only needs three names from
    it, and stubbing them keeps the line format testable without the proxy.
    """
    names = ("litellm", "litellm._logging", "litellm.exceptions",
             "litellm.integrations", "litellm.integrations.custom_logger")
    saved = {name: sys.modules.get(name) for name in names}
    try:
        class Logger:
            def __init__(self):
                self.lines = []

            def warning(self, message, *args):
                self.lines.append(message % args if args else message)

        class BudgetExceededError(Exception):
            def __init__(self, current_cost, max_budget, status_code=429):
                super().__init__("budget")
                self.current_cost = current_cost
                self.max_budget = max_budget
                self.status_code = status_code

        class CustomLogger:
            pass

        logger = Logger()
        logging_module = types.ModuleType("litellm._logging")
        logging_module.verbose_proxy_logger = logger
        exceptions = types.ModuleType("litellm.exceptions")
        exceptions.BudgetExceededError = BudgetExceededError
        custom_logger = types.ModuleType("litellm.integrations.custom_logger")
        custom_logger.CustomLogger = CustomLogger
        integrations = types.ModuleType("litellm.integrations")
        sys.modules.update(
            {
                "litellm": types.ModuleType("litellm"),
                "litellm._logging": logging_module,
                "litellm.exceptions": exceptions,
                "litellm.integrations": integrations,
                "litellm.integrations.custom_logger": custom_logger,
            }
        )
        spec = importlib.util.spec_from_file_location(
            "litellm_budget_refusal_under_test", ROOT / "scripts" / "litellm_budget_refusal.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, logger, BudgetExceededError
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


if __name__ == "__main__":
    unittest.main(verbosity=2)
