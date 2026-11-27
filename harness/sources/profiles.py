"""`sources/profiles.py` - the agent profiles, read from the files that define them.

`.opencode/specs/metrics-sections/design.md` ("`summary.agents`", the profiles
paragraph): one reader answers "which profile does this role run as" from the two
places a profile is written down, in this order:

* the repository's `.opencode/opencode.jsonc`: its `agents` block first - that is
  where a profile's description and system prompt live - then its `agent` block
  for the model overrides. `agent` is the canonical key a run uses, `agents`
  carries the prose, so a role named in both keeps the model from `agent` and the
  bytes/description from `agents`;
* `~/.kiro/agents/*.json`: a Kiro profile's prompt may be inline (`"prompt"` a
  string) or a `file://` reference, which is resolved against the profile's own
  directory and the bytes counted from the real file.

The answer is one row per profile::

    {"source": "opencode"|"kiro", "path": "<file>:<key>", "model": ...,
     "bytes": ..., "skills": [...], "description": ...}

`path` is a stable "<file-basename>:<key>" a block can print. Missing files are an
empty state, never an error: a machine with no `.kiro/agents` directory or a
checkout with no `.opencode/opencode.jsonc` has no profiles, and the block that
renders them says so instead of failing a request. A file that is there but
unreadable is a `profiles-unreadable:<path>` warning, and its source contributes
no rows - the two other shapes still answer.

Read-only by construction: every file is opened `"r"` through `SourceCache`, and a
`file://` prompt is read with the same cache. This module never writes.
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import unquote

from harness.sources.base import SourceResult, directory_fingerprint, file_fingerprint

# The config OpenCode reads: its directory and file name inside the checkout.
OPENCODE_DIR = ".opencode"
OPENCODE_FILE = "opencode.jsonc"

# The home-relative directory of the Kiro agent profiles.
KIRO_DIR = os.path.join(".kiro", "agents")

# The machine's own OpenCode config: the fallback when the checkout has none.
GLOBAL_CONFIG = os.path.join(os.path.expanduser("~"), ".config", "opencode", OPENCODE_FILE)

# The two config keys this reader understands, in the order design names them:
# `agents` first (prose + system prompt), then `agent` (model overrides).
PROSE_KEY = "agents"
MODEL_KEY = "agent"

# A `file://` prompt, absolute or relative to the profile's own directory.
_FILE_URI = re.compile(r"^file://", re.IGNORECASE)
# The URI's own root marker before a drive letter: `file:///C:/x` -> `C:/x`.
_URI_DRIVE = re.compile(r"^/([A-Za-z]:)")


def _text(value):
    """A stripped non-empty string, or None."""
    return value.strip() or None if isinstance(value, str) else None


def _skills(value):
    """The profile's declared skills, each a stripped non-empty string."""
    if not isinstance(value, list):
        return []
    return [name for name in (_text(item) for item in value) if name]


def _byte_len(text):
    """`len` of `text` as UTF-8 bytes, 0 for None or a non-string."""
    return len(text.encode("utf-8")) if isinstance(text, str) else 0


def _prompt_text(block):
    """A block's own prose: its system prompt, or its inline prompt."""
    for key in ("system", "prompt"):
        text = block.get(key)
        if isinstance(text, str):
            return text
    return None


def _resolve_file_uri(uri, directory):
    """A `file://` prompt resolved to the real path, or None for a non-URI.

    A `file://../prompts/x.md` is relative to the profile's own directory, so it
    is joined there; an absolute URI (`file:///C:/...`) is percent-decoded and its
    root marker dropped before the drive letter.
    """
    if not isinstance(uri, str) or not _FILE_URI.match(uri):
        return None
    inner = unquote(uri[len("file://"):])
    inner = _URI_DRIVE.sub(r"\1", inner)
    if not os.path.isabs(inner):
        inner = os.path.join(directory, inner)
    return os.path.normpath(inner)


def _read_opencode(cache, repo_root, warnings):
    """Every profile of the checkout's config, else the machine's own, in config order."""
    # The checkout's config, else the machine's: the roles a dispatch runs as live in
    # the latter here (measured 27.11.2026: no `.opencode/opencode.jsonc` in the
    # checkout, every agent in `~/.config/opencode/opencode.jsonc`).
    path = config_path(repo_root)
    raw = _read_json(cache, path, warnings) if path else None
    if not isinstance(raw, dict):
        return []
    prose = raw.get(PROSE_KEY) if isinstance(raw.get(PROSE_KEY), dict) else {}
    models = raw.get(MODEL_KEY) if isinstance(raw.get(MODEL_KEY), dict) else {}
    names = list(prose) + [name for name in models if name not in prose]
    rows = []
    for name in names:
        block = prose.get(name) if isinstance(prose.get(name), dict) else {}
        override = models.get(name) if isinstance(models.get(name), dict) else {}
        # `agent` is the canonical model key: a model it names wins over the one
        # the prose block carried, and a role only in `agent` has no prose.
        model = _text(override.get("model")) or _text(block.get("model"))
        key = PROSE_KEY if name in prose else MODEL_KEY
        rows.append({"source": "opencode", "path": "%s:%s.%s" % (OPENCODE_FILE, key, name),
                     "model": model, "bytes": _byte_len(_prompt_text(block)),
                     "skills": _skills(override.get("skills")) or _skills(block.get("skills")),
                     "description": _text(block.get("description"))})
    return rows


