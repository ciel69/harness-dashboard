"""Shared helpers for the owner test of scripts/otel-accept.py.

The harness talks to three live stores, so the test loads the module once by path and then
stubs the module-level readers (`prom_series`, `prom_label_values`, `prom_metric_names`,
`tempo_search`, `http`). Nothing here opens a socket, and the harness itself is never
edited: the stubs live for the length of a `with` block only.
"""
import importlib.util
import json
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
                 traced=None):
        self.series = series or {}
        self.labels = labels or {}
        self.metric_names = metric_names if metric_names is not None else []
        self.grafana = grafana or {}
        self.traces = traces or []
        self.traced = traced or {}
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

    def _prom_label_values(self, label):
        self.calls.append(("label", label))
        return self.labels.get(label, [])

    def _prom_metric_names(self):
        return self.metric_names

    def _tempo_search(self, traceql, limit=20, lookback_s=3600):
        self.calls.append(("tempo", traceql))
        return self.traces

    def _http(self, url, method="GET", body=None, headers=None, timeout=20.0):
        self.calls.append(("http", url))
        if "/api/ds/query" in url:
            return 200, json.dumps({"results": self.grafana}).encode()
        if "/api/traces/" in url:
            return 200, json.dumps(self.traced.get(url.rsplit("/", 1)[-1], {})).encode()
        raise AssertionError("unexpected request: " + url)

    @classmethod
    def for_module(cls, module, **kwargs):
        fake = cls(**kwargs)
        fake.module = module
        return fake
