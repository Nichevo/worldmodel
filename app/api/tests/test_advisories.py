"""Travel advisories: the four registers read into one 1-4 scale (layouts copied from the live
feeds in November 2026), only changed FCDO pages read again, level changes logged, Briefing
cards. Network calls are replaced."""

import html
import json

from worldmodel_api import advisories as adv

NZ_ROWS = [
    {"code": "af", "link": {"title": "Afghanistan", "href": "/destinations/afghanistan"}, "region": "Central Asia", "adviceLevel": "avoid", "updatedDate": "27 July 2026"},
    {"code": "al", "link": {"title": "Albania", "href": "/destinations/albania"}, "region": "Europe", "adviceLevel": "medium", "updatedDate": "14 July 2025"},
    {"code": "as", "link": {"title": "American Samoa", "href": "/destinations/american-samoa"}, "region": "Pacific", "adviceLevel": "normal", "updatedDate": "28 July 2025"},
    {"code": "ar", "link": {"title": "Argentina", "href": "/destinations/argentina"}, "region": "South America", "adviceLevel": "low", "updatedDate": "28 October 2026"},
    {"code": "bh", "link": {"title": "Bahrain", "href": "/destinations/bahrain"}, "region": "Middle East", "adviceLevel": "high", "updatedDate": "22 October 2026"},
]


def nz_page(rows=NZ_ROWS) -> str:
    data = html.escape(json.dumps({"data": rows, "countries": [], "regions": [], "adviceLevels": []}), quote=True)
    return f'<html><body><div id="js-country-listing" data-content="{data}"></div></body></html>'


AU_RSS = """<?xml version="1.0"?>
<rss xmlns:ta="http://www.smartraveller.gov.au/schema/rss/travel_advisories/" xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0"><channel>
<item><title>Indonesia</title><link>https://www.smartraveller.gov.au/destinations/asia/indonesia</link>
<description>&lt;p&gt;We advise:&lt;/p&gt;&lt;p&gt;Exercise a high degree of caution in Indonesia overall due to security risks.&lt;/p&gt;&lt;p&gt;Higher levels apply in some areas.&lt;/p&gt;</description>
<pubDate>30 Nov 2026 23:00:00 AEDT</pubDate>
<ta:warnings><dc:coverage>Indonesia</dc:coverage><ta:level>3/5</ta:level><dc:description>Exercise a high degree of caution</dc:description></ta:warnings></item>
<item><title>Iran</title><link>https://www.smartraveller.gov.au/destinations/middle-east/iran</link><description>Do not travel.</description>
<pubDate>18 Nov 2026 10:00:00 AEDT</pubDate>
<ta:warnings><dc:coverage>Iran</dc:coverage><ta:level>5/5</ta:level><dc:description>Do not travel</dc:description></ta:warnings></item>
<item><title>New Zealand</title><link>https://www.smartraveller.gov.au/destinations/pacific/new-zealand</link><description>x</description>
<pubDate>01 Oct 2026 10:00:00 AEST</pubDate>
<ta:warnings><dc:coverage>New Zealand</dc:coverage><ta:level>2/5</ta:level><dc:description></dc:description></ta:warnings></item>
</channel></rss>"""

