"""The inbox: working out a downloaded file's source, filing it, and learning from your choices."""

import json
import zipfile

from worldmodel_contract import inbox, upkeep


def _home(tmp_path, monkeypatch, **settings):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    (tmp_path / "user").mkdir(parents=True)
    (tmp_path / "user" / "settings.json").write_text(json.dumps({"inbox_downloads": False, **settings}))
    (tmp_path / "manual").mkdir()
    info = {"powell_thyne": {"keeps_files": False}, "nz_election_turnout": {"keeps_files": True}, "emdat": {"keeps_files": False},
            "un_vetoes": {"keeps_files": False}, "wto_disputes": {"keeps_files": False}}
    (tmp_path / "manual" / "_sources.json").write_text(json.dumps(info))
    return tmp_path


def test_shape():
    assert inbox.shape("pt_20251001 (2).CSV") == "pt_#.csv"
    assert inbox.shape("Data Export.xlsx") == "data_export.xlsx"


def test_files_by_pattern_and_old_files_moved(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    old = home / "manual" / "powell_thyne"
    old.mkdir()
    (old / "pt_20240101.csv").write_text("a")
    box = inbox.inbox_dir(home)
    box.mkdir()
    (box / "pt_20251001.csv").write_text("b")
    got = inbox.file_all(home)
    assert [e["source_id"] for e in got["filed"]] == ["powell_thyne"]
    assert (old / "pt_20251001.csv").read_text() == "b"
    assert (old / "old" / "pt_20240101.csv").exists()  # one-file source: the older file moved aside, not deleted
    assert not (box / "pt_20251001.csv").exists()


def test_learns_from_folders_and_choices(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    (home / "manual" / "emdat").mkdir()
    (home / "manual" / "emdat" / "disasters_2024.xlsx").write_text("x")
    box = inbox.inbox_dir(home)
    box.mkdir()
    (box / "disasters_2025.xlsx").write_text("y")  # same shape as a file already loaded for emdat
    (box / "mystery thing.csv").write_text("z")    # unknown: waits for you
    got = inbox.file_all(home)
    assert [e["source_id"] for e in got["filed"]] == ["emdat"]
    assert [w["name"] for w in got["waiting"]] == ["mystery thing.csv"]
    inbox.assign("mystery thing.csv", "un_vetoes", home)
    assert (home / "manual" / "un_vetoes" / "mystery thing.csv").exists()
    (box / "mystery thing.csv").write_text("again")  # named the same: now known
    assert inbox.Recogniser(home).guess(box / "mystery thing.csv")["source_id"] == "un_vetoes"


def test_saved_page_matched_by_address(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    box = inbox.inbox_dir(home)
    box.mkdir()
    (box / "Some page.html").write_text("<!-- saved from url=(0060)https://www.wto.org/english/tratop_e/dispu_e/dispu_status_e.htm -->\n<html></html>")
    g = inbox.Recogniser(home).guess(box / "Some page.html")
    assert g["source_id"] == "wto_disputes" and g["sure"]


def test_downloads_copied_only_when_sure(tmp_path, monkeypatch):
    dl = tmp_path / "dl"
    dl.mkdir()
    home = _home(tmp_path / "h", monkeypatch, inbox_downloads=True, inbox_downloads_folder=str(dl))
    (dl / "pt_20251001.csv").write_text("b")
    (dl / "holiday photo.jpg").write_text("p")
    got = inbox.file_all(home)
    assert [e["source_id"] for e in got["filed"]] == ["powell_thyne"]
    assert (dl / "pt_20251001.csv").exists() and (dl / "holiday photo.jpg").exists()  # Downloads is never changed
    assert got["waiting"] == []
    assert inbox.file_all(home)["filed"] == []  # copied once only


def test_backup_keeps_your_files_only(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, backup_folder=str(tmp_path / "bk"), backup_keep=1)
    (home / "manual" / "emdat").mkdir()
    (home / "manual" / "emdat" / "a.xlsx").write_text("x")
    (home / "raw").mkdir()
    (home / "raw" / "big.zip").write_text("y")
    z = upkeep.backup(home, say=lambda *_: None)
    names = zipfile.ZipFile(z).namelist()
    assert "manual/emdat/a.xlsx" in names and "user/settings.json" in names and not any(n.startswith("raw") for n in names)
    assert len(upkeep.backups(root=home)) == 1


def test_backup_lists_key_names_but_not_their_values(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, backup_folder=str(tmp_path / "bk"))
    env = tmp_path / ".env"
    env.write_text("BRAVE_API_KEY=secret1\n# a comment\nACLED_PASSWORD = hunter2\nEMPTY_KEY=\n")
    monkeypatch.setattr(upkeep, "env_file", lambda: env)
    z = zipfile.ZipFile(upkeep.backup(home, say=lambda *_: None))
    assert ".env" not in z.namelist()
    names = z.read(".env.names").decode()
    assert "BRAVE_API_KEY=" in names and "ACLED_PASSWORD=" in names and "EMPTY_KEY was blank" in names
    assert "secret1" not in names and "hunter2" not in names
    z.close()
    s = {**upkeep.local.load_settings(home), "backup_keys": True}
    z = zipfile.ZipFile(upkeep.backup(home, s, to=tmp_path / "bk2", say=lambda *_: None))
    assert b"secret1" in z.read(".env")


def test_nightly_backups_hold_only_what_changed_and_restore_whole(tmp_path, monkeypatch):
    import os
    import time

    home = _home(tmp_path, monkeypatch, backup_folder=str(tmp_path / "bk"), backup_keep=1)
    d = home / "manual" / "emdat"
    d.mkdir(parents=True)
    (d / "a.xlsx").write_text("a1")
    (d / "gone.xlsx").write_text("g")
    full = upkeep.backup(home, say=lambda *_: None, changes=True)  # no backup yet: a full one
    assert not full.stem.endswith("-changes") and "manual/emdat/a.xlsx" in zipfile.ZipFile(full).namelist()
    time.sleep(1.1)
    (d / "b.xlsx").write_text("b")
    (d / "gone.xlsx").unlink()
    ch = upkeep.backup(home, say=lambda *_: None, changes=True)
    names = zipfile.ZipFile(ch).namelist()
    assert ch.stem.endswith("-changes") and "manual/emdat/b.xlsx" in names and "manual/emdat/a.xlsx" not in names
    assert [b["kind"] for b in upkeep.backups(root=home)] == ["changes", "full"]
    got = tmp_path / "back"
    upkeep.restore(ch.name, got, root=home)
    assert (got / "manual/emdat/a.xlsx").read_text() == "a1" and (got / "manual/emdat/b.xlsx").exists()
    assert not (got / "manual/emdat/gone.xlsx").exists()  # gone by then
    # a full one once the last full backup is older than backup_full_days; the old chain then goes (backup_keep 1)
    old = time.time() - 8 * 86400
    os.utime(full, (old, old))
    again = upkeep.backup(home, say=lambda *_: None, changes=True)
    assert not again.stem.endswith("-changes")
    assert [b["name"] for b in upkeep.backups(root=home)] == [again.name]


def test_scheduled_task_runs_nightly_and_wakes_only_if_asked(tmp_path):
    bat = tmp_path / "refresh.bat"
    x = upkeep.task_xml(bat, "daily", at="03:00", start_day="2026-12-11")
    assert "<StartBoundary>2026-12-11T03:00:00</StartBoundary>" in x and "<DaysInterval>1</DaysInterval>" in x
    assert "<Arguments>--nightly</Arguments>" in x and "<WakeToRun>false</WakeToRun>" in x
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in x  # a night missed runs when the PC is next on
    w = upkeep.task_xml(bat, "weekly", "sat", "04:30", wake=True, start_day="2026-12-11")
    assert "<Saturday />" in w and "<WakeToRun>true</WakeToRun>" in w
    import xml.dom.minidom
    xml.dom.minidom.parseString(x.replace('encoding="UTF-16"', 'encoding="UTF-8"').encode())


def test_nas_copy_weekly_with_gathered_history_and_a_safe_database_copy(tmp_path, monkeypatch):
    import sqlite3
    from datetime import datetime, timedelta

    nas = tmp_path / "nas"
    nas.mkdir()
    home = _home(tmp_path, monkeypatch, backup_folder=str(tmp_path / "bk"), nas_backup_folder=str(nas))
    monkeypatch.setattr(upkeep, "env_file", lambda: tmp_path / "no.env")
    (home / "manual" / "emdat").mkdir()
    (home / "manual" / "emdat" / "a.xlsx").write_text("x")
    (home / "live" / "planes").mkdir(parents=True)
    (home / "live" / "planes" / "2026-12-22.csv").write_text("icao,lat\n")
    (home / "forecasts").mkdir()
    con = sqlite3.connect(home / "forecasts" / "log.sqlite")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x)")
    con.execute("INSERT INTO t VALUES (42)")
    con.commit()  # still open, with its -wal file beside it, as while the app runs
    (home / "raw").mkdir()
    (home / "raw" / "big.zip").write_text("y")
    assert upkeep.nas_due(root=home)
    z = upkeep.nas_backup(home, say=lambda *_: None)
    con.close()
    assert z.parent == nas / "worldmodel" and not list(z.parent.glob("*.part"))
    names = zipfile.ZipFile(z).namelist()
    assert {"manual/emdat/a.xlsx", "user/settings.json", "live/planes/2026-12-22.csv", "forecasts/log.sqlite"} <= set(names)
    assert not any(n.startswith("raw") or n.endswith("-wal") for n in names)
    got = tmp_path / "back"
    upkeep.restore(z.name, got, root=home, folder=nas / "worldmodel")
    assert sqlite3.connect(got / "forecasts" / "log.sqlite").execute("SELECT x FROM t").fetchone() == (42,)
    # not due again for a week; the local backup folder is untouched
    assert not upkeep.nas_due(root=home) and upkeep.nas_backup(home, say=lambda *_: None) is None
    assert upkeep.nas_due(root=home, now=datetime.now() + timedelta(days=7))
    assert not (tmp_path / "bk").exists()


def test_nas_copy_says_when_the_nas_cannot_be_reached_and_stays_due(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, nas_backup_folder=str(tmp_path / "asleep"))
    try:
        upkeep.nas_backup(home, say=lambda *_: None)
        raise AssertionError("should have failed")
    except OSError as exc:
        assert "cannot be reached" in str(exc)
    st = upkeep.nas_state(home)
    assert st["error"] and not st.get("last_ok") and upkeep.nas_due(root=home)


def test_nas_folder_from_env_when_settings_leave_it_blank(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    env = tmp_path / ".env"
    env.write_text('BRAVE_API_KEY=x\nNAS_BACKUP_FOLDER="\\\\box\\Backups"\n')
    monkeypatch.setattr(upkeep, "env_file", lambda: env)
    monkeypatch.delenv("NAS_BACKUP_FOLDER", raising=False)
    assert upkeep.nas_root(upkeep.local.load_settings(home)) == "\\\\box\\Backups"
    assert upkeep.nas_root({**upkeep.local.load_settings(home), "nas_backup_folder": "Z:\\copies"}) == "Z:\\copies"
