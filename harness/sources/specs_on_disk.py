"""The disk spec source: `<repo>/<spec dir>/*/tasks.md` and the journal's markers.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`):

* `scan_spec_dir` - one entry for one `tasks.md`, plus the warnings it produced.
  The file is read as text and never executed: only lines that start with a
  checkbox are counted. A file that cannot be decoded still gets an entry with
  zeros and a `spec-unreadable` problem instead of an exception, so one broken
  plan never hides the rest of the board.
* `scan_specs` - every spec of every repository, sorted by repo and name.
* `apply_journal_markers` - the journal's `[~]`/`[x]` counts folded into the
  scan as a floor, never a replacement.

The join key helpers (`spec_join_name`, `_spec_key`, `_spec_item_key`) live in
this module because both the scan and the journal join on them; `journal.py`
imports them from here rather than keeping a second copy.

A repository root that has no spec directory simply contributes nothing, and a
directory that cannot be listed is `spec-unreadable` for that directory: an
absent plan is not a defect, an unreadable one is.
"""
import datetime as dt
import os
import re

from harness.sources.base import Problem, SourceResult, directory_fingerprint

SPEC_TASK_LINE = re.compile(r"^- \[([ x~*])\]")
SPEC_DIRS = (".kiro/specs", ".opencode/specs")
SPEC_MODE_LINES = 40
SPEC_STALE_DAYS = 30


def spec_problem(code, detail, source=""):
    """One `spec-unreadable` problem: the code is one branch, the detail the path."""
    return Problem(code=code, source=source, detail=detail)


def fingerprint(repo_roots, spec_dirs=SPEC_DIRS):
    """`((root, (name, per-file fingerprint)), ...)` for every spec directory.

    A repository contributes one part per spec directory it actually has; a
    repository with no spec directory contributes nothing, which is the same
    thing as "nothing on disk moved there". `None` when no directory exists.
    """
    parts = []
    for _, root in repo_roots:
        for relative in spec_dirs:
            base = os.path.join(root, *relative.split("/"))
            listing = directory_fingerprint(base)
            if listing is not None:
                parts.append((base, listing))
    return tuple(parts) if parts else None


def spec_stamp(moment):
    """UTC datetime -> the ISO shape the rest of the payload uses."""
    return moment.isoformat().replace("+00:00", "Z")


def _spec_join_name(spec):
    """The spec's identity for joining a path against a bare name.

    `spec_items.spec` is the spec *name* (`v3-strip-render-perf`), while
    `tasks.spec` is a *path* (`.kiro/specs/v3-strip-render-perf/tasks.md` for
    cinderhold, an absolute `E:\\...\\live-sync\\tasks.md` for this repo), so a
    direct comparison misses and the claim marker comes back null. A value shaped
    like `.../<name>/tasks.md` yields `<name>` - its parent directory - and a
    value that is already a name is returned as is, only trimmed: the marker row
    and the task path must normalise to the same string on both sides. Case is
    kept, because the two sides differ in case (`E:\\...`) and the join is on
    the name, not on the drive letter.
    """
    if spec is None:
        return ""
    text = str(spec).strip().rstrip("/\\")
    if not text:
        return ""
    if not re.search(r"[\\/]", text):
        return text
    parts = [part for part in re.split(r"[\\/]+", text) if part and part != "."]
    if not parts:
        return ""
    if parts[-1].endswith(".md") and len(parts) > 1:
        return parts[-2]
    return parts[-1]


def _spec_key(repo, spec):
    """Join key for `spec_items`: repository plus the spec's name.

    Both sides may hold a path (`...\\specs\\<name>\\tasks.md`) or a bare name,
    so the value goes through `spec_join_name`: a path yields its parent
    directory, a name stays as is. Keying on a path against a name (or on the
    last segment alone, which is `tasks.md` for every spec) misses everywhere.
    """
    return ((repo or "").strip().lower(), _spec_join_name(spec).lower())


def _scan_spec_key(repo, spec):
    """Join key of a scan entry, whose `spec` is already a directory name.

    A disk entry carries the name in `spec`, so the very same normalisation as
    `_spec_key` applies and both sides meet on `(repo, name)`.
    """
    return _spec_key(repo, spec)


