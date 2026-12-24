"""Settings checks in worldmodel_contract.local."""


def test_favourites_and_look_settings_are_checked():
    from worldmodel_contract import local

    got = local.clean_settings({"favourites": [
        {"name": "NZ money", "href": "/entity/NZL?tab=money"},
        {"name": "elsewhere", "href": "https://example.com"},
        {"name": "two slashes", "href": "//example.com"},
        {"name": "x" * 200, "href": "/map\nbad"},
        "not a dict",
    ], "text_size": "huge", "profile_tab": "everything", "colour_safe": True}, local.SETTINGS)
    assert got["favourites"] == [{"name": "NZ money", "href": "/entity/NZL?tab=money"}]
    assert got["text_size"] == "normal" and got["profile_tab"] == "everything" and got["colour_safe"] is True
    assert local.SETTINGS["lan_view_only"] is False


def test_hex_number_choices_cleaned():
    from worldmodel_contract import local
    got = local.clean_settings({"map_hex_number": {"major_cities": "size", "earthquakes": "count", "x y": "size", "bad": "nope"}})
    assert got["map_hex_number"] == {"major_cities": "size", "earthquakes": "count"}


def test_page_width_settings_cleaned():
    from worldmodel_contract import local
    got = local.clean_settings({"page_width": "huge", "page_widths": {"cities": "whole", "entity-item": "narrow", "Bad Key": "wide", "sectors": "giant"}})
    assert got["page_width"] == "wide"
    assert got["page_widths"] == {"cities": "whole", "entity-item": "narrow"}
    assert local.clean_settings({"page_width": "narrow"})["page_width"] == "narrow"


def test_briefing_and_country_page_settings_cleaned():
    from worldmodel_contract import local
    got = local.clean_settings({"briefing_lines": 50, "profile_chart_size": "vast", "briefing_blocks_hidden": "stories,big"}, local.SETTINGS)
    assert got["briefing_lines"] == 8 and got["profile_chart_size"] == "small"
    assert got["briefing_blocks_hidden"] == "stories,big"
