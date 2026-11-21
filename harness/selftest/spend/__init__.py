"""The properties of `summary.spend`, one line each (group:

    py -3 serve.py --selftest-spend

Synthetic rows and a fixed "today" keep the check independent of the live log:
the arithmetic is what is being tested, not the data of the day. The live price
file is used when it is readable, because the day rates must be the owner's own
entries; a fixed price file stands in when it is absent.

The group is split where the block already separates its concerns:

* `spend_days.py`  - properties 1-10b: the day totals, the subscription and the
  shared list of dates;
* `spend_year.py`  - properties 11-18: the activity year;
* `spend_guards.py` - properties 10.7-10.14: split sessions, the outlier guard,
  the estimate and the `range` contract.

`_common.py` holds the fixture every property is written against: one synthetic
price file, one `task()` row and the two session shapes.
"""
from harness.selftest.spend._common import close, fixture
from harness.selftest.spend.spend_days import check_days
from harness.selftest.spend.spend_guards import check_guards
from harness.selftest.spend.spend_year import check_year


def _report(failures, ok, name, text):
    if not ok:
        failures[0] += 1
    print("%s %-16s %-22s %s" % ("[ok]  " if ok else "[fail]", "spend", name, text))


def spend(live_pricing=None):
    """The properties of `summary.spend` and `summary.activity`, one line each."""
    failures = [0]
    report = lambda ok, name, text: _report(failures, ok, name, text)
    data = fixture(live_pricing)
    check_days(data, report, close)
    check_year(data, report, close)
    check_guards(data, report, close)
    if failures[0]:
        import sys
        print("SELFTEST-SPEND failed: %d propert(ies)" % failures[0], file=sys.stderr)
    return failures[0]