def _spec_item_number(value):
    """A task number in the one shape `spec_items.num` uses: trimmed text."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _spec_item_key(repo, spec, num):
    """Primary key of `spec_items`: `(repo, spec, num)`, never a spec alone.

    One spec holds many items, so keying by `(repo, spec)` made every task of a
    spec read the last marker written for that spec. The number is the task's
    own `task_num`; a row without one has no join target.
    """
    number = _spec_item_number(num)
    if number is None:
        return None
    return ((repo or "").strip().lower(), _spec_join_name(spec).lower(), number)


def scan_spec_dir(cache, repo, root, name):
    """One entry for `<root>/<name>/tasks.md`, plus the warnings it produced.

    The file is read as text and never executed: only lines that start with a
    checkbox are counted. A file that cannot be decoded still gets an entry with
    zeros and a `spec-unreadable` warning instead of an exception, so one broken
    plan never hides the rest of the board.
    """
    path = os.path.join(root, name, "tasks.md")
    if not os.path.isfile(path):
        return None, SourceResult(data=None, present=False)
    try:
        mtime = spec_stamp(dt.datetime.fromtimestamp(os.stat(path).st_mtime, dt.timezone.utc))
    except OSError:
        mtime = None
    problems = []
    try:
        text = cache.read_text(path)
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None:
        detail = "spec-unreadable:%s" % path
        problems.append(spec_problem("spec-unreadable", detail, path))
        text = ""
    total = open_tasks = in_progress = done = optional = 0
    mode = None
    mode_seen = False
    for index, line in enumerate(text.splitlines()):
        if not mode_seen and index < SPEC_MODE_LINES and line.startswith("Mode:"):
            mode_seen = True
            mode = line[len("Mode:"):].strip() or None
        match = SPEC_TASK_LINE.match(line)
        if not match:
            continue
        mark = match.group(1)
        total += 1
        if mark == "x":
            done += 1
        elif mark == "~":
            in_progress += 1
        else:
            # ` ` is open; `*` is the same state with the optional flag on it.
            open_tasks += 1
        rest = line[match.end():]
        if mark == "*" or rest.lstrip().startswith("*") or "(optional)" in rest.lower():
            optional += 1
    entry = {
        "repo": repo,
        "spec": name,
        "path": path,
        "mtime": mtime,
        "mode": mode,
        "total": total,
        "open": open_tasks,
        "inProgress": in_progress,
        "done": done,
        "optional": optional,
    }
    return entry, SourceResult(data=[], problems=problems, present=True)


def scan_specs(repos, spec_dirs=SPEC_DIRS, cache=None):
    """Every `<repo>/<spec dir>/*/tasks.md` as (items, warnings).

    A spec is a directory that holds `tasks.md`; a directory without the file is
    not on the board yet. Items are sorted by repo and name so the payload and
    the UI stay stable between requests.
    """
    cache = cache or _default_cache()
    items, problems = [], []
    present = False
    for repo, root in repos:
        for relative in spec_dirs:
            base = os.path.join(root, *relative.split("/"))
            if not os.path.isdir(base):
                continue
            present = True
            try:
                names = sorted(os.listdir(base))
            except OSError:
                detail = "spec-unreadable:%s" % base
                problems.append(spec_problem("spec-unreadable", detail, base))
                continue
            for name in names:
                if not os.path.isdir(os.path.join(base, name)):
                    continue
                entry, found = scan_spec_dir(cache, repo, base, name)
                if entry is None:
                    continue
                items.append(entry)
                problems.extend(found.problems)
    items.sort(key=lambda item: (item["repo"].lower(), item["spec"].lower()))
    # No `spec-name-collision` warning: a shared name is not a defect. Two
    # repositories are allowed to name their specs alike, and every join into
    # this list is repo-scoped (`(repo, name)`), so the repeat costs nothing.
    return SourceResult(data=items, problems=problems, present=present)


def _default_cache():
    """The cache `scan_specs` builds when the caller passes none."""
    from harness.sources.cache import SourceCache

    return SourceCache()


def apply_journal_markers(items, spec_rows):
    """Disk-scanned spec items with the journal's markers folded in.

    `spec_items` holds `repo, spec, num, marker` - one row per task - while the
    scan holds one entry per spec. Each journal row is counted into its owner
    spec (`repo` + `spec_name`), and the scan's `inProgress`/`done` are raised to
    at least that count: the marker is a floor, never a replacement, because the
    file may hold completed items the journal has simply not been told about.
    An item no journal row can be joined to is returned untouched.

    Only top-level rows are folded in: the scan counts top-level checkboxes, so
    a sub-item row (a `num` with a dot, `1.1`, `2.3`) is a different unit and
    would push `done` past `total`. Sub-items stay in `spec_items`, where they
    feed the per-item claim, and never move `total`/`done`/`inProgress`.
    """
    if not spec_rows:
        return items
    counts = {}
    for row in spec_rows:
        num = _spec_item_number(row.get("num"))
        if num is None or "." in num:
            continue
        key = _spec_key(row.get("repo"), row.get("spec"))
        bucket = counts.setdefault(key, {"inProgress": 0, "done": 0})
        marker = row.get("marker")
        if marker == "~":
            bucket["inProgress"] += 1
        elif marker == "x":
            bucket["done"] += 1
    out = []
    for item in items:
        merged = dict(item)
        bucket = counts.get(_scan_spec_key(item.get("repo"), item.get("spec")))
        if bucket:
            merged["inProgress"] = max(int(item.get("inProgress") or 0),
                                       bucket["inProgress"])
            merged["done"] = max(int(item.get("done") or 0), bucket["done"])
        out.append(merged)
    return out
