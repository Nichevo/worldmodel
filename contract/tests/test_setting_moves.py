import json

from worldmodel_contract import local


def _home(tmp_path, monkeypatch, saved):
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    (tmp_path / "user").mkdir()
    if saved is not None:
        (tmp_path / "user" / "settings.json").write_text(json.dumps(saved))
    return tmp_path


def test_old_default_budget_raised_once(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, {"disk_limit_gb": 100.0, "numbeo_daily": 7})
    assert local.apply_setting_moves(home) == ["disk_limit_gb"]
    s = local.load_settings(home)
    assert s["disk_limit_gb"] == 200 and s["numbeo_daily"] == 7
    # Set back to 100 by hand afterwards: not changed again.
    (home / "user" / "settings.json").write_text(json.dumps({"disk_limit_gb": 100.0}))
    assert local.apply_setting_moves(home) == []
    assert local.load_settings(home)["disk_limit_gb"] == 100


def test_own_budget_kept(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, {"disk_limit_gb": 150})
    assert local.apply_setting_moves(home) == []
    assert local.load_settings(home)["disk_limit_gb"] == 150


def test_nothing_saved_uses_new_default(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, None)
    assert local.apply_setting_moves(home) == []
    assert local.load_settings(home)["disk_limit_gb"] == 200
