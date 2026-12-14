"""refresh --due: only the timetables whose time has come, no rebuild when nothing is new."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from worldmodel_contract import timetables as tt
from worldmodel_data import cli, manual
from worldmodel_data.config import paths
from worldmodel_data.connectors import CONNECTORS

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "var"))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    built = []
    monkeypatch.setattr(cli, "_build_and_log", lambda allow_shrink, record, force=True: built.append(record))
    monkeypatch.setattr(cli, "CONNECTORS", {"emdat": CONNECTORS["emdat"]})
    return tmp_path / "var", built


def test_due_runs_once_then_waits(home):
    root, built = home
    d = manual.folder(paths(), "emdat")
    d.mkdir(parents=True)
    shutil.copy(FIX / "emdat" / "public_emdat_custom_request_2025-06-01_test.xlsx", d)
    out = CliRunner().invoke(cli.app, ["refresh", "--due"])
    assert out.exit_code == 0, out.output
    assert "Timetables due" in out.output and built and built[0]["timetables"]
    kept = tt.load(root)
    assert kept["seen"] == {"emdat": "everything"} and "everything" in kept["runs"]
    out = CliRunner().invoke(cli.app, ["refresh", "--due"])  # straight after: nothing is due
    assert out.exit_code == 0, out.output
    assert "No source timetable is due" in out.output and len(built) == 1


def test_due_waits_while_another_refresh_runs(home, monkeypatch):
    monkeypatch.setattr(cli, "_refresh_running", lambda p: True)
    out = CliRunner().invoke(cli.app, ["refresh", "--due"])
    assert out.exit_code == 0 and "Another refresh is running" in out.output
