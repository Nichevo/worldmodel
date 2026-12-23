"""What EM-DAT's disasters are called, and one entry for a disaster that several sources list."""

import pytest

from worldmodel_contract import disasters as D


@pytest.mark.parametrize("name, subtype, dtype, location, want", [
    ("", "Ground movement", "Earthquake", "Christchurch city (Canterbury province)", "Earthquake, Christchurch"),
    ("Air", "Air", "Air", "", "Air accident"),
    ("Rail", "Rail", "Rail", "Waiouru", "Rail accident, Waiouru"),
    ("", "Road", "Road", "Near Tuba", "Road accident near Tuba"),
    ("Giselle", "Tropical cyclone", "Storm", "Wellington", "Tropical cyclone Giselle"),
    ("Cyclone 'Gabrielle'", "Tropical cyclone", "Storm", "", "Cyclone Gabrielle"),
    ('Hurricane "Wilma"', "Tropical cyclone", "Storm", "", "Hurricane Wilma"),
    ("Hawke's Bay storm 'Ann'", "Storm (General)", "Storm", "", "Hawke's Bay storm Ann"),
    ("Ruapehu", "Ash fall", "Volcanic activity", "", "Volcanic eruption: Ruapehu"),
    ("Coal mine", "Explosion (Industrial)", "Explosion (Industrial)", "", "Industrial explosion: Coal mine"),
    ("Locusts", "Locust infestation", "Infestation", "", "Locust plague"),
    ("Cholera", "Bacterial disease", "Epidemic", "Lagos", "Cholera"),
    ("", "Riverine flood", "Flood", "Himachal Pradesh, Uttar Pradesh, Uttarakhand provinces", "River flood, Himachal Pradesh"),
    ("", "Ground movement", "Earthquake", "Administrative unit not available districts (Jammu and Kashmir province)", "Earthquake, Jammu and Kashmir"),
    (None, None, "Drought", None, "Drought"),
])
def test_titles(name, subtype, dtype, location, want):
    assert D.title(name, subtype, dtype, location) == want


def row(source, title, start, subkind, deaths=None, kind="disaster", entity="NZL", **more):
    return {"event_id": f"{source}:{title}", "source_id": source, "entity_id": entity, "kind": kind, "subkind": subkind, "title": title,
            "start_date": start, "end_date": None, "deaths": deaths, "size": deaths, "size_unit": "deaths" if deaths else None,
            "damage_usd": None, "place": None, "url": None, **more}


def test_one_event_keeps_emdat_figures_and_the_known_name():
    got = D.joined([
        row("emdat", "Volcanic eruption: Whakaari/White Island volcano", "2019-12-09", "ash fall", 21),
        row("wikidata", "2019 Whakaari / White Island eruption", "2019-12-09", "volcano", 150007, url="https://www.wikidata.org/wiki/Q1")])
    assert [(r["title"], r["deaths"], r["size"], r["url"]) for r in got] == [
        ("2019 Whakaari / White Island eruption", 21, 21, "https://www.wikidata.org/wiki/Q1")]


def test_two_close_tolls_are_one_count_taken_later():
    quake = [row("emdat", "Earthquake, Christchurch", "2011-02-22", "ground movement", 181, damage_usd=21e9),
             row("wikidata", "February 2011 Christchurch earthquake", "2011-02-22", "earthquake", 185)]
    one = D.joined(quake)[0]
    assert (one["deaths"], one["size"], one["damage_usd"]) == (185, 185, 21e9)
    haiti = D.joined([row("emdat", "Earthquake", "2010-01-12", "ground movement", 222570), row("wikidata", "2010 Haiti earthquake", "2010-01-12", "earthquake", 316000)])
    assert haiti[0]["deaths"] == 222570  # far apart: EM-DAT's stands


def test_a_storm_is_dated_from_its_birth_or_its_landfall():
    named = D.joined([row("emdat", "Hurricane Katrina", "2005-08-29", "tropical cyclone", 1833, entity="USA"),
                      row("wikidata", "Hurricane Katrina", "2005-08-23", "storm", 1392, entity="USA")])
    assert [(r["title"], r["deaths"]) for r in named] == [("Hurricane Katrina", 1833)]
    spanned = D.joined([row("emdat", "Tropical cyclone", "2023-02-11", "tropical cyclone", 11),
                        row("wikidata", "Cyclone Gabrielle", "2023-02-06", "storm", 5, end_date="2023-02-11")])
    assert [(r["title"], r["deaths"]) for r in spanned] == [("Cyclone Gabrielle", 11)]


def test_different_events_stay_apart():
    rows = [row("emdat", "Flood, Assam", "2022-06-17", "riverine flood", 3, entity="IND"),
            row("wikidata", "2022 Gujarat floods", "2022-06-18", "flood", 400, entity="IND"),        # far more deaths, no place in common
            row("wikidata", "2022 Kashmir earthquake", "2022-06-17", "earthquake", 9, entity="IND"),  # another kind of disaster
            row("wikidata", "2022 Dhaka floods", "2022-06-17", "flood", 3, entity="BGD"),            # another country
            {**row("wikidata", "2022 election", "2022-06-17", "general", kind="election", entity="IND")}]
    assert D.joined(rows) == rows


def test_alerts_go_once_the_event_is_listed_and_items_without_a_name_give_none():
    got = D.joined([row("gdacs", "Earthquake in Kermadec Islands (orange alert)", "2021-03-04", "earthquake"),
                    row("wikidata", "2021 Kermadec Islands earthquake", "2021-03-05", "earthquake"),
                    row("emdat", "Earthquake, Christchurch", "2010-11-14", "ground movement", 1),
                    row("wikidata", "Q61037088", "2010-11-14", "earthquake"),
                    row("gdacs", "Flood (red alert)", "2026-12-20", "flood")])
    assert [r["title"] for r in got] == ["2021 Kermadec Islands earthquake", "Earthquake, Christchurch", "Flood (red alert)"]


def test_an_accident_goes_by_its_name():
    got = D.joined([row("emdat", "Air accident", "1979-11-28", "air", 257),
                    row("wikidata", "Air New Zealand Flight 901", "1979-11-28", "air", 257, kind="transport")])
    assert [(r["title"], r["kind"], r["source_id"], r["deaths"]) for r in got] == [("Air New Zealand Flight 901", "transport", "wikidata", 257)]
    assert "air" in D.ACCIDENTS and "ash fall" not in D.ACCIDENTS
