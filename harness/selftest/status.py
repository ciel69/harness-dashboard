"""Property checks for `summary.build`, one line per situation (group:

    py -3 serve.py --selftest-status

Three synthetic repositories in temp dirs, so the repo's own `dist/` is
irrelevant: a manifest that matches its input is `ok`, a source resized after the
build is `stale` and named, and a directory without `dist/` is `missing`. A
module in `src/` that the manifest never listed is stale too.
"""
import json
import os
import sys
import tempfile

from harness.selftest.fixtures import BUILD_COMMAND
from harness.views.status import build_status


def status():
    """Property checks for `summary.build`, one line per situation."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %-9s %s" % ("[ok]  " if ok else "[fail]", "build-status", name, text))

    holders = []

    def repo(files, manifest=None, built=True):
        holder = tempfile.TemporaryDirectory(prefix="build-status-")
        holders.append(holder)
        root = holder.name
        for rel, body in files.items():
            path = os.path.join(root, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
        if built:
            os.makedirs(os.path.join(root, "dist"), exist_ok=True)
            with open(os.path.join(root, "dist", "app.js"), "w", encoding="utf-8") as handle:
                handle.write("var app = 1;\n")
            entries = []
            for rel in files:
                stat = os.stat(os.path.join(root, rel.replace("/", os.sep)))
                entries.append({"path": rel, "size": stat.st_size,
                                "mtimeMs": stat.st_mtime * 1000.0})
            payload = manifest if manifest is not None else {
                "builtAt": "2026-11-19T10:00:00.000Z",
                "entry": "app.js",
                "esbuild": "0.28.2",
                "files": entries,
            }
            with open(os.path.join(root, "dist", "build.json"), "w", encoding="utf-8") as handle:
                handle.write(payload if isinstance(payload, str) else json.dumps(payload))
        return root

    fresh = build_status(repo({"app.js": "var app = 1;\n"}))
    report(fresh["status"] == "ok" and fresh["changed"] == []
           and fresh["command"] == BUILD_COMMAND
           and fresh["builtAt"] == "2026-11-19T10:00:00.000Z"
           and set(fresh) == {"status", "changed", "command", "builtAt"},
           "fresh", "matched manifest -> ok, no changed paths, command present")

    resized_root = repo({"app.js": "var app = 1;\n"})
    with open(os.path.join(resized_root, "app.js"), "w", encoding="utf-8") as handle:
        handle.write("var app = 1;\nvar later = 2;\n")
    resized = build_status(resized_root)
    report(resized["status"] == "stale" and resized["changed"] == ["app.js"],
           "stale", "source resized after the build -> stale, changed ['app.js']")

    unbuilt = build_status(repo({"src/main.js": "export const a = 1;\n"},
                                manifest={"builtAt": None, "entry": "src/main.js",
                                          "esbuild": "0.28.2", "files": []}))
    report(unbuilt["status"] == "stale" and unbuilt["changed"] == ["src/main.js"],
           "unlisted", "a src module the manifest never listed -> stale")

    missing = build_status(repo({"app.js": "var app = 1;\n"}, built=False))
    report(missing["status"] == "missing" and missing["builtAt"] is None
           and "dist/build.json" in missing["changed"] and "dist/app.js" in missing["changed"],
           "missing", "no dist/ -> missing, both artefacts named, builtAt null")

    broken = build_status(repo({"app.js": "var app = 1;\n"}, manifest='{"files": '))
    report(broken["status"] == "missing" and broken["changed"] == ["dist/build.json"],
           "broken", "unparsable build.json -> missing, never a crash")

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-BUILD-STATUS failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
