"""World data sources: World Bank WDI (with income groups), OWID energy and OWID charts."""

from pathlib import Path

import duckdb
import pytest

from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.vintage_store import VintageStore

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    home = Paths(tmp_path_factory.mktemp("w") / "var")
    store = VintageStore(home)
    for source in ("un_wpp", "imf_weo", "world_bank_wdi", "owid_energy", "owid_grapher"):
        CONNECTORS[source]().ingest(store, FIXTURES / source)
    result = build(home)
    return home, duckdb.connect(str(result.path), read_only=True)


def test_wdi_series_land_under_catalogue_and_own_ids(built):
    _, con = built
    # A series the catalogue maps is a second source for its indicator.
    got = dict(con.execute("""SELECT source_id, value FROM series WHERE entity_id = 'NZL' AND indicator_id = 'pop_total'
        AND period_start = DATE '2023-01-01' AND variant = 'central'""").fetchall())
    assert {"un_wpp", "world_bank_wdi"} <= set(got) and got["world_bank_wdi"] == pytest.approx(got["un_wpp"], rel=0.02)
    # The main ones get plain ids and start switched on; the rest wdi_<code>, switched off.
    inds = {r[0]: r for r in con.execute(
        "SELECT indicator_id, name, default_on, domain, unit, synonyms FROM indicators").fetchall()}
    assert inds["military_spending_gdp"][2] and inds["military_spending_gdp"][3] == "military"
    assert inds["unemployment"][2]
    assert not inds["wdi_ag_lnd_agri_zs"][2] and inds["wdi_ag_lnd_agri_zs"][4] == "% of land area"
    assert "AG.LND.AGRI.ZS" in inds["wdi_ag_lnd_agri_zs"][5]
    assert inds["pop_total"][2]  # catalogue indicators stay on
    assert con.execute("SELECT count(*) FROM series WHERE indicator_id = 'military_spending_gdp' "
                       "AND source_id = 'world_bank_wdi'").fetchone()[0] > 100


def test_income_groups_are_regions(built):
    _, con = built
    members = dict(con.execute("""SELECT group_id, count(*) FROM memberships WHERE group_id LIKE 'income-%'
        GROUP BY 1""").fetchall())
    assert set(members) == {"income-high", "income-upper-middle", "income-lower-middle", "income-low"}
    assert sum(members.values()) > 150
    # The World Bank's own income-group values are kept; other WB aggregates (EU, regions) are not.
    hic = con.execute("""SELECT is_aggregate FROM series WHERE entity_id = 'income-high' AND indicator_id = 'military_spending_gdp'
        AND period_start = DATE '2020-01-01'""").fetchall()
    assert hic == [(False,)]
    assert not con.execute("SELECT count(*) FROM series WHERE source_id = 'world_bank_wdi' AND entity_id = 'eu' "
                           "AND NOT is_aggregate").fetchone()[0]
    # Other sources' values are added up for income groups too.
    pop = con.execute("""SELECT value, is_aggregate FROM series WHERE entity_id = 'income-low' AND indicator_id = 'pop_total'
        AND source_id = 'un_wpp' AND period_start = DATE '2023-01-01' AND variant = 'central'""").fetchone()
    assert pop[1] and pop[0] > 1e8
    assert not con.execute("SELECT count(*) FROM unmapped_codes WHERE source_id = 'world_bank_wdi' "
                           "AND source_code IN ('EUU', 'EAS')").fetchone()[0]


