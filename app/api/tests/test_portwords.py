"""Plain names for the places and cargo in ports' own arrival lists."""

import pytest

from worldmodel_api.portwords import cargo, harbour, place


@pytest.mark.parametrize("wrote, name", [
    ("SEAE", "the east"), ("SEABA", "Batam"), ("SEA", None), ("Sea", None),
    ("SHANGHAI PT", "Shanghai"), ("NINGBO, ZJ", "Ningbo"), ("TAICANG,CN", "Taicang"), ("SHEKOU, SHENZHEN", "Shekou, Shenzhen"),
    ("OTHER, CHINA (COAST)", "China (coast)"), ("OTHER, VIETNAM", "Vietnam"),
    ("China, People's Republic Of - Unknown", "China"), ("Korea, South - Unknown", "South Korea"), ("New Zealand - Unknown", "New Zealand"),
    ("Shanghai Hongqiao International Apt", "Shanghai"), ("Port Klang (Pelabuhan Klang)", "Port Klang"), ("PORT KLANG (KELANG)", "Port Klang"),
    ("BAY OF ISLANDS - PAIHIA", "Bay of Islands, Paihia"), ("WAIHEKE ISLAND*", "Waiheke Island"), ("NUKU'ALOFA", "Nuku'alofa"), ("NUKUALOFA", "Nuku'alofa"),
    ("HO CHI MINH CITY", "Ho Chi Minh City"), ("CAGAYAN DE ORO", "Cagayan de Oro"), ("DAESAN/SEOSAN", "Daesan/Seosan"), ("PORTLAND NZ", "Portland NZ"),
    ("CHINA (TBC)", "China"), ("To be notified", None), ("tba", None), ("Unknown", None), ("", None), (None, None),
    ("Tanjung Pelepas", "Tanjung Pelepas"), ("Misumi, Kumamoto", "Misumi, Kumamoto"),
])
def test_places_as_ordinary_names(wrote, name):
    assert place(wrote) == name


@pytest.mark.parametrize("wrote, name", [
    ("Container Ship (Fully Cellular)", "Containers"), ("Container", "Containers"), ("Bulk/ Woodchip/ Cement/ Ore Carrier", "Bulk"), ("Cement Carrier", "Bulk"),
    ("Vehicles Carrier", "Cars and trucks"), ("Liquified Natural Gas Tanker", "Gas"), ("Lng Powered Vessel(Non-Tanker)", "Other"),
    ("Tanker (Crude,Fuel,Diesel,Lub)", "Oil and fuel"), ("Chemical/Products Tanker", "Chemicals"), ("Petroleum", "Oil and fuel"),
    ("General / Heavy Lift Cargo", "General cargo"), ("Logs", "Logs"), ("Stock Food", "Stock Food"), ("-", None), (None, None),
])
def test_cargo_in_a_few_words(wrote, name):
    assert cargo(wrote) == name


def test_harbour_names_people_use():
    assert harbour("Tokyo Ko", "Japan") == "Tokyo"
    assert harbour("Ko Sichang", "Thailand") == "Ko Sichang"
    assert harbour("Kao-Hsiung", "Taiwan") == "Kaohsiung"
    assert harbour("Auckland", "New Zealand") == "Auckland" and harbour(None) is None
