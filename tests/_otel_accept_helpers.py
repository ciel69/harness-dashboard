"""Shared helpers for the owner test of scripts/otel-accept.py.

The harness talks to three live stores, so the test loads the module once by path and then
stubs the module-level readers (`prom_series`, `prom_label_values`, `prom_metric_names`,
`tempo_search`, `http`). Nothing here opens a socket, and the harness itself is never
edited: the stubs live for the length of a `with` block only.

`http` is stubbed at the transport, not at the reader: `prom_probe_values` reaches Prometheus
through `/api/v1/series`, so the fake answers that route from `match` the way the real store
does - a selector in, one label set per matching series out, and no rows for a selector it
was never told about. The disjointness check reads the two id families through the same route
with the probe job excluded in the selector (`real_series` fills it, `probe` fills the probe's).
"""
import importlib.util
import json
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUBBED = ("prom_series", "prom_label_values", "prom_metric_names", "tempo_search", "http")


def load_harness():
    spec = importlib.util.spec_from_file_location("otel_accept", ROOT / "scripts" / "otel-accept.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeStores:
    """Prometheus, Tempo and Grafana answering from dictionaries, for one `with` block."""

    def __init__(self, series=None, labels=None, metric_names=None, grafana=None, traces=None,
                 traced=None, match=None):
        self.series = series or {}
        self.labels = labels or {}
        self.metric_names = metric_names if metric_names is not None else []
        self.grafana = grafana or {}
        self.traces = traces or []
        self.traced = traced or {}
        # `/api/v1/series?match[]=…` answers: a selector -> the label sets it matches. An
        # absent selector matches nothing, which is "this harness left no probe residue".
        self.match = match or {}
        self.calls: list[tuple[str, str]] = []
        self._saved: dict = {}
        self.module = None

    def __enter__(self):
        self._saved = {name: getattr(self.module, name) for name in STUBBED}
        for name in STUBBED:
            setattr(self.module, name, getattr(self, "_" + name))
        return self

    def __exit__(self, *exc_info):
        for name, value in self._saved.items():
            setattr(self.module, name, value)
        return False

    def _prom_series(self, expr):
        self.calls.append(("series", expr))
        return self.series.get(expr, [])

    def _prom_label_values(self, label, exclude_probe=False):
        self.calls.append(("label", label))
        if not exclude_probe:
            return self.labels.get(label, [])
        # A positive selector: the probe job is dropped in the query, so a label set under
        # `job="otel-accept-probe"` never reaches the result - the store's own behaviour.
        selector = '{__name__=~".+", job!="%s"}' % self.module.PROBE_JOB
        rows = self.match.get(selector, [])
        return sorted({row.get(label) for row in rows if row.get(label)})

    def _prom_metric_names(self):
        return self.metric_names

    def _tempo_search(self, traceql, limit=20, lookback_s=3600):
        self.calls.append(("tempo", traceql))
        return self.traces

    def _http(self, url, method="GET", body=None, headers=None, timeout=20.0):
        self.calls.append(("http", url))
        if "/api/ds/query" in url:
            return 200, json.dumps({"results": self.grafana}).encode()
        if "/api/v1/series" in url:
            # `prom_probe_values` asks which label values the harness's own probes carry and
            # `prom_label_values(exclude_probe=True)` asks for the series that are *not* a probe:
            # the selector is the `match[]` argument, `data` is one label set per series.
            selector = urllib.parse.parse_qs(
                urllib.parse.urlsplit(url).query).get("match[]", [""])[0]
            rows = self.match.get(selector, [])
            return 200, json.dumps({"status": "success", "data": rows}).encode()
        if "/api/traces/" in url:
            return 200, json.dumps(self.traced.get(url.rsplit("/", 1)[-1], {})).encode()
        raise AssertionError("unexpected request: " + url)

    def real_series(self, *rows):
        """Make `rows` (label sets) the non-probe series the positive selectors see.

        Raises `AssertionError` on an empty `label` for the same reason the real store's
        `Prometheus refused label` is an error and not an empty answer: an invalid argument
        would make the fake report "no series", which is the very confusion the check tests.
        """
        for row in rows:
            for label in row:
                if not label:
                    raise AssertionError("a fake series needs a non-empty label name: %r" % (row,))
        selector = '{__name__=~".+", job!="%s"}' % self.module.PROBE_JOB
        self.match.setdefault(selector, []).extend(rows)

    def probe(self, label, value):
        """Make `label=value` exist on a series the harness wrote, under the probe job."""
        selector = '{job="%s"}' % self.module.PROBE_JOB
        self.match.setdefault(selector, []).append({label: value, "job": self.module.PROBE_JOB})

    @classmethod
    def for_module(cls, module, **kwargs):
        fake = cls(**kwargs)
        fake.module = module
        return fake
