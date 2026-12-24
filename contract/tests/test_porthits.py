"""Which events are looked for at ports, what they are called and which ports a text names."""

import pytest

from worldmodel_contract import porthits as P


@pytest.mark.parametrize("kind, sub, title, want", [
    ("disaster", "tropical cyclone", "Typhoon Gaemi", ("cyclone", "named")),
    ("disaster", "ground movement", "Earthquake, Christchurch", ("earthquake", "named")),
    ("disaster", "tsunami", "Earthquake and tsunami", ("tsunami", "named")),
    ("disaster", "explosion (industrial)", "Beirut explosion", ("accident", "named")),
    ("disaster", "fire (miscellaneous)", "Shopping mall", None),
    ("disaster", "rail", "Subway", None),
    ("disaster", "heat wave", "Heatwave", None),
    ("epidemic", "nipah virus infection", "Nipah virus", None),
    ("epidemic", "novel coronavirus", "Novel Coronavirus (WHO outbreak news)", ("covid", "country")),
    ("conflict", "interstate", "Russia vs Ukraine", ("war", "country")),
    ("conflict", "intrastate", "Government of India vs UNLFW", ("war", "named")),
    ("coup", None, "Coup in Myanmar", ("coup", "country")),
    ("infrastructure", "canal", "Ever Given blocks the Suez Canal", ("blocked", "named")),
    ("infrastructure", "cable", "Two Baltic Sea data cables cut", None),
    ("outage", "detected", "Internet outage (2 hours)", None),
])
def test_only_events_that_can_reach_a_port(kind, sub, title, want):
    assert P.reach(kind, sub, title) == want
    assert want is None or want[0] in P.KINDS


@pytest.mark.parametrize("title, hazard, want, kind", [
    ("MOLAVE-20", "cyclone", "Cyclone Molave", "cyclone"), ("THIRTY-ONE-20", "cyclone", "Cyclone Thirty-One", "cyclone"),
    ("US PORTS STRIKE", "other", "US ports strike", "strike"),
    ("COLLAPSE FRANCIS SCOTT KEY BRIDGE", "other", "Francis Scott Key Bridge collapse", "accident"),
    ("Flood in India", "flood", "Flood in India", "flood"), ("", None, "Other", "other"),
])
def test_portwatch_names(title, hazard, want, kind):
    assert (P.portwatch_title(title, hazard), P.portwatch_kind(hazard, title)) == (want, kind)


@pytest.mark.parametrize("port, text, want", [
    ("Shanghai (Yangshan)", "Shanghai city", True), ("Shanghai (Yangshan)", "Sichuan province", False),
    ("Mumbai-Jawaharlal Nehru (Nhava Sheva)", "Mumbai, Thane (Maharashtra province)", True),
    ("Tianjin Xin Gang", "Tianjin explosions", True), ("Göteborg", "Goteborg", True), ("Port Klang", "Klang (Selangor)", True),
    ("Port Said", "Officials said so", False), ("Los Angeles-Long Beach", "Long Island", False), ("Port of Virginia", "Virginia", True),
    ("Suez Canal", "Ever Given blocks the Suez Canal", True), ("Santos", "Los Santos province", True),
])
def test_ports_named_in_a_text(port, text, want):
    assert P.names_it(P.port_words(port), P.plain(text)) is want


@pytest.mark.parametrize("strait, title, place, want", [
    ("Strait of Hormuz", "Iran closes the Strait of Hormuz", None, True), ("Taiwan Strait", "Earthquake off Taiwan cuts cables", None, False),
    ("Taiwan Strait", "Drills in the Strait of Taiwan", None, True), ("Suez Canal", "Ever Given blocks the Suez Canal", None, True),
    ("Bab el-Mandeb Strait", "Houthi attacks on Red Sea shipping", "Bab el-Mandeb Strait, Suez Canal", True),
    ("Panama Canal", "Flood in Panama", "Panama", False), ("Cape of Good Hope", "Storm off the Cape of Good Hope", None, True),
])
def test_straits_need_their_whole_name(strait, title, place, want):
    assert P.names_it(P.strait_words(strait), P.plain(title, place)) is want
