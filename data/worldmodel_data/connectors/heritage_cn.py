"""China's protected historic places for the historic_places layer (connectors/heritage.py).

Wikidata files about 5,700 places of the State Council's list of Major Historical and Cultural
Sites Protected at the National Level (全国重点文物保护单位, Q1188574) with a map point, each with
the list's number (P217 on the listing, e.g. 7-0703-3-001: batch 7, number 703, kind 3 = ancient
building), and about 1,300 more of the provincial lists (designations under Q21055986). Few of them
carry a year built, so the era each is listed under (时代: 明, 辽至清, 新石器时代, 1927年...) is read
from the Chinese Wikipedia pages of the eight national batches and turned into the year that era
began: an estimate, shown as such on the place's card.

The list number's third part is the list's own kind: 1 ancient site, 2 ancient tomb, 3 ancient
building, 4 cave temple or stone carving, 5 modern historic site, 6 other. Ancient buildings and
provincial places are split further by words in their Chinese names (寺 temple, 塔 pagoda, 城 wall...).
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

NATIONAL = "Q1188574"  # Major Historical and Cultural Site Protected at the National Level
PROVINCIAL = "Q21055986"  # ... at the Provincial Level (each province's list is a subclass)
LABELS = "en,zh-hans,zh-cn,zh"
BATCHES = "一二三四五六七八"
# Batch 7's list is split by the list's kinds into six pages
BATCH7_PARTS = ("古遗址", "古墓葬", "古建筑", "石窟寺及石刻", "近现代重要史迹及代表性建筑", "其他文物保护单位")
WIKI_RAW = "https://zh.wikipedia.org/w/index.php?title={}&action=raw"
CODE = re.compile(r"^\s*(\d{1,2})-(\d{4})-(\d)-(\d{3})\s*$")
LIST_KIND = {"1": "site", "2": "tomb", "3": "building", "4": "carving", "5": "modern", "6": "building"}
LIST_WORD = {"1": "ancient site", "2": "ancient tomb", "3": "ancient building", "4": "cave temple or stone carving",
             "5": "modern historic site", "6": "other"}


def era_pages() -> list[tuple[str, str]]:
    """(file stem, address) of each Chinese Wikipedia page listing a national batch."""
    out = []
    for i, n in enumerate(BATCHES, 1):
        if n == "七":
            out += [(f"cn_list_7_{j}", WIKI_RAW.format(quote(f"第七批全国重点文物保护单位中的{p}")))
                    for j, p in enumerate(BATCH7_PARTS, 1)]
        else:
            out.append((f"cn_list_{i}", WIKI_RAW.format(quote(f"第{n}批全国重点文物保护单位"))))
    return out


SELECT = ("SELECT ?e ?eLabel ?zh ?class ?classLabel ?code ?inc ?opened ?built ?gone ?cons ?img ?cat ?site ?osmw ?osmr ?nz "
          "?desigLabel ?coord ?iso3 ?links ?article ?voyage WHERE {")


def queries(fields: str) -> list[tuple[str, str]]:
    """The national list (with each place's list number) and the provincial lists (places not
    also on the national one), every place with a map point, whatever its Wikipedias."""
    zh = '\n  OPTIONAL { ?e rdfs:label ?zh FILTER(lang(?zh) = "zh") }'
    body = fields.replace('wikibase:language "en"', f'wikibase:language "{LABELS}"')
    national = SELECT + f"""
  ?e p:P1435 ?listing ; wikibase:sitelinks ?links ; wdt:P625 ?coord .
  ?listing ps:P1435 wd:{NATIONAL} .
  OPTIONAL {{ ?listing pq:P217 ?code }}
  OPTIONAL {{ ?e wdt:P31 ?class }}""" + zh + body
    provincial = SELECT + f"""
  ?d wdt:P279 wd:{PROVINCIAL} .
  ?e wdt:P1435 ?d ; wikibase:sitelinks ?links ; wdt:P625 ?coord .
  FILTER NOT EXISTS {{ ?e wdt:P1435 wd:{NATIONAL} }}
  OPTIONAL {{ ?e wdt:P31 ?class }}""" + zh + body
    return [("places_cn_national", national), ("places_cn_provincial", provincial)]


def batch_queries(fields: str) -> list[tuple[str, str]]:
    """The national list one batch at a time, for when the whole list runs past the query
    service's 60 seconds (it took about 45 live in December 2026); places with no list number
    are left out of these."""
    national = dict(queries(fields))["places_cn_national"]
    whole = "  OPTIONAL { ?listing pq:P217 ?code }"
    return [(f"places_cn_national__{i}", national.replace(whole, f'  ?listing pq:P217 ?code . FILTER(STRSTARTS(?code, "{i}-"))'))
            for i in range(1, len(BATCHES) + 1)]


# ----------------------------------------------------------------------------- eras
# The year each era began (BC negative), longest names first so 东汉 is not read as 汉
ERAS: dict[str, tuple[int, str]] = {
    "旧石器时代": (-20000, "Old Stone Age"), "更新世": (-20000, "Pleistocene"), "新石器时代": (-7000, "New Stone Age"), "新时器时代": (-7000, "New Stone Age"),
    "石器时代": (-7000, "Stone Age"), "青铜时代": (-2000, "Bronze Age"), "铁器时代": (-800, "Iron Age"),
    "中华人民共和国": (1949, "People's Republic"), "近现代": (1840, "modern times"), "十六国": (304, "Sixteen Kingdoms"),
    "南北朝": (420, "Northern and Southern dynasties"), "五代十国": (907, "Five Dynasties"),
    "西周": (-1046, "Western Zhou"), "东周": (-770, "Eastern Zhou"), "春秋": (-770, "Spring and Autumn"),
    "战国": (-475, "Warring States"), "西汉": (-202, "Western Han"), "东汉": (25, "Eastern Han"), "新莽": (9, "Xin"),
    "三国": (220, "Three Kingdoms"), "西晋": (266, "Western Jin"), "东晋": (317, "Eastern Jin"), "北朝": (386, "Northern dynasties"),
    "南朝": (420, "Southern dynasties"), "北魏": (386, "Northern Wei"), "东魏": (534, "Eastern Wei"), "西魏": (535, "Western Wei"),
    "北齐": (550, "Northern Qi"), "北周": (557, "Northern Zhou"), "五代": (907, "Five Dynasties"), "北宋": (960, "Northern Song"),
    "南宋": (1127, "Southern Song"), "西夏": (1038, "Western Xia"), "南汉": (917, "Southern Han"), "吐蕃": (618, "Tibetan Empire"),
    "南诏": (738, "Nanzhao"), "大理": (937, "Dali"), "渤海": (698, "Balhae"), "高句丽": (-37, "Goguryeo"), "民国": (1912, "Republic"),
    "夏": (-2070, "Xia"), "商": (-1600, "Shang"), "周": (-1046, "Zhou"), "秦": (-221, "Qin"), "汉": (-202, "Han"),
    "魏": (220, "Wei"), "晋": (266, "Jin"), "隋": (581, "Sui"), "唐": (618, "Tang"), "辽": (916, "Liao"), "宋": (960, "Song"),
    "金": (1115, "Jin (Jurchen)"), "元": (1271, "Yuan"), "明": (1368, "Ming"), "清": (1644, "Qing"),
}
_ERA_RE = re.compile("|".join(sorted(map(re.escape, ERAS), key=len, reverse=True)))
_BC = re.compile(r"公元前\s*(\d{1,5})")
_YEAR = re.compile(r"(?<!\d)(\d{3,4})(?:年|(?!\d))")
_CENTURY = re.compile(r"(\d{1,2})世纪")


def era_year(text: str | None) -> tuple[int | None, str | None]:
    """The year an era text began, and the eras in English: '辽至清' -> (916, 'Liao to Qing');
    '1927年' -> (1927, '1927'); '20世纪50年代' -> (1950, ...); '公元前2000年' -> (-2000, ...)."""
    t = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", " ", text or "", flags=re.S)  # a footnote's own dates are not the era's
    t = re.sub(r"<[^>]+>|\[\[|\]\]|\{\{[^}]*\}\}", " ", t).strip()
    if not t:
        return None, None
    years: list[int] = [-int(m) for m in _BC.findall(t)]
    names: list[str] = [f"{-y} BC" for y in years]
    rest = _BC.sub(" ", t).replace("公元", " ")
    if m := _CENTURY.search(rest):
        decade = re.search(r"世纪(\d)0年代", rest)
        y = (int(m.group(1)) - 1) * 100 + (int(decade.group(1)) * 10 if decade else 0)
        years.append(y)
        names.append(f"{y}s")
        rest = _CENTURY.sub(" ", rest)
    words = _ERA_RE.findall(rest)
    numbers = [int(y) for y in _YEAR.findall(rest) if 100 <= int(y) <= 2030]
    years += numbers + [ERAS[w][0] for w in words]
    if not years:
        return None, None
    for w in words:
        if ERAS[w][1] not in names:
            names.append(ERAS[w][1])
    if not names:
        english = rest if re.fullmatch(r"[\d\s年\-－—至、~～]+", rest) else None
        english = english and re.sub(r"\s*(至|－|—|~|～)\s*", "–", english.replace("年", "").strip()).replace("、", ", ")
        return min(years), english or ", ".join(map(str, numbers))
    joiner = " to " if re.search(r"至|－|—|~|～", t) and len(names) == 2 else ", "
    return min(years), joiner.join(names)


def _cells(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    return [c.strip() for c in re.split(r"\|\||\n\|", row)]


def _header(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        for cell in re.split(r"!!|\n!", line.lstrip("!")):
            cell = cell.strip()
            if "|" in cell and not cell.startswith("[["):  # style="width:60px" |序号
                cell = cell.rsplit("|", 1)[1].strip()
            out.append(cell)
    return out


def era_table(wikitext: str) -> dict[str, str]:
    """{list number: era text} from one batch page's tables (the columns are found by their
    headings 编号 and 时代; some pages put each cell on its own line)."""
    out: dict[str, str] = {}
    for table in wikitext.split("{|")[1:]:
        body = table.split("\n|}")[0]
        rows = re.split(r"\n\|-[^\n]*", body)
        head = [ln for ln in rows[0].split("\n") if ln.startswith("!")]
        for r in rows[1:]:
            if r.strip().startswith("!"):
                head = [ln for ln in r.strip().split("\n") if ln.startswith("!")]
        cols = _header(head)
        try:
            ci, ei = next(i for i, c in enumerate(cols) if "编号" in c), next(i for i, c in enumerate(cols) if "时代" in c)
        except StopIteration:
            continue
        for r in rows[1:]:
            if not r.strip() or r.strip().startswith("!"):
                continue
            cells = _cells(r)
            era = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", cells[ei] if len(cells) > max(ci, ei) else "", flags=re.S).strip()
            if CODE.match(cells[ci]) and era:
                out[cells[ci].strip()] = era
    return out


def eras(raw_dir: Path) -> dict[str, str]:
    """{list number: era text} from every batch page saved."""
    out: dict[str, str] = {}
    for p in sorted(raw_dir.glob("cn_list_*.txt")):
        try:
            out.update(era_table(p.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
    return out


# ----------------------------------------------------------------------------- kinds
# Words in a Chinese name, first match wins
NAME_KIND = [
    (re.compile(r"清真寺|礼拜寺"), "temple"), (re.compile(r"教堂|天主堂|福音堂|礼拜堂"), "church"),
    (re.compile(r"故宫|王府|行宫|宫殿|王宫|皇宫"), "palace"),
    (re.compile(r"长城|城墙|城门|城楼|关城|[关堡寨门]$|关隘|炮台|要塞|卫城|所城|土司城|城堡|边墙"), "fort"),
    (re.compile(r"陵|墓|冢|坟"), "tomb"),
    (re.compile(r"石窟|摩崖|造像|石刻|碑|经幢|岩画|画像石"), "carving"),
    (re.compile(r"寺|庙|观|庵|祠|塔|宫|殿|坛|阁|书院|文庙|孔庙|会馆|禅院|喇嘛|佛"), "temple"),
    (re.compile(r"民居|故居|宅|大院|庄园|府第|府|土楼|围屋|村落|古村|古镇|旧居"), "house"),
    (re.compile(r"遗址|故城|古城|城址|窑址"), "site"),
]
CLASS_WORD_KIND = [
    (re.compile(r"archaeolog|paleolithic|neolithic|ancient city|kiln site|ruins", re.I), "site"),
    (re.compile(r"tomb|mausoleum|grave|cemetery|burial", re.I), "tomb"),
    (re.compile(r"grotto|cave|stele|inscription|stone sculpture|rock art", re.I), "carving"),
    (re.compile(r"temple|pagoda|monastery|shrine|mosque|stupa", re.I), "temple"),
    (re.compile(r"city wall|city gate|fort|great wall|mountain pass", re.I), "fort"),
]


def kind(code: str | None, zh: str | None, classes: dict[str, str], base: str) -> str:
    """The kind on the map for a listed place in China: the list's own kind from its number,
    split by words in the Chinese name; for a place with no number (provincial lists), the name's
    words, then its Wikidata classes, then what the general rules made of it (`base`)."""
    m = CODE.match(code or "")
    lk = m.group(3) if m else None
    name = zh or ""
    by_name = next((k for rx, k in NAME_KIND if rx.search(name)), None)
    if lk in ("2", "4", "5"):
        if lk == "5" and by_name in ("church", "fort", "tomb"):
            return by_name
        return LIST_KIND[lk]
    if lk == "1":
        return "fort" if by_name == "fort" else "site"
    if by_name:
        return by_name
    if base not in ("building",):
        return base
    for rx, k in CLASS_WORD_KIND:
        if any(rx.search(v or "") for v in classes.values()):
            return k
    return LIST_KIND.get(lk or "", "building")


def is_ruin(code: str | None, zh: str | None) -> bool:
    """An ancient site (遗址, 故城...) is a ruin today, whatever else it is."""
    m = CODE.match(code or "")
    return bool(re.search(r"遗址|故城|城址|遗存", zh or "")) or bool(m and m.group(3) == "1" and "遗" in (zh or ""))
