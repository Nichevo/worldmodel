"""Timetables: when each group is due, release days, moving a source, and the hourly Windows task."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from worldmodel_contract import timetables as tt
from worldmodel_contract import upkeep

NZ = timezone(timedelta(hours=13))


def test_hourly_and_daily():
    now = datetime(2026, 12, 15, 10, 30, tzinfo=NZ)
    assert tt.next_run({"every": "hourly"}, None, now) == now
    assert tt.next_run({"every": "hourly"}, (now - timedelta(minutes=55)).isoformat(), now) <= now
    assert tt.next_run({"every": "hourly"}, (now - timedelta(minutes=20)).isoformat(), now) > now
    # daily at 06:00: run at 07:00 today means the next is tomorrow 06:00
    nxt = tt.next_run({"every": "daily", "at": "06:00"}, datetime(2026, 12, 15, 7, tzinfo=NZ).isoformat(), now)
    assert nxt == datetime(2026, 12, 16, 6, tzinfo=NZ)
    # last ran yesterday: due (today's 06:00 has passed)
    assert tt.next_run({"every": "daily", "at": "06:00"}, datetime(2026, 12, 14, 7, tzinfo=NZ).isoformat(), now) <= now


def test_weekly_monthly_and_schedule():
    now = datetime(2026, 12, 15, 10, tzinfo=NZ)  # Tuesday
    last_sun = datetime(2026, 12, 13, 3, tzinfo=NZ)
    assert tt.next_run({"every": "weekly", "day": "sun", "at": "03:00"}, (last_sun + timedelta(minutes=5)).isoformat(), now) == \
        last_sun + timedelta(days=7)
    assert tt.next_run({"every": "monthly", "at": "03:00"}, datetime(2026, 11, 1, 4, tzinfo=NZ).isoformat(), now) <= now
    assert tt.next_run({"every": "monthly", "at": "03:00"}, datetime(2026, 12, 1, 4, tzinfo=NZ).isoformat(), now) == \
        datetime(2027, 1, 1, 3, tzinfo=NZ)
    assert tt.next_run({"every": "schedule"}, None, now, {"on": False}) is None
    assert tt.next_run({"every": "off"}, None, now) is None


def test_due_groups_and_runs():
    now = datetime(2026, 12, 15, 10, tzinfo=NZ)
    d = {"groups": {}, "runs": {}, "moved": {}}
    due = tt.due_groups(d, now, {"on": True, "often": "daily", "time": "03:00"})
    assert {"live", "everything", "big", "zones", "fields", "releases"} <= set(due)
    for g in ("live", "everything", "big", "fields"):
        tt.note_run(d, g, now, "ok")
    later = now + timedelta(minutes=30)
    assert set(tt.due_groups(d, later, {"on": True, "often": "daily", "time": "03:00"})) == {"zones", "releases"}


def test_release_days_and_groups():
    cal = [{"country": "NZL", "title": "CPI", "date": "2026-12-14"}, {"country": "USA", "title": "Jobs", "date": "2026-12-01"}]
    due, names = tt.release_sources(date(2026, 12, 15), cal, {"statsnz", "rbnz", "us_unemployment"})
    assert due == {"statsnz", "rbnz"} and names == ["NZL: CPI"]
    assert tt.default_group("x", 1, 0, set()) == "live"
    assert tt.default_group("x", 30, 300 * 1024 ** 2, set()) == "big"
    assert tt.default_group("statsnz", 30, 0, {"statsnz"}) == "releases"
    d = tt.move({"moved": {}}, "rbnz", "live")
    assert tt.group_of(d, "rbnz", 7, 0, {"rbnz"}) == "live"
    with pytest.raises(ValueError):
        tt.move(d, "rbnz", "zones")
    with pytest.raises(ValueError):
        tt.set_group(d, "live", at="25:00")


def test_hourly_task_runs_due_hidden():
    xml = upkeep.task_xml(Path("D:/wm/refresh.bat"), hourly=True, start_day="2026-12-15")
    assert "<Interval>PT1H</Interval>" in xml and "conhost.exe" in xml and "--headless" in xml and "--due --nightly" in xml
    plain = upkeep.task_xml(Path("D:/wm/refresh.bat"), hourly=True, hidden=False, start_day="2026-12-15")
    assert "conhost" not in plain and "--due --nightly" in plain
    old = upkeep.task_xml(Path("D:/wm/refresh.bat"), "daily", at="03:00", start_day="2026-12-15")
    assert "PT1H" not in old and "<Arguments>--nightly</Arguments>" in old
