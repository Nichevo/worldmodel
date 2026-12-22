"""New downloads compared with the last one: renamed columns, changed units, holding back (layout.py)."""

import json
import zipfile

import openpyxl
import pytest

from worldmodel_contract import local, source_changes
from worldmodel_data import layout
from worldmodel_data.config import Paths
from worldmodel_data.connectors.base import Connector
from worldmodel_data.vintage_store import VintageStore

COUNTRIES = ("NZL", "AUS", "GBR", "USA", "FRA")
YEARS = range(2010, 2020)


def table(value="value", unit="kt", factor=1.0, rows=COUNTRIES, extra="", bump=0.0) -> str:
    out = [f"country,year,unit,{value}" + (",note" if extra else "")]
    for i, c in enumerate(rows, 1):
        out += [f"{c},{y},{unit},{(i * 100 + y - 2000) * factor + bump * i}" + (f",{extra}" if extra else "") for y in YEARS]
    return "\n".join(out) + "\n"


class Coal(Connector):
    source_id = "coal_test"
    text = ""

    def default_release(self, fetched_at):
        return "2026"

    def release_from_files(self, files):
        return None

    def download(self, raw_dir, release):
        (raw_dir / "coal.csv").write_text(self.text)
        return "https://example.org/coal.csv"

    def stage(self, con, raw_dir, release, vintage):
        # Reads "value" by name; a file without it gives nothing for the figure, only the count of rows.
        cols = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_csv('{(raw_dir / 'coal.csv').as_posix()}')").fetchall()]
        f = (raw_dir / "coal.csv").as_posix()
        one = f"""SELECT 'coal_test' AS source_id, '{vintage}' AS vintage, 'iso3' AS scheme, country AS source_code,
            '{{}}' AS indicator_id, make_date(CAST(year AS INTEGER), 1, 1) AS period_start, 'A' AS freq, '' AS breakdown,
            'central' AS variant, {{}} AS value, 'E' AS status FROM read_csv('{f}')"""
        q = one.format("coal_rows", "year")
        return q + (" UNION ALL " + one.format("coal_out", "value") if "value" in cols else "")


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    from datetime import datetime, timedelta, timezone

    from worldmodel_data.connectors import base

    clock = [datetime(2026, 1, 1, tzinfo=timezone.utc)]

    def tick():
        clock[0] += timedelta(days=1)
        return clock[0]

    monkeypatch.setattr(base, "now_utc", tick)
    return VintageStore(Paths(tmp_path))


def get(store, text, cls=Coal):
    c = cls()
    c.text = text
    return c.ingest(store)


def test_same_layout_says_nothing(store):
    get(store, table())
    m, new = get(store, table(bump=0.5))
    assert new and not m.held
    assert source_changes.changed(store.paths.home) == []


def test_unit_change_is_held_back_then_let_through(store):
    home = store.paths.home
    first, _ = get(store, table())
    m, _ = get(store, table(unit="t", factor=1000))
    assert m.held and "1,000 times larger" in m.held["why"][0]
    assert store.latest("coal_test").vintage == first.vintage == local.latest_vintage("coal_test", home)
    assert store.latest("coal_test", held=True).vintage == m.vintage
    (c,) = source_changes.changed(home)
    assert c["held"] and c["units"] == ["unit in coal.csv: kt is gone and t is new"]

    again, new = get(store, table(unit="t", factor=1000))  # the same file at the next refresh: still held, not stored twice
    assert not new and again.held and again.vintage == m.vintage

    source_changes.let_through("coal_test", home)
    assert store.latest("coal_test").vintage == m.vintage
    assert source_changes.changed(home) == []
    with pytest.raises(ValueError):
        source_changes.let_through("coal_test", home)
    after, _ = get(store, table(unit="t", factor=1000, bump=1))  # compared with the one let through
    assert not after.held


def test_a_good_download_after_a_held_one_clears_it(store):
    get(store, table())
    get(store, table(factor=1000))
    m, _ = get(store, table(bump=0.5))
    assert not m.held and store.latest("coal_test").vintage == m.vintage
    assert source_changes.changed(store.paths.home) == []


def test_renamed_column_that_empties_a_figure_is_held(store):
    get(store, table())
    m, _ = get(store, table(value="values"))
    assert m.held and m.held["why"] == ["coal_out: 0 rows, 50 before"]
    (c,) = source_changes.changed(store.paths.home)
    assert c["gone"] == ["column 'value' is gone in coal.csv, perhaps now 'values'"] and not c["added"]


def test_extra_column_goes_live_unnoticed_and_a_lost_one_is_listed(store):
    get(store, table())
    m, _ = get(store, table(extra="x"))
    assert not m.held and source_changes.changed(store.paths.home) == []
    m, _ = get(store, table(bump=1))
    assert not m.held
    (c,) = source_changes.changed(store.paths.home)
    assert not c["held"] and c["gone"] == ["column 'note' is gone in coal.csv"]
    source_changes.mark_seen("coal_test", store.paths.home)
    assert source_changes.changed(store.paths.home) == []


