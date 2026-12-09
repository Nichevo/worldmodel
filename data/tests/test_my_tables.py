"""Your tables: a table on any web page read as a source of your own."""

import time

import duckdb
import pytest

from worldmodel_contract import mytables
from worldmodel_data.build import build
from worldmodel_data.config import paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.base import ConnectorError
from worldmodel_data.vintage_store import VintageStore

PAGE = """<h2>Coffee drunk per person</h2><table class="wikitable"><tr><th>Rank</th><th>Country</th><th>2021</th><th>2022</th></tr>
<tr><td>1</td><td>Finland<sup>[1]</sup></td><td>12.0</td><td>11.8</td></tr>
<tr><td>2</td><td>New Zealand</td><td>4.1</td><td>4,2</td></tr>
<tr><td>3</td><td>Atlantis</td><td>9</td><td>9</td></tr></table>"""


def test_find_and_read_a_table():
    t = mytables.tables(PAGE)[0]
    d = mytables.describe(t)
    assert d["countries"] == 2 and d["guess"]["year_mode"] == "headings" and d["guess"]["value_cols"] == [2, 3]
    got, missed = mytables.extract(t, d["guess"])
    assert ("Finland", "FIN", 2022, 11.8) in got and ("New Zealand", "NZL", 2022, 4.2) in got
    assert missed == ["Atlantis"]
    got, _ = mytables.extract(t, {**d["guess"], "names": {"Atlantis": "GRC"}})
    assert ("Atlantis", "GRC", 2021, 9.0) in got
    assert mytables.find("<p>moved</p>" + PAGE, d["guess"]).headers == t.headers


def test_numbers_as_tables_show_them():
    assert mytables.number("5,124,100") == 5124100 and mytables.number("1.234,5") == 1234.5
    assert mytables.number("−3.2%") == -3.2 and mytables.number("$29.2 trillion") == 29.2e12
    assert mytables.number("—") is None and mytables.number("abc") is None


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "var"))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    return tmp_path / "var"


def _spec(home):
    t = mytables.tables(PAGE)[0]
    item = {**mytables.describe(t)["guess"], "id": "coffee", "name": "Coffee per person", "unit": "kg",
            "url": "https://example.org/coffee", "every_days": 30}
    mytables.write([item])
    return item


def test_refresh_skips_quietly_until_a_table_is_added(home):
    assert CONNECTORS["my_tables"].idle(home)
    _spec(home)
    assert CONNECTORS["my_tables"].idle(home) is None


def test_read_then_kept_when_the_site_refuses(home, monkeypatch):
    _spec(home)
    conn = CONNECTORS["my_tables"]()
    asked = []

    def get(url, dest, **kw):
        asked.append(url)
        dest.write_text(PAGE, encoding="utf-8")

    monkeypatch.setattr(conn, "get", get)
    store = VintageStore(paths())
    m, new = conn.ingest(store)
    assert new and asked == ["https://example.org/coffee"]
    assert mytables.saved_page("coffee").is_file()
    con = duckdb.connect(str(build(paths()).path), read_only=True)
    v = con.execute("SELECT value FROM series WHERE indicator_id = 'my_coffee' AND entity_id = 'NZL' AND year(period_start) = 2022").fetchone()
    assert v and v[0] == pytest.approx(4.2)
    con.close()
    # not due again for 30 days: the saved copy is used and the site is not asked
    conn2 = CONNECTORS["my_tables"]()
    monkeypatch.setattr(conn2, "get", lambda *a, **k: (_ for _ in ()).throw(ConnectorError("HTTP 403")))
    m2, new2 = conn2.ingest(store)
    assert not new2 and m2.vintage == m.vintage


def test_removing_every_table_empties_its_figures(home, monkeypatch):
    _spec(home)
    conn = CONNECTORS["my_tables"]()
    monkeypatch.setattr(conn, "get", lambda url, dest, **kw: dest.write_text(PAGE, encoding="utf-8"))
    store = VintageStore(paths())
    conn.ingest(store)
    time.sleep(1.1)  # vintages are told apart by the second they were read
    mytables.write([])
    assert CONNECTORS["my_tables"].idle(home) is None
    m, new = CONNECTORS["my_tables"]().ingest(store)
    assert new
    con = duckdb.connect(str(build(paths()).path), read_only=True)
    assert con.execute("SELECT count(*) FROM series WHERE indicator_id = 'my_coffee'").fetchone()[0] == 0
    con.close()