US_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0"><channel>
<item><title>Afghanistan - Level 4: Do Not Travel</title>
<link>https://travel.state.gov/content/tsg_aem/us/en/home/international-travel/travel-advisories/destination.afg.html</link>
<pubDate>Tue, 24 Nov 2026</pubDate><description><![CDATA[Do not travel]]></description></item>
<item><title>Mexico Travel Advisory - Level 2: Exercise Increased Caution</title>
<link>https://travel.state.gov/content/tsg_aem/us/en/home/international-travel/travel-advisories/destination.mex.html</link>
<pubDate>Fri, 29 May 2026</pubDate></item>
<item><title>New Zealand - Level 1: Exercise Normal Precautions</title>
<link>https://travel.state.gov/content/tsg_aem/us/en/home/international-travel/travel-advisories/destination.nzl.html</link>
<pubDate>Wed, 29 Apr 2026</pubDate></item>
<item><title>Burma - Level 4: Do Not Travel</title><link>https://travel.state.gov/x/destination.mmr.html</link><pubDate>Fri, 08 May 2026</pubDate></item>
</channel></rss>"""


def test_parse_nz_levels_and_codes():
    got = adv.parse_nz(nz_page())
    assert got["AFG"]["level"] == 4 and got["AFG"]["updated"] == "2026-07-27"
    assert got["ALB"]["level"] == 2 and got["ARG"]["level"] == 1 and got["BHR"]["level"] == 3
    assert got["ASM"]["level"] == 0 and got["ASM"]["words"] == "No advice level at this time"
    assert got["AFG"]["url"] == "https://www.safetravel.govt.nz/destinations/afghanistan"


def test_parse_au_label_level_and_parts():
    got = adv.parse_au(AU_RSS)
    assert got["IDN"]["level"] == 2 and got["IDN"]["parts"] and got["IDN"]["updated"] == "2026-11-30"
    assert got["IRN"]["level"] == 4 and not got["IRN"]["parts"]
    assert got["NZL"]["level"] == 1  # no label: 2/5 is normal precautions


def test_parse_us_codes_from_links():
    got = adv.parse_us(US_RSS)
    assert got["AFG"] == {**got["AFG"], "level": 4, "words": "Do Not Travel", "updated": "2026-11-24"}
    assert got["MEX"]["level"] == 2 and got["MEX"]["name"] == "Mexico"
    assert got["MMR"]["level"] == 4 and got["NZL"]["level"] == 1


def test_uk_levels():
    assert adv.uk_level([]) == (1, False, "No FCDO advice against travel")
    assert adv.uk_level(["avoid_all_travel_to_whole_country"])[0] == 4
    assert adv.uk_level(["avoid_all_but_essential_travel_to_whole_country", "avoid_all_travel_to_parts"])[:2] == (3, False)
    assert adv.uk_level(["avoid_all_travel_to_parts"])[:2] == (2, True)


def _uk_index(stamps: dict[str, str]) -> dict:
    kids = [{"base_path": f"/foreign-travel-advice/{slug}", "public_updated_at": st, "title": f"{slug} travel advice"} for slug, st in stamps.items()]
    kids += [{"base_path": f"/foreign-travel-advice/filler-{i}", "public_updated_at": "2026-01-01T00:00:00Z", "title": "x"} for i in range(150)]
    return {"links": {"children": kids}}


def test_read_uk_only_reads_changed_pages():
    calls: list[str] = []
    stamps = {"iran": "2026-11-18T16:30:59+00:00", "poland": "2026-11-27T16:40:32Z"}
    pages_doc = {"iran": {"details": {"alert_status": ["avoid_all_travel_to_whole_country"], "country": {"name": "Iran"}}},
                 "poland": {"details": {"alert_status": [], "country": {"name": "Poland"}, "change_description": "Terrorism"}}}

    def get(url: str) -> dict:
        calls.append(url)
        if url == adv.FEEDS["gb"]:
            return _uk_index(stamps)
        slug = url.rsplit("/", 1)[-1]
        return pages_doc.get(slug, {"details": {"alert_status": [], "country": {"name": "Nowhere"}}})

    rows, pages = adv.read_uk(get, {}, gap=0)
    assert rows["IRN"]["level"] == 4 and rows["POL"]["level"] == 1 and rows["POL"]["note"] == "Terrorism"
    first = len(calls)
    calls.clear()
    stamps["poland"] = "2026-11-29T09:00:00Z"
    pages_doc["poland"]["details"]["alert_status"] = ["avoid_all_travel_to_parts"]
    rows, pages = adv.read_uk(get, pages, gap=0)
    assert len(calls) == 2 and first > 100  # the index and Poland only
    assert rows["POL"]["level"] == 2 and rows["POL"]["parts"]


def test_refresh_logs_changes_and_briefing_cards(tmp_path):
    texts = {adv.FEEDS["nz"]: nz_page(NZ_ROWS * 1), adv.FEEDS["au"]: AU_RSS, adv.FEEDS["us"]: US_RSS}
    many = [{"code": c, "link": {"title": c, "href": f"/destinations/{c}"}, "adviceLevel": "low", "updatedDate": "1 January 2026"}
            for c in ("fr", "de", "it", "es", "pt", "gr", "nl", "be", "at", "ch", "se", "no", "dk", "fi", "ie", "is", "pl", "cz", "sk", "hu",
                      "ro", "bg", "hr", "si", "ee", "lv", "lt", "jp", "kr", "sg", "my", "th", "vn", "ph", "id", "in", "lk", "np", "cn", "mn",
                      "ca", "us", "mx", "br", "cl", "pe", "co", "uy", "py", "bo", "ec", "fj", "ws", "to", "vu")]
    texts[adv.FEEDS["nz"]] = nz_page(NZ_ROWS + many)

    def fail(url):
        raise OSError("no network in tests")

    a = adv.Advisories(folder=tmp_path, fetch_text=lambda u: texts[u] if u in texts else fail(u), fetch_json=fail, gap=0)
    a.refresh(force=True)
    w = a.world(on=False)
    regs = {r["id"]: r for r in w["registers"]}
    assert regs["nz"]["count"] >= 50 and regs["gb"]["error"] and regs["au"]["error"]  # AU/US fixtures are too short to trust
    assert w["countries"]["AFG"]["nz"]["level"] == 4
    assert a.changes() == []
    rows2 = [dict(r, adviceLevel="avoid") if r["code"] == "bh" else r for r in NZ_ROWS] + many
    texts[adv.FEEDS["nz"]] = nz_page(rows2)
    a.refresh(force=True)
    ch = a.changes()
    assert len(ch) == 1 and ch[0]["entity"] == "BHR" and ch[0]["from"] == 3 and ch[0]["to"] == 4
    assert a.changes(entity="BHR") and not a.changes(entity="AFG")

    def card(kind, key, title, **kw):
        return {"kind": kind, "key": key, "title": title, **kw}

    cards = adv.change_cards(ch, [], card, {"BHR": "Bahrain"})
    assert cards[0]["title"] == "Bahrain: NZ travel advice now do not travel" and cards[0]["tone"] == "bad"
    # another register's change shows only for key countries, a move to "do not travel", or on the country's own page
    other = [{**ch[0], "register": "us", "to": 3}]
    assert adv.change_cards(other, [], card) == [] and adv.change_cards(other, ["BHR"], card)
    assert adv.change_cards(other, [], card, entity="BHR")


def test_strictest():
    assert adv.strictest({"nz": {"level": 2}, "us": {"level": 4}, "au": {"level": 4}, "gb": None}) == {"level": 4, "by": ["us", "au"]}
    assert adv.strictest({"nz": {"level": 0}}) is None
