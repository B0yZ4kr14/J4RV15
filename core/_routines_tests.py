"""Tests for core/routines/rules.py - run: python core/_routines_tests.py

Every answer is "the first moment strictly after this one", so a rule that
never fires is a rule the scheduler silently drops. The window that crosses
midnight is the one a person actually writes: "every night, from 10pm to 2am".
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.routines import rules as R  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def fires(rule, after, limit=200):
    """Every moment the rule fires after `after`, walking forward."""
    out = []
    t = after
    for _ in range(limit):
        nxt = R.next_fire(rule, t)
        if nxt is None:
            break
        out.append(nxt)
        t = nxt
    return out


def first(rule, after, count):
    """The first `count` moments the rule fires after `after`."""
    return fires(rule, after)[:count]


TZ = None
MON = datetime(2026, 12, 7, 0, 0)          # a Monday
ALL = [1, 2, 3, 4, 5, 6, 7]

# ── the time of day ─────────────────────────────────────────────────────────
check("a time of day is read", R.parse_hhmm("08:30") == (8, 30))
check("a time of day without minutes", R.parse_hhmm("9") == (9, 0))
check("a time of day with a dot", R.parse_hhmm("21.05") == (21, 5))
check("a time of day is written back", R.hhmm("8:5") == "08:05")
for bad in ("24:00", "12:60", "-1:00", "abc", "", None):
    try:
        R.parse_hhmm(bad)
        check(f"'{bad}' is not a time of day", False, "no error raised")
    except ValueError:
        check(f"'{bad}' is not a time of day", True)

# ── the days ────────────────────────────────────────────────────────────────
check("no days means every day", R.parse_days(None) == ALL)
check("days are read from a list", R.parse_days([3, 1]) == [1, 3])
check("days are ISO numbers", R.parse_days([1]) == [1])
try:
    R.parse_days([9, 0])
    check("an impossible day is refused", False, "no error raised")
except ValueError:
    check("an impossible day is refused", True)
try:
    R.parse_days("Monday, Friday")
    check("a day name is refused - a name is a word in one language", False, "no error raised")
except ValueError:
    check("a day name is refused - a name is a word in one language", True)

# ── a one-off ───────────────────────────────────────────────────────────────
ts = datetime(2026, 12, 7, 9, 0).timestamp()
once = {"type": "once", "at_ts": ts}
check("a one-off fires at its moment", R.next_fire(once, MON) == datetime(2026, 12, 7, 9, 0))
check("a one-off does not fire twice", R.next_fire(once, datetime(2026, 12, 7, 9, 0)) is None)
check("a one-off in the past is over", R.next_fire(once, datetime(2026, 12, 8, 0, 0)) is None)

# ── every week ──────────────────────────────────────────────────────────────
weekly = {"type": "weekly", "time": "08:30", "days": [1, 3, 5]}
got = R.next_fire(weekly, MON)
check("a weekly rule fires on the next day it allows", got == datetime(2026, 12, 7, 8, 30), got)
got = R.next_fire(weekly, datetime(2026, 12, 7, 9, 0))
check("a weekly rule that has passed waits for its day", got == datetime(2026, 12, 9, 8, 30), got)
check("a weekly rule fires on each of its days",
      [d.strftime("%a") for d in first(weekly, MON, 3)] == ["Mon", "Wed", "Fri"],
      first(weekly, MON, 3))

# ── every month ─────────────────────────────────────────────────────────────
monthly = {"type": "monthly", "day": 31, "time": "09:00"}
got = R.next_fire(monthly, MON)
check("a monthly rule fires on the 31st", got == datetime(2026, 12, 31, 9, 0), got)
feb = R.next_fire(monthly, datetime(2027, 1, 31, 9, 0))
check("a monthly rule lands on the last day of a short month", feb == datetime(2027, 2, 28, 9, 0), feb)

# ── an interval inside one day ──────────────────────────────────────────────
day = {"type": "interval", "minutes": 60, "start": "09:00", "end": "17:00", "days": ALL}
got = R.next_fire(day, MON)
check("an interval starts at its window", got == datetime(2026, 12, 7, 9, 0), got)
got = R.next_fire(day, datetime(2026, 12, 7, 9, 30))
check("an interval that has passed waits for the next step", got == datetime(2026, 12, 7, 10, 0), got)
got = R.next_fire(day, datetime(2026, 12, 7, 16, 30))
check("an interval fires on the step at the end of the window", got == datetime(2026, 12, 7, 17, 0), got)
got = R.next_fire(day, datetime(2026, 12, 7, 17, 30))
check("an interval past its window waits for tomorrow", got == datetime(2026, 12, 8, 9, 0), got)
check("an interval fires every hour inside the window",
      [d.hour for d in first(day, MON, 9)] == [9, 10, 11, 12, 13, 14, 15, 16, 17],
      first(day, MON, 9))

# ── an interval whose window crosses midnight ───────────────────────────────
# "every night, from 10pm to 2am" - the window belongs to the day it starts.
night = {"type": "interval", "minutes": 60, "start": "22:00", "end": "02:00", "days": ALL}
got = R.next_fire(night, datetime(2026, 12, 7, 21, 0))
check("a window that crosses midnight fires at its start", got == datetime(2026, 12, 7, 22, 0), got)
got = R.next_fire(night, datetime(2026, 12, 7, 23, 30))
check("a window that crosses midnight fires after midnight", got == datetime(2026, 12, 8, 0, 0), got)
got = R.next_fire(night, datetime(2026, 12, 8, 1, 30))
check("a window that crosses midnight still fires in the small hours", got == datetime(2026, 12, 8, 2, 0), got)
got = R.next_fire(night, datetime(2026, 12, 8, 2, 30))
check("a window that crosses midnight waits for the next evening", got == datetime(2026, 12, 8, 22, 0), got)

night30 = {"type": "interval", "minutes": 30, "start": "22:00", "end": "02:00", "days": ALL}
got = R.next_fire(night30, datetime(2026, 12, 8, 1, 0))
check("a half-hourly window keeps its step after midnight", got == datetime(2026, 12, 8, 1, 30), got)
got = R.next_fire(night30, datetime(2026, 12, 8, 1, 45))
check("a half-hourly window ends at its end", got == datetime(2026, 12, 8, 2, 0), got)

# the window belongs to the day it starts: Monday's evening runs into Tuesday
night_mon = {"type": "interval", "minutes": 60, "start": "22:00", "end": "02:00", "days": [1]}
got = R.next_fire(night_mon, datetime(2026, 12, 8, 1, 0))
check("a window that crosses midnight belongs to the day it starts",
      got == datetime(2026, 12, 8, 2, 0), got)
got = R.next_fire(night_mon, datetime(2026, 12, 8, 2, 30))
check("a night-only rule waits for the next Monday evening",
      got == datetime(2026, 12, 14, 22, 0), got)

# and it does not fire on a night that is not in the list
got = R.next_fire(night_mon, datetime(2026, 12, 9, 21, 0))
check("a window that crosses midnight skips the days it does not allow",
      got == datetime(2026, 12, 14, 22, 0), got)

check("a window that crosses midnight keeps firing all night",
      [d.strftime("%H:%M") for d in first(night, datetime(2026, 12, 7, 21, 0), 5)]
      == ["22:00", "23:00", "00:00", "01:00", "02:00"],
      first(night, datetime(2026, 12, 7, 21, 0), 5))

# ── how a rule is described ─────────────────────────────────────────────────
check("a one-off is described", "once at" in R.describe_rule(once, TZ))
check("a weekly rule is described", "08:30" in R.describe_rule(weekly, TZ))
check("a monthly rule is described", "day 31" in R.describe_rule(monthly, TZ))
check("an interval is described", "22:00-02:00" in R.describe_rule(night, TZ))
check("the days are described", "Mon" in R.describe_rule(weekly, TZ))

# ── what the model asks for ─────────────────────────────────────────────────
rule = R.rule_from_args({"every_minutes": 30, "between": "22:00-02:00"}, TZ)
check("a tool call becomes an interval rule", rule["type"] == "interval", rule)
check("the tool call keeps its window", rule["start"] == "22:00" and rule["end"] == "02:00", rule)
check("the tool call keeps its step", rule["minutes"] == 30, rule)
got = R.next_fire(rule, datetime(2026, 12, 7, 21, 0))
check("the rule the model builds fires", got == datetime(2026, 12, 7, 22, 0), got)

rule = R.rule_from_args({"every_minutes": 30}, TZ)
check("an interval without a window is the whole day",
      rule["start"] == "00:00" and rule["end"] == "23:59", rule)
rule = R.rule_from_args({"time": "08:30", "days": [1, 5]}, TZ)
check("a time becomes a weekly rule", rule["type"] == "weekly" and rule["days"] == [1, 5], rule)
rule = R.rule_from_args({"monthly_day": 15, "time": "09:00"}, TZ)
check("a day of the month becomes a monthly rule", rule["type"] == "monthly", rule)
rule = R.rule_from_args({"at": "2026-12-24 18:00"}, TZ)
check("a date becomes a one-off", rule["type"] == "once", rule)
try:
    R.rule_from_args({"every_minutes": 1}, TZ)
    check("a step under five minutes is refused", False, "no error raised")
except ValueError as e:
    check("a step under five minutes is refused", "at least 5" in str(e), str(e))
try:
    R.rule_from_args({"monthly_day": 15}, TZ)
    check("a monthly rule without a time is refused", False, "no error raised")
except ValueError:
    check("a monthly rule without a time is refused", True)
try:
    R.rule_from_args({}, TZ)
    check("a rule with no time is refused", False, "no error raised")
except ValueError:
    check("a rule with no time is refused", True)

# ── the answer is always strictly after ─────────────────────────────────────
check("the answer is never the moment itself",
      all(R.next_fire(day, t) > t for t in (MON, datetime(2026, 12, 7, 9, 0))))
check("a night rule still fires later the same night",
      R.next_fire({"type": "interval", "minutes": 60, "start": "22:00", "end": "02:00",
                   "days": [1]}, datetime(2026, 12, 7, 3, 0))
      == datetime(2026, 12, 7, 22, 0))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
