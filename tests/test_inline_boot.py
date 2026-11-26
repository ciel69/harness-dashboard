#!/usr/bin/env python3
"""Owner test for the boot block inside `index.html`.

`.opencode/specs/live-dashboard/tasks.md` task 2, the first-paint half:

    py -3 tests/test_inline_boot.py

Five behaviours, one test each:

1. **order** - the boot block asks the store for the registry's `inline` ids in
   registry order, so the page's block dict cannot disagree with `hello`;
2. **the 512 KiB budget** - a block that would cross it is left out, and the one
   before it stays;
3. **`stale`** - a block older than 300 s is marked `stale`, and a store with
   nothing built is `{"stale": true, "blocks": {}}`;
4. **escaping** - a payload carrying `</script>` or U+2028 cannot close the
   element;
5. **no `MARKER`** - a document without it is returned byte for byte (the
   static-route tests' own `index.html` relies on this).

The store is a real `BlockStore` (its boot assembly is task 1's, tested there);
the registry's id list is the only thing patched, so this file tests the boot
block's own decisions and not a second copy of the store's.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import inline  # noqa: E402
from harness.app.blocks.store import BlockStore  # noqa: E402


class Result:
    """The descriptor's `BlockResult` shape: `data` and `warnings`."""

    def __init__(self, data, warnings=()):
        self.data = data
        self.warnings = tuple(warnings)


def context_for(store):
    return SimpleNamespace(blocks=SimpleNamespace(store=store))


class RecordingStore:
    """A store that records what the boot block asked for and answers a held dict."""

    def __init__(self, answer=None):
        self.answer = answer if answer is not None else {"v": 1, "stale": False,
                                                        "blocks": {}}
        self.calls = []

    def inline(self, ids, now, max_bytes=None, built_at=None):
        self.calls.append({"ids": list(ids), "now": now, "built_at": built_at,
                           "max_bytes": max_bytes})
        return self.answer


class BootOrderTests(unittest.TestCase):
    """1. The store is asked for the registry's inline ids, in order."""

    def test_the_registry_order_reaches_the_store(self):
        store = RecordingStore()
        with mock.patch.object(inline.registry, "inline_ids",
                               return_value=["meta.shell", "overview.kpi"]) as asked:
            boot = inline.boot_for(context_for(store))
        asked.assert_called_once()
        self.assertEqual(store.calls[0]["ids"], ["meta.shell", "overview.kpi"])
        self.assertEqual(boot["blocks"], {})

    def test_a_context_without_a_runtime_answers_the_empty_boot(self):
        boot = inline.boot_for(SimpleNamespace(blocks=None))
        self.assertEqual(boot["blocks"], {})
        self.assertTrue(boot["stale"])
        self.assertIn("builtAt", boot)


class BootBudgetTests(unittest.TestCase):
    """2. The 512 KiB cap is the store's, and the boot block respects it."""

    def test_a_block_that_would_cross_the_cap_is_left_out(self):
        store = BlockStore()
        store.put("meta.shell", Result({"small": "x" * 100}))
        store.put("overview.kpi", Result({"big": "x" * (600 * 1024)}))
        with mock.patch.object(inline.registry, "inline_ids",
                               return_value=["meta.shell", "overview.kpi"]):
            boot = inline.boot_for(context_for(store))
        self.assertEqual(list(boot["blocks"]), ["meta.shell"])


class BootStaleTests(unittest.TestCase):
    """3. Staleness is per block and for the whole boot block."""

    def test_an_old_block_is_stale_and_a_fresh_one_is_not(self):
        store = BlockStore()
        store.put("meta.shell", Result({"a": 1}), at=time.monotonic() - 400)
        store.put("overview.kpi", Result({"b": 2}), at=time.monotonic())
        with mock.patch.object(inline.registry, "inline_ids",
                               return_value=["meta.shell", "overview.kpi"]):
            boot = inline.boot_for(context_for(store))
        self.assertTrue(boot["blocks"]["meta.shell"]["stale"])
        self.assertFalse(boot["blocks"]["overview.kpi"]["stale"])
        self.assertTrue(boot["stale"])

    def test_an_empty_store_is_a_stale_boot_block(self):
        with mock.patch.object(inline.registry, "inline_ids",
                               return_value=["meta.shell"]):
            boot = inline.boot_for(context_for(BlockStore()))
        self.assertEqual(boot["blocks"], {})
        self.assertTrue(boot["stale"])
        self.assertEqual(boot["v"], 1)


class InjectTests(unittest.TestCase):
    """4/5. The marker is replaced safely, and only when it is there."""

    def shell(self):
        return (b"<!doctype html><head>"
                + inline.MARKER.encode("utf-8")
                + b"</head><body></body></html>")

    def test_the_marker_is_replaced_with_the_boot_json(self):
        boot = {"v": 1, "stale": False, "blocks": {"meta.shell": {"revision": 7}}}
        body = inline.inject(self.shell(), boot)
        self.assertNotIn(inline.MARKER.encode("utf-8"), body)
        opening = b'<script id="harness-boot" type="application/json">'
        start = body.index(opening) + len(opening)
        end = body.index(b"</script>", start)
        self.assertEqual(json.loads(body[start:end].decode("utf-8")), boot)

    def test_a_payload_cannot_close_the_script_element(self):
        boot = {"v": 1, "blocks": {"meta.shell": {"data": {"text": "</script>x"}}},
                "note": "line\u2028separator\u2029here"}
        body = inline.inject(self.shell(), boot)
        start = body.index(b'<script id="harness-boot"') \
            + len(b'<script id="harness-boot" type="application/json">')
        end = body.index(b"</script>", start)
        payload = body[start:end]
        self.assertNotIn(b"</script", payload)
        self.assertNotIn("\u2028".encode("utf-8"), payload)
        decoded = json.loads(payload.decode("utf-8"))
        self.assertEqual(decoded["blocks"]["meta.shell"]["data"]["text"], "</script>x")
        self.assertIn("\u2028", decoded["note"])

    def test_a_document_without_the_marker_is_returned_unchanged(self):
        html = b"<!doctype html><script src=\"/app.js\"></script>\n"
        self.assertEqual(inline.inject(html, {"v": 1}), html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