def test_energy_and_conflict_series(built):
    _, con = built
    v = con.execute("""SELECT value FROM series WHERE entity_id = 'NZL' AND indicator_id = 'renewables_share_elec'
        AND period_start = DATE '2020-01-01'""").fetchone()[0]
    assert 70 < v < 95
    inds = {r[0]: r for r in con.execute(
        "SELECT indicator_id, default_on, agg_method, agg_numerator, unit FROM indicators").fetchall()}
    assert inds["renewables_share_elec"][1:4] == (True, "ratio", "renewables_electricity")
    assert inds["electricity_generation"][2] == "sum" and inds["electricity_generation"][4] == "TWh"
    assert "elec_lifecycle_emissions" in inds and "greenhouse_gas_emissions" not in inds
    assert "population" not in inds and "gdp" not in inds
    # Continents get shares recomputed from the amounts.
    eu = con.execute("""SELECT value FROM series WHERE entity_id = 'eu' AND indicator_id = 'renewables_share_elec'
        AND period_start = DATE '2020-01-01'""").fetchone()
    assert eu and 20 < eu[0] < 60
    # OWID charts: countries and the World; OWID's own continents are left out.
    rate = dict(con.execute("""SELECT entity_id, value FROM series WHERE indicator_id = 'owid_death_rate_in_armed_conflicts'
        AND period_start = DATE '2022-01-01' AND NOT is_aggregate""").fetchall())
    assert rate == {"UKR": 198.4, "NZL": 0.0, "world": 3.8}
    assert inds["owid_death_rate_in_armed_conflicts"][4] == "deaths per 100,000 people"


def test_build_report_lists_divergent_sources(built):
    _, con = built
    checks = {r[0]: r for r in con.execute("SELECT check_id, status, detail FROM build_checks").fetchall()}
    assert checks["sources:divergence"][1] in ("pass", "info")


def test_wdi_falls_back_to_the_indicators_api(tmp_path, monkeypatch):
    import json

    import httpx

    from worldmodel_data.connectors import world_bank_wdi

    monkeypatch.setattr(world_bank_wdi, "API_PAUSE", 0)
    asked = []
    economies = [
        {"id": "NZL", "iso2Code": "NZ", "name": "New Zealand", "region": {"id": "EAS", "value": "East Asia & Pacific"},
         "incomeLevel": {"id": "HIC", "value": "High income"}},
        {"id": "NER", "iso2Code": "NE", "name": "Niger", "region": {"id": "SSF", "value": "Sub-Saharan Africa "},
         "incomeLevel": {"id": "LIC", "value": "Low income"}},
        {"id": "WLD", "iso2Code": "1W", "name": "World", "region": {"id": "NA", "value": "Aggregates"},
         "incomeLevel": {"id": "NA", "value": "Aggregates"}},
    ]

    def rows(code, name):
        return [{"indicator": {"id": code, "value": name}, "country": {"id": e["iso2Code"], "value": e["name"]},
                 "countryiso3code": e["id"], "date": str(y), "value": None if y in (1960, 2023) else 1.5 + i,
                 "unit": "", "obs_status": "", "decimal": 1} for i, e in enumerate(economies) for y in (1960, 2022, 2023)]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        asked.append(url)
        if "databank.worldbank.org" in url:
            return httpx.Response(403, content=b"Forbidden")
        path = request.url.path
        if path == "/v2/country":
            return httpx.Response(200, json=[{"page": 1, "pages": 1, "total": 3}, economies])
        code = path.rsplit("/", 1)[-1]
        if code == "MS.MIL.XPND.GD.ZS":
            return httpx.Response(200, json=[{"page": 1, "pages": 1}, rows(code, "Military expenditure (% of GDP)")])
        if code == "SP.POP.TOTL":
            return httpx.Response(200, json=[{"page": 1, "pages": 1}, rows(code, "Population, total")])
        return httpx.Response(200, json=[{"message": [{"id": "120", "value": "Invalid value"}]}])

    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["world_bank_wdi"](httpx.Client(transport=httpx.MockTransport(handler)))
    manifest, new = conn.ingest(store)
    assert new and "api.worldbank.org" in manifest.origin and manifest.row_count == 6
    assert any("source=2" in u and "/indicator/SP.POP.TOTL" in u for u in asked)
    # every year asked for: without a date range the API gives some series only their last five years
    assert all("date=1960%3A" in u or "date=1960:" in u for u in asked if "/indicator/" in u)
    out = store.vintage_dir("world_bank_wdi", manifest.vintage)
    inds = {i["id"]: i for i in json.loads((out / "indicators.json").read_text())}
    assert inds["military_spending_gdp"]["domain"] == "military" and inds["military_spending_gdp"]["unit"] == "% of GDP"
    groups = {(m["group_id"], m["member_id"]) for m in json.loads((out / "memberships.json").read_text())}
    assert groups == {("income-high", "NZL"), ("income-low", "NER")}
    con = duckdb.connect()
    got = con.execute(f"""SELECT scheme, source_code, indicator_id, value FROM read_parquet('{(out / "observations.parquet").as_posix()}')
        ORDER BY 2, 3""").fetchall()
    assert ("wdi", "WLD", "pop_total", 3.5) in got and ("iso3", "NZL", "military_spending_gdp", 1.5) in got
    # The same answers again make the same file: no new vintage.
    again, new_again = CONNECTORS["world_bank_wdi"](httpx.Client(transport=httpx.MockTransport(handler))).ingest(store)
    assert not new_again and again.vintage == manifest.vintage


