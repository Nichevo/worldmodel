"""The .bat scripts have none of the mistakes that only show on Windows (scripts/check_bat.py)."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_bat", ROOT / "scripts" / "check_bat.py")
check_bat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_bat)


def test_repo_bat_scripts_pass():
    assert check_bat.main([]) == 0


def test_catches_a_variable_set_and_used_in_one_block(tmp_path):
    bad = tmp_path / "bad.bat"
    bad.write_text('@echo off\nif "%1"=="" (\n  call scripts\\find-conda.bat\n  call "%CONDA_BAT%" activate worldmodel\n)\n'
                   'set X=1\necho %X%\nif 1==1 (\n  set "Y=2"\n  echo %Y%\n)\n')
    found = check_bat.problems(bad)
    assert [f.split(":")[1] for f in found] == ["4", "10"]
