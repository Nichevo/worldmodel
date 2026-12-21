"""FRED downloads: the API with a key (saved in the fredgraph.csv layout), the keyless page refused, the last copy kept."""

import json
from datetime import date
from pathlib import Path

import pytest

from worldmodel_data.connectors import fred
from worldmodel_data.connectors.base import ConnectorError
from worldmodel_data.connectors.markets import fred_points
from worldmodel_data.connectors.us import fred_columns


class Fake:
    """Stands in for a connector: get() writes what `answers` gives for the URL, or raises."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get(self, url, dest, **kw):
        self.asked.append((url, kw))
        got = self.answers(url)
        if isinstance(got, Exception):
            raise got
        Path(dest).write_text(got, encoding="utf-8")


def api_answer(url):
    sid = url.split("series_id=")[1].split("&")[0]
    obs = [{"date": "2026-12-17", "value": "4.1" if sid == "DGS10" else "6000"}, {"date": "2026-12-18", "value": "."}]
    return json.dumps({"observations": obs})


@pytest.fixture
def raw(tmp_path):
    d = tmp_path / "raw" / "fred_markets" / "2026-12-21" / "20261221T010000Z"
    d.mkdir(parents=True)
    return d


def test_api_with_key(monkeypatch, raw):
    monkeypatch.setenv("FRED_API_KEY", "abc123")
    monkeypatch.setattr(fred, "API_GAP", 0)
    c = Fake(api_answer)
    fred.fetch(c, ["DGS10", "SP500"], raw / "two.csv")
    assert all("api.stlouisfed.org" in u and k.get("cached") is False for u, k in c.asked)
    assert fred_columns(raw / "two.csv") == {"DGS10": [(date.fromisoformat("2026-12-17"), 4.1)],
                                             "SP500": [(date.fromisoformat("2026-12-17"), 6000.0)]}
    fred.fetch(c, "DGS10", raw / "one.csv")
    assert list(fred_points((raw / "one.csv").read_text()).values()) == [4.1]          # "." left out
    assert not list(raw.glob("*.json"))


def test_bad_key_message_hides_key(monkeypatch, raw):
    monkeypatch.setenv("FRED_API_KEY", "secretkey")
    c = Fake(lambda url: ConnectorError(f"GET {url} returned HTTP 400"))
    with pytest.raises(ConnectorError) as e:
        fred.fetch(c, "DGS10", raw / "x.csv")
    assert "secretkey" not in str(e.value) and "check FRED_API_KEY" in str(e.value)


def test_keyless_refused(monkeypatch, raw):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    c = Fake(lambda url: ConnectorError(f"GET {url} returned HTTP 403"))
    with pytest.raises(ConnectorError, match="FRED_API_KEY"):
        fred.fetch(c, "DGS10", raw / "x.csv")
    page = Fake(lambda url: "<html><body>Access Denied</body></html>")
    with pytest.raises(ConnectorError, match="page instead of figures"):
        fred.fetch(page, "DGS10", raw / "x.csv")
    assert not (raw / "x.csv").exists()
    ok = Fake(lambda url: "observation_date,DGS10\n2026-12-17,4.1\n")
    fred.fetch(ok, "DGS10", raw / "x.csv")
    assert "fredgraph.csv?id=DGS10" in ok.asked[0][0]


def test_keeps_last_good_copy(monkeypatch, raw):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    root = raw.parent.parent
    old = root / "2026-12-19" / "20261219T010000Z"
    older = root / "2026-12-18" / "20261218T010000Z"
    bad = root / "2026-12-20" / "20261220T010000Z"
    for d, text in ((old, "observation_date,SP500\n2026-12-18,6001\n"), (older, "observation_date,SP500\n2026-12-17,5000\n"),
                    (bad, "<html>Access Denied</html>")):
        d.mkdir(parents=True)
        (d / "SP500.csv").write_text(text)
    c = Fake(lambda url: ConnectorError(f"GET {url} returned HTTP 403"))
    why = fred.fetch_or_keep(c, "SP500", raw / "SP500.csv")
    assert "kept the copy from 20261219T010000Z" in why
    assert fred_points((raw / "SP500.csv").read_text()) == {date.fromisoformat("2026-12-18"): 6001.0}
    with pytest.raises(ConnectorError):                                              # nothing to keep
        fred.fetch_or_keep(c, "NASDAQCOM", raw / "NASDAQCOM.csv")
    assert fred.fetch_or_keep(Fake(lambda url: "observation_date,SP500\n2026-12-21,1\n"), "SP500", raw / "SP500.csv") is None


def test_key_other_names(monkeypatch):
    for n in fred.KEY_NAMES:
        monkeypatch.delenv(n, raising=False)
    assert fred.key() == ""
    monkeypatch.setenv("FRED_KEY", " k2 ")
    assert fred.key() == "k2"
    monkeypatch.setenv("FRED_API_KEY", "k1")
    assert fred.key() == "k1"


def test_eia_860m_links_and_checks(tmp_path):
    from worldmodel_data.connectors.projects import eia_links, is_xlsx, what_came
    page = ('<a href="xls/november_generator2026.xlsx">Nov</a><a href="xls/october_generator2026.xlsx">Oct</a>'
            '<a href="xls/november_generator2026.xlsx">again</a>')
    assert [u.rsplit("/", 1)[-1] for u in eia_links(page)] == ["november_generator2026.xlsx", "october_generator2026.xlsx"]
    bad = tmp_path / "x.xlsx"
    bad.write_text("<html><title>Access Denied</title></html>")
    assert not is_xlsx(bad) and "Access Denied" in what_came(bad)
    good = tmp_path / "y.xlsx"
    good.write_bytes(b"PK\x03\x04rest")
    assert is_xlsx(good)


def test_ca_lands_other_field_names():
    from worldmodel_data.connectors.first_peoples import ca_land_rows
    sq = {"type": "Polygon", "coordinates": [[[-100, 50], [-99.9, 50], [-99.9, 50.1], [-100, 50.1], [-100, 50]]]}
    rows = ca_land_rows([{"properties": {"ADMINAREA_ID": "123", "NAME_FR": "Réserve", "NAME_ENGLISH": "Some Reserve"}, "geometry": sq}])
    assert rows and rows[0][1] == "ca-123" and rows[0][2] == "Some Reserve"
