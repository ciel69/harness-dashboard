"""`views/status.py` - `summary.build`: is the client bundle built from these sources?

`dist/` is generated and never committed, so the page has to say out loud when
the bundle is absent (`missing`) or older than an input (`stale`). W3b1 moves
`build_status` verbatim, with the four constants it reads and `source_stamp`,
and adds `build_status_block(root)`: the bundle's root is the request's, not a
`Snapshot` field.

Which manifest entries are judged by walking a directory depends on `entry`: a
`web/src/` entry (the Vite client) is judged by `files[]` alone, a `src/` one
(the legacy esbuild tree) keeps the directory walk.

A manifest that cannot be trusted is `missing`, never `ok`: a quiet "fresh" over
a broken build.json is the one lie this block exists to prevent.
"""
from __future__ import annotations

import datetime as dt
import json
import os

from harness.views.state import stamp_text


BUILD_MANIFEST = "build.json"
BUILD_BUNDLE = "app.js"
BUILD_COMMAND = "npm run build"
# The Vue client: its entry lives under `web/src/` and its manifest lists the
# build graph, so no directory walk. Narrow on purpose: `web/x.js` is not the
# client entry and must not inherit the client's rule.
CLIENT_PREFIX = "web/src/"
BUILD_MTIME_TOLERANCE_MS = 2000.0   # file systems round mtimes; 2 s covers it


def source_stamp(signature):
    """Cache signature -> the ISO mtime the payload carries, or None."""
    if not signature:
        return None
    return stamp_text(dt.datetime.fromtimestamp(signature[0] / 1e9, dt.timezone.utc))


def build_status(repo_root=None):
    """`summary.build`: is the client bundle on disk built from these sources?

    `dist/` is generated and never committed, so the page must say out loud
    when the bundle is absent (`missing`) or older than an input (`stale`).
    A manifest that cannot be trusted is `missing`, never `ok`: a quiet "fresh"
    over a broken build.json is the one lie this block exists to prevent.
    """
    root = repo_root or BASE_DIR
    dist = os.path.join(root, "dist")
    bundle = os.path.join(dist, BUILD_BUNDLE)
    manifest_path = os.path.join(dist, BUILD_MANIFEST)

    def result(status, changed, built_at):
        return {
            "status": status,
            "changed": sorted(changed),
            "command": BUILD_COMMAND,
            "builtAt": built_at,
        }

    missing = [name for name, path in (
        (BUILD_MANIFEST, manifest_path), (BUILD_BUNDLE, bundle))
        if not os.path.isfile(path)]
    if missing:
        return result("missing", ["dist/%s" % name for name in missing], None)

    built_at = None
    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], None)
    if not isinstance(manifest, dict):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], None)
    built_at = manifest.get("builtAt") if isinstance(manifest.get("builtAt"), str) else None
    files = manifest.get("files")
    if not isinstance(files, list) or not manifest.get("entry"):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], built_at)

    listed = set()
    changed = []
    broken = False
    for entry in files:
        if not isinstance(entry, dict) or not all(
                name in entry for name in ("path", "size", "mtimeMs")):
            broken = True
            break
        rel = str(entry["path"]).replace("\\", "/")
        listed.add(rel)
        source = os.path.join(root, rel)
        try:
            stat = os.stat(source)
        except OSError:
            changed.append(rel)
            continue
        if not isinstance(entry["size"], (int, float)) \
                or not isinstance(entry["mtimeMs"], (int, float)):
            broken = True
            break
        # A file resized after the build, or written after it beyond the mtime
        # rounding tolerance, is a source the bundle does not carry.
        if stat.st_size != entry["size"] \
                or stat.st_mtime * 1000.0 - entry["mtimeMs"] > BUILD_MTIME_TOLERANCE_MS:
            changed.append(rel)
    if broken:
        return result("missing", ["dist/%s" % BUILD_MANIFEST], built_at)

    # Which entries are judged by walking a directory depends on what was built.
    # The Vue client lives under `web/src/` and its manifest lists every module of
    # the build graph; a directory walk there would call the bundle stale right
    # after a build, because `vite-env.d.ts`, `*.test.ts` and files outside the
    # graph are never in it. So `web/**` is judged by `files[]` alone: a module
    # that is genuinely new cannot appear without an edit to an import that is
    # already listed, and that edit is what makes the status stale. The legacy
    # tree (`src/*.js`, the esbuild entry) keeps the walk it has always had.
    entry = str(manifest.get("entry") or "").replace("\\", "/")
    if not entry.startswith(CLIENT_PREFIX):
        src_root = os.path.join(root, "src")
        if os.path.isdir(src_root):
            for dirpath, _dirnames, filenames in os.walk(src_root):
                for filename in filenames:
                    if not filename.endswith(".js"):
                        continue
                    rel = os.path.relpath(os.path.join(dirpath, filename), root)
                    rel = rel.replace("\\", "/")
                    if rel not in listed:
                        changed.append(rel)

    if changed:
        return result("stale", changed, built_at)
    return result("ok", [], built_at)


def build_status_block(repo_root):
    """`summary.build` for one repository root: the `build_status` contract."""
    return build_status(repo_root)