def _read_markdown(cache, config, warnings):
    """Every `agents/*.md` profile beside `config`, one row per file.

    `design.md` («`summary.agents`», the `D` flag) counts these as profile files
    beside the Kiro JSON ones; `Requirement 2.1` names the directory. The name is
    the file's stem, the bytes the file's own length, and a markdown agent carries no
    model of its own - the model, when there is one, is the config's `agent` block.
    """
    directory = markdown_dir(config)
    rows = []
    for relative, present in directory_fingerprint(directory) or ():
        if not relative.endswith(".md") or present is None:
            continue
        path = os.path.join(directory, *relative.split("/"))
        text = cache.read_text(path)
        name = os.path.splitext(os.path.basename(relative))[0]
        rows.append({"source": "opencode", "path": "%s:%s" % (relative, name),
                     "model": None, "bytes": _byte_len(text), "skills": [],
                     "description": _first_line(text)})
    return rows


def _first_line(text):
    """A profile's first non-empty line, as its one-line description."""
    for line in (text or "").splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped
    return None


def _read_kiro(cache, kiro_dir, warnings):
    """Every profile of `kiro_dir/*.json`, a `file://` prompt counted from its file."""
    listing = directory_fingerprint(kiro_dir)
    rows = []
    for relative, present in listing or ():
        if not relative.endswith(".json") or present is None:
            continue
        path = os.path.join(kiro_dir, *relative.split("/"))
        block = _read_json(cache, path, warnings)
        if not isinstance(block, dict):
            continue
        name = _text(block.get("name")) or os.path.splitext(relative)[0]
        rows.append({"source": "kiro", "path": "%s:%s" % (relative, name),
                     "model": _text(block.get("model")),
                     "bytes": _prompt_bytes(cache, block.get("prompt"),
                                            os.path.dirname(path)),
                     "skills": _skills(block.get("skills")),
                     "description": _text(block.get("description"))})
    return rows


def _prompt_bytes(cache, prompt, directory):
    """Bytes of a Kiro prompt: a `file://` file's own length, else the inline text."""
    target = _resolve_file_uri(prompt, directory)
    if target is not None:
        text = cache.read_text(target)
        return _byte_len(text)
    return _byte_len(prompt)


def _strip_jsonc(text):
    """`text` with `//` and `/* */` comments and trailing commas removed.

    `opencode.jsonc` is commented JSON by definition (the extension says so, and the
    shipped file uses both comment forms), so `json.loads` on the raw text fails for
    every real config. Strings are copied verbatim, so a `//` inside a URL survives.
    """
    out, index, size = [], 0, len(text)
    in_string = escaped = False
    while index < size:
        char = text[index]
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
        if text.startswith("//", index):
            while index < size and text[index] not in "\r\n":
                index += 1
            continue
        if text.startswith("/*", index):
            close = text.find("*/", index + 2)
            index = size if close < 0 else close + 2
            continue
        out.append(char)
        index += 1
    cleaned = "".join(out)
    # A trailing comma before a closing brace or bracket is the other JSONC liberty.
    cleaned = re.sub(r',(\s*[}\]])', r'\1', cleaned)
    return cleaned


def _read_json(cache, path, warnings):
    """One config file as a dict, JSONC tolerated; an unreadable file is a warning."""
    try:
        return cache.read_json(path)
    except Exception:  # noqa: BLE001 - try the JSONC reading of the same bytes
        pass
    try:
        return json.loads(_strip_jsonc(cache.read_text(path)))
    except Exception:  # noqa: BLE001 - a bad config is a warning, not a crash
        text = "profiles-unreadable:%s" % path
        if text not in warnings:
            warnings.append(text)
        return None


def config_path(repo_root):
    """The config `_read_opencode` will actually read: the checkout's, else the machine's.

    One function for both halves - the read and its fingerprint - so a cache can
    never hold a stale answer for a file the read has since switched to.
    """
    local = os.path.join(repo_root, OPENCODE_DIR, OPENCODE_FILE) if repo_root else None
    if local and os.path.isfile(local):
        return local
    return GLOBAL_CONFIG if os.path.isfile(GLOBAL_CONFIG) else local


def fingerprint(repo_root, kiro_dir=None):
    """The config's `(mtime_ns, size)` plus both profile-file listings.

    A profile moves when the config it is written in moves - the checkout's or, when
    that one is absent, the machine's (`config_path`), and the same file the read
    opens - or when a `.md` profile beside it or a Kiro profile file is added,
    removed or edited. A missing file is `None`, which compares equal while it stays
    gone.
    """
    config = config_path(repo_root)
    return (file_fingerprint(config) if config else None,
            directory_fingerprint(markdown_dir(config)) if config else None,
            directory_fingerprint(kiro_dir) if kiro_dir else None)


def markdown_dir(config):
    """The `agents/` directory beside a config - `.md` profiles live there."""
    return os.path.join(os.path.dirname(config), "agents") if config else None


def load_profiles(repo_root, kiro_dir=None, cache=None):
    """`SourceResult(data={"profiles": [...], "warnings": [...]}, problems, present)`.

    `repo_root` is the checkout whose `.opencode/opencode.jsonc` is read,
    `kiro_dir` the `~/.kiro/agents` directory (`None` to skip Kiro), and `cache`
    the `SourceCache` every file is read through. `present` is True when either
    source directory exists; a machine with neither answers the empty list and no
    warning.
    """
    from harness.sources.cache import SourceCache

    cache = cache or SourceCache()
    warnings = []
    config = config_path(repo_root)
    opencode = _read_opencode(cache, repo_root, warnings) if repo_root else []
    markdown = _read_markdown(cache, config, warnings) if config else []
    kiro = _read_kiro(cache, kiro_dir, warnings) if kiro_dir else []
    present = bool(config and os.path.isfile(config)) \
        or bool(kiro_dir and os.path.isdir(kiro_dir))
    return SourceResult(data={"profiles": opencode + markdown + kiro,
                              "warnings": warnings},
                        problems=[], present=present)


__all__ = ["OPENCODE_FILE", "KIRO_DIR", "fingerprint", "load_profiles"]
