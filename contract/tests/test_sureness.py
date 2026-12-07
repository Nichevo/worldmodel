"""The "how sure" marks: grades from sources' values, copies, weak sources, disputes and kinds."""

import re

from worldmodel_contract import sureness as s


def test_rules_load_and_patterns_compile():
    r = s.rules()
    assert r.relative[0] < r.relative[1] and r.points[0] < r.points[1]
    assert "cia_factbook" in r.weak
    assert r.kinds and all(isinstance(k["pattern"], re.Pattern) for k in r.kinds.values())


def test_solid_some_disputed_by_gap():
    assert s.grade("gdp_usd", [("imf_weo", 253.7), ("world_bank_wdi", 256.4)], False).mark == "solid"
    assert s.grade("gdp_ppp_per_capita", [("imf_weo", 68405), ("world_bank_wdi", 72273)], False).mark == "some"
    g = s.grade("gdp_usd", [("imf_weo", 76.8), ("world_bank_wdi", 102.4)], False)
    assert g.mark == "disputed" and round(g.gap, 3) == 0.286 and (g.low, g.high) == (76.8, 102.4)


def test_rates_in_points():
    assert s.in_points("percent") and not s.in_points("persons")
    assert s.grade("inflation", [("imf_weo", 5.7), ("oecd_eo", 5.9)], True).mark == "solid"
    assert s.grade("inflation", [("imf_weo", 24.4), ("world_bank_wdi", 33.9)], True).mark == "disputed"
    # Small shares must also be far apart as a share: 1.5% against 1.62% of GDP is solid
    assert s.grade("military_spending_gdp", [("world_bank_wdi", 1.5), ("sipri", 1.62)], True).mark == "solid"
    # Net migration per 1,000 crosses zero, so it is compared in points
    assert s.in_points("per 1,000 people", "net_migration_rate") and not s.in_points("per 1,000 people", "cbr")


def test_a_copy_is_not_a_second_opinion():
    g = s.grade("pop_total", [("un_wpp", 3.47), ("world_bank_wdi", 3.47)], False)
    assert g.mark == "one" and g.independent == 1 and g.sources[1][2] == "un_wpp"
    # A copy that does not match what it copies (national figures for some countries) counts.
    g = s.grade("tfr", [("un_wpp", 1.667), ("world_bank_wdi", 1.57)], False)
    assert g.independent == 2 and g.sources[1][2] is None


def test_a_weak_source_alone_raises_to_some_at_most():
    # Ethiopia: UN (copied by the World Bank) against the CIA Factbook
    g = s.grade("pop_total", [("un_wpp", 128.7), ("world_bank_wdi", 128.7), ("cia_factbook", 100.0)], False)
    assert g.mark == "some"
    # New Zealand fertility: UN and World Bank 6% apart, the Factbook further out
    assert s.grade("tfr", [("un_wpp", 1.667), ("world_bank_wdi", 1.57), ("cia_factbook", 1.86)], False).mark == "some"
    # Two strong sources far apart stay disputed whatever the weak one says
    assert s.grade("gdp_usd", [("imf_weo", 76.8), ("world_bank_wdi", 102.4), ("cia_factbook", 90)], False).mark == "disputed"


def test_measures_that_count_different_things_are_not_graded():
    g = s.grade("sp_lithium_raw", [("usgs_mcs", 91700), ("wmd", 204200)], False)
    assert g.mark == "differ" and "lithium" in s.differ_why("sp_lithium_raw")


def test_known_disputes_and_kinds():
    assert "1932" in s.dispute_for("pop_total", "LBN")
    assert s.dispute_for("pop_total", "NZL") is None
    assert s.dispute_for("gdp_growth", "CHN")
    assert s.kind_for("crime_sexual_rate")["id"] == "unreported"
    assert s.kind_for("vdem_electoral_electdem_vdem_estimate_best")["id"] == "opinion"
    assert s.kind_for("pop_total") is None
    # A kind limited to some countries applies only there
    assert s.kind_for("military_spending_gdp", "NZL") is None
    assert s.kind_for("military_spending_gdp", "CHN")["id"] == "government"
    k = s.kinds_by_indicator(["military_spending_gdp", "gini", "pop_total"])
    assert k["military_spending_gdp"]["countries"] and k["gini"]["countries"] is None and "pop_total" not in k

