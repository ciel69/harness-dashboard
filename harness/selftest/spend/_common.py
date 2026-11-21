"""The fixture every `spend` property is written against.

One synthetic price file (or the live one when it is readable), one `task()` row
builder and the two session shapes. The window is four fixed days and "today" is
the last of them, so neither the arithmetic nor the labels depend on the day the
check runs.
"""
from harness.selftest.support import SourceCache, load_pricing


def fixture(live_pricing=None):
    """The price file, the four-day window and the row builders."""
    pricing = live_pricing or {
        "tiers": [{"id": "synthetic", "credits": 1000, "usd": 20,
                   "validFrom": "2026-01-01", "usdPerCredit": 0.02}],
        "fx": [{"rubPerUsd": 82.2281, "validFrom": "2026-01-01"}],
        "subscriptions": [{"id": "codex", "name": "Codex CLI", "usd": 20,
                           "period": "month", "validFrom": "2026-01-01",
                           "activeUntil": None}],
    }
    fx = max(pricing["fx"], key=lambda item: item["validFrom"])["rubPerUsd"]
    data = {
        "pricing": pricing,
        "fx": fx,
        "no_subs": dict(pricing, subscriptions=[]),
        "today": "2026-11-19",
        "dates": ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"],
    }

    def task(key, day, work, gates=0.0, credits=None, model="", outcome="active",
             gate_evidence=None):
        row = {"key": key, "repo": "synthetic", "task": key, "outcome": outcome,
               "costReported": 1, "costRub": work + gates, "costWorkRub": work,
               "costGateRoutineRub": gates, "costGateDeepRub": 0.0,
               "credits": credits, "model": model,
               "createdAt": day + "T10:00:00Z",
               "createdAtParsed": day + "T10:00:00+00:00"}
        if gate_evidence:
            row["currencyEvidence"] = gate_evidence
        return row

    def session(key, day, cost, provider, currency, requests=10, repo="synthetic"):
        return {"key": key, "kind": "session", "at": day, "repo": repo, "provider": provider,
                "currency": currency, "priced": True, "costRub": cost,
                "requests": requests}

    def split_session(key, day, cost, provider, currency, parts, unreconciled=0.0):
        row = session(key, day, cost, provider, currency)
        row["parts"] = parts
        row["unreconciled"] = unreconciled
        row["mixed"] = bool(unreconciled)
        return row

    data["task"] = task
    data["session"] = session
    data["split_session"] = split_session
    return data


def close(a, b, tolerance=0.01):
    """True when two money values agree, None included."""
    return (a is None and b is None) or (
        a is not None and b is not None and abs(a - b) <= tolerance)


def live_price(paths):
    """The owner's price file, or None when the path is absent or unreadable."""
    if not paths.get("pricing"):
        return None
    return load_pricing(SourceCache(), paths["pricing"])[0]
