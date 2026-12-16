"""The map's starter layouts (app/web/lib/starters.ts) name indicators by id: each must still be made by a source,
so a renamed indicator cannot quietly leave a starter blank. (Layers are named by id there and checked by the type checker.)"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STARTERS = ROOT / "app" / "web" / "lib" / "starters.ts"


def _named() -> set[str]:
    text = STARTERS.read_text(encoding="utf-8")
    ids = set(re.findall(r'\b(?:map|chart)\("([a-z0-9_]+)"', text))
    ids |= set(re.findall(r'indicator: "([a-z0-9_]+)"', text))
    for group in re.findall(r'\[((?:"[a-z0-9_]+",?\s*)+)\]\.map\(\(indicator\)', text):
        ids |= set(re.findall(r'"([a-z0-9_]+)"', group))
    for cols in re.findall(r'cols: \[([^\]]*)\]', text):
        ids |= set(re.findall(r'"([a-z0-9_]+)"', cols))
    for xy in re.findall(r'xy: "([^"]*)"', text):
        ids |= {p for p in xy.split(",")[:2] if p}
    return {i for i in ids if i != "none" and not i.startswith("sec__")}


def test_starter_indicators_exist():
    named = _named()
    assert len(named) > 25  # the patterns still find them
    code = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                     for base in (ROOT / "data", ROOT / "contract") for p in base.rglob("*")
                     if p.suffix in (".py", ".yaml", ".yml", ".sql") and "tests" not in p.parts)
    missing = sorted(i for i in named if f'"{i}"' not in code and f"'{i}'" not in code and f" {i}:" not in code and f"{i}," not in code)
    assert not missing, f"starter layouts name indicators no source makes: {missing}"


def test_starters_named_once_and_grouped():
    text = STARTERS.read_text(encoding="utf-8")
    names = re.findall(r'^  make\("([^"]+)"', text, re.M)
    assert len(names) == len(set(names)) and len(names) >= 60
    groups = re.findall(r'^  make\("[^"]+", \[([^\]]+)\]', text, re.M)
    assert len(groups) == len(names)
    known = set(re.findall(r'\{ id: "([a-z]+)", label:', text))
    for g in groups:
        assert set(re.findall(r'"([a-z]+)"', g)) <= known


def test_every_group_has_twelve():
    text = STARTERS.read_text(encoding="utf-8")
    known = re.findall(r'\{ id: "([a-z]+)", label:', text)
    counts = {g: 0 for g in known}
    for g in re.findall(r'^  make\("[^"]+", \[([^\]]+)\]', text, re.M):
        for x in re.findall(r'"([a-z]+)"', g):
            counts[x] += 1
    thin = {g: n for g, n in counts.items() if n < 12}
    assert not thin, f"starter groups with fewer than 12 layouts: {thin}"