def test_fewer_countries_alone_is_left_to_the_shrinkage_check(store):
    get(store, table())
    m, _ = get(store, table(rows=COUNTRIES[:1]))
    assert not m.held


def test_an_index_may_be_rebased(store, monkeypatch):
    monkeypatch.setattr(layout, "_units_of", lambda s, m: {"coal_out": "index, 2015 = 100"})
    get(store, table())
    m, _ = get(store, table(factor=0.5))
    assert not m.held
    (c,) = source_changes.changed(store.paths.home)
    assert c["rebased"] == ["coal_out: old values are now 2 times smaller"]


def test_settings_switch_it_off(store, monkeypatch):
    monkeypatch.setattr(layout.local, "load_settings", lambda home=None: {"layout_check": True, "layout_hold": False})
    get(store, table())
    m, _ = get(store, table(factor=1000))
    assert not m.held
    assert source_changes.changed(store.paths.home)[0]["why"]
    monkeypatch.setattr(layout.local, "load_settings", lambda home=None: {"layout_check": False})
    m, _ = get(store, table(factor=5))
    assert not m.held


def test_a_changed_loader_is_not_a_changed_source(store):
    class Newer(Coal):
        stage_version = 2

    get(store, table())
    m, _ = get(store, table(factor=1000), Newer)  # figures from another version of the code: not comparable
    assert not m.held


def test_restaging_with_a_fixed_loader_looks_again(store):
    get(store, table())
    held, _ = get(store, table(value="values"))
    assert held.held

    class Fixed(Coal):
        stage_version = 2

        def stage(self, con, raw_dir, release, vintage):
            f = raw_dir / "coal.csv"
            f.write_text(f.read_text().replace(",values", ",value"))
            return super().stage(con, raw_dir, release, vintage)

    for m in store.manifests(held=True):
        Fixed().restage(store, m)
    assert store.latest("coal_test").vintage == held.vintage


def test_pruning_never_takes_the_live_copy(store):
    class Few(Coal):
        keep_vintages = 1

    first, _ = get(store, table(), Few)
    get(store, table(factor=1000), Few)
    last, _ = get(store, table(factor=2000), Few)
    assert [m.vintage for m in store.manifests(held=True)] == [first.vintage, last.vintage]


def test_free_space_keeps_the_download_in_use(store):
    first, _ = get(store, table())
    for f in (1000, 2000, 3000):
        get(store, table(factor=f))
    offered = {f["path"] for f in local.freeable_raw(store.paths.home, keep=2)}
    assert first.raw_dir.replace("\\", "/") not in offered and len(offered) == 1


def test_shape_reads_zips_workbooks_and_json(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    with zipfile.ZipFile(raw / "all_2025.zip", "w") as z:
        z.writestr("Data 2025.csv", "Title of the table\n\nCode;Name;2024;2025\nNZL;New Zealand;1;2\nAUS;Australia;3;4\n")
    wb = openpyxl.Workbook()
    wb.active.title = "Table 1"
    for r in (["Coal output"], [], ["Country", "Year", "Mt"], ["NZL", 2020, 3], ["AUS", 2020, 4]):
        wb.active.append(r)
    wb.save(raw / "book.xlsx")
    (raw / "a.json").write_text(json.dumps({"data": [{"date": "x", "obs": {"value": 1}}]}))
    (raw / "page.html").write_text("<html></html>")
    (raw / "plain.csv").write_text("1,2,3\n4,5,6\n")
    got = layout.shape(raw)["files"]
    assert got["all_#.zip/Data #.csv"]["columns"] == ["Code", "Name", "#"]
    assert got["book.xlsx"]["sheets"] == {"Table #": ["Country", "Mt", "Year"]}
    assert got["a.json"]["columns"] == ["data", "data.date", "data.obs", "data.obs.value"]
    assert got["page.html"] == {} and got["plain.csv"] == {"columns": []}


def test_next_years_file_is_the_same_file():
    a = {"files": {layout._name("d_2024.csv"): {"columns": [layout._name("v 2024")]}}}
    b = {"files": {layout._name("d_2025.csv"): {"columns": [layout._name("v 2025")]}}}
    assert layout.compare(a, b) == {"gone": [], "added": [], "units": []}


def test_optional_json_fields_and_the_apps_own_files_are_not_columns(tmp_path):
    (tmp_path / "progress.json").write_text('{"server": 1}', encoding="utf-8")
    rows = [{"id": i, **({"frequency": 50} if i == 3 else {})} for i in range(20)]
    (tmp_path / "sites.json").write_text(json.dumps({"elements": rows}), encoding="utf-8")
    got = layout.shape(tmp_path)["files"]
    assert list(got) == ["sites.json"]
    assert sorted(got["sites.json"]["columns"]) == ["elements", "elements.id"]
