"""Weather warnings now: CAP files read into map shapes (MetService and WMO layouts copied from the
live feeds in November 2026), the WMO list cut to the severity picked, warnings kept while listed,
and the view filter. Network calls are replaced."""

import time

from worldmodel_api import wxwarnings as wx

MET_RSS = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"><channel><title>Metservice Public CAP Alerts</title>
<item><title>Heavy Rain Watch</title><guid>2.49.0.0.554.0.severeweather.nz.20261129201254264.5</guid><category>Met</category>
<link>https://alerts.metservice.com/cap/alert?id=2.49.0.0.554.0.severeweather.nz.20261129201254264.5</link></item>
</channel></rss>"""

MET_CAP = """<?xml version="1.0" encoding="UTF-8" standalone="no"?><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
<identifier>2.49.0.0.554.0.severeweather.nz.20261129201254264.5</identifier><sender>https://www.metservice.com</sender>
<sent>2026-11-30T09:12:54+13:00</sent><status>Actual</status><msgType>Update</msgType><scope>Public</scope>
<info><category>Met</category><event>rain</event><responseType>Monitor</responseType><urgency>Future</urgency><severity>Minor</severity>
<certainty>Possible</certainty><onset>2026-11-30T15:00:00+13:00</onset><expires>2099-11-30T23:00:00+13:00</expires>
<senderName>Meteorological Service of New Zealand Limited</senderName><headline>Heavy Rain Watch</headline>
<description>Periods of heavy rain.</description><instruction>Action: Monitor for updates.</instruction><web>https://metservice.com/warnings/home</web>
<parameter><valueName>ColourCode</valueName><value>Yellow</value></parameter><parameter><valueName>ColourCodeHex</valueName><value>#FFEB18</value></parameter>
<area><areaDesc>The ranges of Grey and Buller districts</areaDesc>
<polygon>-42.173,171.359 -41.982,171.431 -41.051,172.139 -41.513,172.343 -42.701,171.667 -42.173,171.359</polygon></area></info></alert>"""

WMO_LIST = {"itemCount": 3, "items": [
    {"id": "kz-1", "event": "Rain", "s": 3, "expires": "2099-12-01 20:00:00", "capURL": "kz-kazhydromet-en/2026/11/30/06/17/01-a.xml"},
    {"id": "us-1", "event": "Lake Wind Advisory", "s": 2, "expires": "2099-11-30 12:00:00", "capURL": "us-noaa-nws-en/2026/11/30/06/27/00-b.xml"},
    {"id": "mx-1", "event": "Frente frío", "s": 4, "expires": "2000-01-01 00:00:00", "url": "mx-smn-es/2026/11/30/04/00/00-c.xml"},
]}

KZ_CAP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
<identifier>2.49.0.0.398.0-20261130-061701-0498432-00-EN</identifier><sender>x</sender><sent>2026-11-30T06:17:01-00:00</sent>
<status>Actual</status><msgType>Alert</msgType><scope>Public</scope>
<info><language>ru-RU</language><event>Дождь</event><severity>Severe</severity><area><areaDesc>x</areaDesc><polygon>42,73 43,73 43,74 42,73</polygon></area></info>
<info><language>en-US</language><category>Met</category><event>Rain</event><urgency>Future</urgency><severity>Severe</severity>
<certainty>Likely</certainty><expires>2099-12-01T20:00:00-00:00</expires><headline>Rain</headline>
<area><areaDesc>Merki district (Jambyl Region)</areaDesc><polygon>42.535,73.013 42.53,73.035 43.109,73.778 43.13,73.906 42.535,73.013</polygon></area>
<area><areaDesc>Somewhere round</areaDesc><circle>43.0,75.0 10</circle></area></info></alert>"""


def test_parse_metservice_cap():
    f = wx.parse_cap(MET_CAP, "MetService")
    p = f["properties"]
    assert f["geometry"]["type"] == "Polygon" and f["geometry"]["coordinates"][0][0] == [171.359, -42.173]
    assert p["severity"] == "Minor" and p["level"] == 1 and p["colour"] == "#FFEB18" and p["colour_name"] == "Yellow"
    assert p["area"] == "The ranges of Grey and Buller districts" and p["headline"] == "Heavy Rain Watch"
    assert p["url"] == "https://metservice.com/warnings/home" and p["expires"] > time.time()


def test_parse_cap_english_info_and_circles():
    f = wx.parse_cap(KZ_CAP, "WMO")
    assert f["properties"]["event"] == "Rain" and f["properties"]["level"] == 3 and f["properties"]["colour"] == wx.SEVERITY_COLOUR[3]
    assert f["geometry"]["type"] == "MultiPolygon" and len(f["geometry"]["coordinates"]) == 2
    assert len(f["geometry"]["coordinates"][1][0]) == 25  # the circle
    assert "Somewhere round" in f["properties"]["area"]


def test_cancelled_or_shapeless_is_skipped():
    assert wx.parse_cap(MET_CAP.replace("<msgType>Update</msgType>", "<msgType>Cancel</msgType>")) is None
    assert wx.parse_cap(MET_CAP.replace("<status>Actual</status>", "<status>Exercise</status>")) is None
    no_shape = MET_CAP.split("<polygon>")[0] + MET_CAP.split("</polygon>")[1]
    assert wx.parse_cap(no_shape) is None


def test_wmo_links_by_severity():
    got = wx.wmo_links(WMO_LIST, 3)
    assert [g[0] for g in got] == ["wmo:kz-1", "wmo:mx-1"]
    assert got[0][1] == wx.WMO_CAP + "kz-kazhydromet-en/2026/11/30/06/17/01-a.xml"
    assert [g[0] for g in wx.wmo_links(WMO_LIST, 2, skip_prefixes=("us-",))] == ["wmo:kz-1", "wmo:mx-1"]


def test_overlaps_across_the_dateline():
    b = (171.0, -43.0, 172.5, -41.0)
    assert wx.overlaps(b, 165, -48, 180, -33)
    assert wx.overlaps(b, -200, -48, -185, -33)  # the map wrapped once to the west
    assert not wx.overlaps(b, 0, -48, 20, -33)


def test_reading_and_view(tmp_path):
    texts = {wx.METSERVICE_RSS: MET_RSS, "https://alerts.metservice.com/cap/alert?id=2.49.0.0.554.0.severeweather.nz.20261129201254264.5": MET_CAP,
             wx.WMO_CAP + "kz-kazhydromet-en/2026/11/30/06/17/01-a.xml": KZ_CAP}
    asked: list[str] = []

    def text(u):
        asked.append(u)
        if u not in texts:
            raise OSError("missing")
        return texts[u]

    w = wx.Warnings(folder=tmp_path, fetch_text=text, fetch_json=lambda u: WMO_LIST, gap=0)
    w.refresh()
    nz = w.get(165, -48, 180, -33, min_level=3)
    assert [f["properties"]["source"] for f in nz["features"]] == ["MetService"]  # NZ's Minor watch still shows
    world = w.get(-180, -90, 180, 90, min_level=3)
    assert world["count"] == 2 and world["features"][-1]["properties"]["level"] == 3  # worst drawn last (on top)
    n = len(asked)
    w.refresh()
    assert len(asked) == n + 1  # only the RSS again: no CAP file is read twice
    assert (tmp_path / "last.json").exists()
    again = wx.Warnings(folder=tmp_path, fetch_text=text, fetch_json=lambda u: WMO_LIST, gap=0)
    again.read_at = time.time()
    assert again.get(-180, -90, 180, 90)["count"] == 2  # the saved answer after a restart
    assert w.get(0, 0, 1, 1, on=False)["error"]