def test_wdi_api_answer_cut_short_keeps_the_stored_data(tmp_path, monkeypatch):
    """A series answered with only its last few years (as the API did on 27 November 2026) must not be
    stored as a new vintage: the download fails and the stored one stays the newest."""
    import httpx

    from worldmodel_data.connectors import world_bank_wdi
    from worldmodel_data.connectors.base import ConnectorError

    monkeypatch.setattr(world_bank_wdi, "API_PAUSE", 0)
    asked = []
    economy = {"id": "NZL", "iso2Code": "NZ", "name": "New Zealand", "region": {"value": "East Asia & Pacific"},
               "incomeLevel": {"value": "High income"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if "databank.worldbank.org" in str(request.url):
            return httpx.Response(403, content=b"Forbidden")
        if request.url.path == "/v2/country":
            return httpx.Response(200, json=[{"page": 1, "pages": 1}, [economy]])
        code = request.url.path.rsplit("/", 1)[-1]
        asked.append(code)
        years = range(2020, 2025) if code == "GC.TAX.TOTL.GD.ZS" else range(1960, 2025)
        return httpx.Response(200, json=[{"page": 1, "pages": 1}, [
            {"indicator": {"id": code, "value": code}, "countryiso3code": "NZL", "date": str(y), "value": 30.0}
            for y in years]])

    store = VintageStore(Paths(tmp_path / "var"))
    conn = CONNECTORS["world_bank_wdi"](httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ConnectorError, match="GC.TAX.TOTL.GD.ZS with only the years 2020-2024"):
        conn.ingest(store)
    assert asked.count("GC.TAX.TOTL.GD.ZS") == 2  # asked once more before giving up
    assert store.latest("world_bank_wdi") is None


def test_owid_chart_columns_with_long_names_keep_their_own_ids(built):
    _, con = built
    ids = [r[0] for r in con.execute("""SELECT DISTINCT indicator_id FROM series WHERE entity_id = 'AFG'
        AND indicator_id LIKE 'owid_number_deaths_ongoing_conflicts%' ORDER BY 1""").fetchall()]
    assert len(ids) == 3 and all(len(i) <= 65 for i in ids)
    intra = next(i for i in ids if con.execute(
        "SELECT value FROM series WHERE entity_id = 'AFG' AND indicator_id = ? AND period_start = DATE '2022-01-01'",
        [i]).fetchone()[0] == 3.5)
    assert intra


def test_vintage_staged_by_an_older_loader_is_staged_again(tmp_path, monkeypatch):
    """A stored vintage keeps the output of the loader that staged it; when the loader is
    fixed (stage_version raised), upgrade and the next fetch of the same files stage it again."""
    from typer.testing import CliRunner

    from worldmodel_data import cli
    from worldmodel_data.vintage_store import Manifest

    home = Paths(tmp_path / "var")
    store = VintageStore(home)
    manifest, _ = CONNECTORS["owid_grapher"]().ingest(store, FIXTURES / "owid_grapher")
    path = store.vintage_dir("owid_grapher", manifest.vintage) / "manifest.json"
    parquet = path.parent / "observations.parquet"
    # Pretend the stored vintage came from version 1, with one column under the wrong id.
    old = Manifest.read(path)
    old.stage_version = 1
    old.write(path)
    duckdb.execute(f"COPY (SELECT * REPLACE ('owid_stale' AS indicator_id) FROM '{parquet.as_posix()}') "
                   f"TO '{parquet.as_posix()}.tmp' (FORMAT parquet)")
    Path(f"{parquet}.tmp").replace(parquet)

    # The same files fetched again: unchanged, but staged again.
    again, is_new = CONNECTORS["owid_grapher"]().ingest(store, FIXTURES / "owid_grapher")
    assert not is_new and again.vintage == manifest.vintage
    assert Manifest.read(path).stage_version == CONNECTORS["owid_grapher"].stage_version
    ids = {r[0] for r in duckdb.execute(f"SELECT DISTINCT indicator_id FROM '{parquet.as_posix()}'").fetchall()}
    assert "owid_stale" not in ids

    # upgrade does the same without fetching, and builds when it did.
    old.write(path)
    monkeypatch.setattr(cli, "paths", lambda: home)
    out = CliRunner().invoke(cli.app, ["upgrade"])
    assert out.exit_code == 0, out.output
    assert "owid_grapher" in out.output
    assert Manifest.read(path).stage_version == CONNECTORS["owid_grapher"].stage_version


def test_shared_names_get_their_source():
    from worldmodel_contract.catalogue import Aggregation, Indicator, IndicatorSource

    from worldmodel_data.build import with_source_in_shared_names

    def ind(id, name, source, unit):
        return Indicator(id=id, name=name, description="", domain="energy", unit=unit, aggregation=Aggregation(method="sum"),
                         bounds=(0, 1e18), sources=[IndicatorSource(source_id=source, series=id)])

    out = {i.id: i.name for i in with_source_in_shared_names([
        ind("coal_production", "Coal production", "owid_energy", "TWh"),
        ind("fb_coal_production", "Coal production", "cia_factbook", "metric tonnes"),
        ind("a", "Oil output", "cia_factbook", "bbl/day"), ind("b", "oil output", "cia_factbook", "metric tonnes"),
        ind("gdp", "GDP", "imf_weo", "USD")])}
    assert out == {"coal_production": "Coal production (OWID energy)", "fb_coal_production": "Coal production (CIA Factbook)",
                   "a": "Oil output (CIA Factbook, bbl/day)", "b": "oil output (CIA Factbook, metric tonnes)", "gdp": "GDP"}


def test_owid_energy_under_its_new_names(built, tmp_path):
    """OWID renamed the file and every column when it left GitHub (2026): the same figures, ids and names."""
    from worldmodel_data.connectors.owid_columns import ENERGY_COLUMNS

    assert len(set(ENERGY_COLUMNS.values())) == len(ENERGY_COLUMNS)
    new = {old: name for name, old in ENERGY_COLUMNS.items()}
    raw = tmp_path / "raw"
    raw.mkdir()
    lines = (FIXTURES / "owid_energy" / "owid-energy-data.csv").read_text(encoding="utf-8").splitlines()
    lines[0] = ",".join(new.get(c, c) for c in lines[0].split(","))
    assert "coal_electricity_share_pct" in lines[0] or "coal_production_twh" in lines[0]
    (raw / "owid_energy.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    book = (FIXTURES / "owid_energy" / "owid-energy-codebook.csv").read_text(encoding="utf-8").splitlines()
    (raw / "owid_energy.codebook.csv").write_text(
        "\n".join(",".join([new.get(c := r.split(",", 1)[0], c), r.split(",", 1)[1]]) if "," in r else r for r in book) + "\n", encoding="utf-8")
    home = Paths(tmp_path / "var")
    store = VintageStore(home)
    CONNECTORS["un_wpp"]().ingest(store, FIXTURES / "un_wpp")
    CONNECTORS["owid_energy"]().ingest(store, raw)
    con = duckdb.connect(str(build(home).path), read_only=True)
    rows = "SELECT indicator_id, entity_id, period_start, value FROM observations WHERE source_id = 'owid_energy' ORDER BY ALL"
    got = con.execute(rows).fetchall()
    assert got and got == built[1].execute(rows).fetchall()
    names = "SELECT indicator_id, name FROM indicators WHERE indicator_id IN (SELECT indicator_id FROM observations WHERE source_id = 'owid_energy') ORDER BY 1"
    assert con.execute(names).fetchall() == built[1].execute(names).fetchall()
