"""Sharper free pictures for Then and now, beyond LINZ: national aerial photos, US NAIP and Maxar Open Data.

    National aerial photos   free map services run by mapping agencies, 8-50 cm, read through the app's
                             own tile service (so they can go to the local AI and be saved):
                               Netherlands  PDOK / Beeldmateriaal Nederland, a new flight every year (CC BY 4.0)
                               France       IGN Géoplateforme, now plus older years by department and the
                                            1950-1995 photos (Licence Ouverte / Etalab 2.0)
                               Switzerland  swisstopo SWISSIMAGE, now plus older years (free use, credit swisstopo)
                               Austria      basemap.at orthophoto, now only (CC BY 4.0)
                               Spain        IGN PNOA, now plus the older PNOA flights (CC BY 4.0, scne.es)
                               USA          USGS National Map imagery, now only (public domain)
                             Each service's own list of years is read once a month where it offers one
                             (Netherlands, Switzerland, Spain); France's is written below.
    NAIP                     the US Department of Agriculture's aerial photos, 30-60 cm, the whole lower 48
                             every two or three years since 2010 (public domain), read from Microsoft Planetary
                             Computer, one picture per year.
    Maxar Open Data          Maxar's very sharp satellite pictures (30-50 cm) released for big disasters, before
                             and after, on Amazon S3 as a STAC catalogue (CC BY-NC 4.0, fine for this personal
                             tool). The app reads the catalogue once a day for new releases and keeps an index of
                             where each picture covers; tiles are cut from Maxar's own files on your computer.

Not added: Denmark (Dataforsyningen needs a free account and token), Belgium and Germany (by region, many
services), UK (APGB is for the public sector only), Norway (Norge i bilder needs a token).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

Box = tuple[float, float, float, float]  # west, south, east, north


@dataclass(frozen=True)
class Layer:
    id: str              # the service's name for it
    label: str           # "2023", "now", "1950-1965"
    year: int            # for the time line (the last year a span covers)
    metres: float | None
    tms: str = ""        # France: the tile matrix set
    fmt: str = "image/jpeg"


@dataclass(frozen=True)
class Aerial:
    id: str
    country: str
    who: str
    boxes: tuple[Box, ...]
    url: str             # {layer} {z} {x} {y}; WMS services get {bbox} (Web Mercator metres) instead of z/x/y
    kind: str            # "xyz" or "wms"
    maxzoom: int
    attribution: str
    licence: str
    layers: tuple[Layer, ...]                      # the built-in list (used until the service's own is read)
    caps: str | None = None                        # where the service lists its years
    page: str = ""
    note: str = ""
    more: dict = field(default_factory=dict)


def _fr(layer: str, label: str, year: int, metres: float, tms: str, fmt: str = "image/jpeg") -> Layer:
    return Layer(layer, label, year, metres, tms, fmt)


AERIALS: tuple[Aerial, ...] = (
    Aerial("nl", "Netherlands", "PDOK, Beeldmateriaal Nederland", ((3.2, 50.7, 7.3, 53.6),),
           "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/{layer}/EPSG:3857/{z}/{x}/{y}.jpeg", "xyz", 20,
           "Aerial photos: Beeldmateriaal Nederland, PDOK (CC BY 4.0)", "CC BY 4.0",
           (Layer("Actueel_orthoHR", "now, 8 cm", 9999, 0.08), Layer("Actueel_ortho25", "now, 25 cm", 9999, 0.25)),
           caps="https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0?request=GetCapabilities&service=wmts",
           page="https://www.pdok.nl/introductie/-/article/luchtfoto-pdok", note="a new flight every spring"),
    Aerial("fr", "France", "IGN Géoplateforme", ((-5.3, 41.3, 9.7, 51.2),),
           "https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&STYLE=normal&TILEMATRIXSET={tms}&FORMAT={fmt}"
           "&LAYER={layer}&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}", "xyz", 19,
           "Aerial photos: IGN, Géoplateforme (Licence Ouverte / Etalab 2.0)", "Licence Ouverte 2.0",
           (_fr("ORTHOIMAGERY.ORTHOPHOTOS", "now, 20 cm", 9999, 0.2, "PM_0_19"),
            *(_fr(f"ORTHOIMAGERY.ORTHOPHOTOS{y}", str(y), y, 0.2 if y >= 2020 else 0.5, "PM_6_19" if y >= 2020 else ("PM_0_18" if 2013 <= y <= 2018 else "PM_6_18"))
              for y in range(2024, 1999, -1)),
            _fr("ORTHOIMAGERY.ORTHOPHOTOS.1980-1995", "1980-1995", 1995, 0.5, "PM_3_18", "image/png"),
            _fr("ORTHOIMAGERY.ORTHOPHOTOS.1965-1980", "1965-1980", 1980, 0.5, "PM_3_18", "image/png"),
            _fr("ORTHOIMAGERY.ORTHOPHOTOS.1950-1965", "1950-1965", 1965, 0.5, "PM_0_18", "image/png")),
           page="https://geoservices.ign.fr/services-geoplateforme-diffusion",
           note="each older year covers only the departments flown that year (blank elsewhere)"),
    Aerial("ch", "Switzerland", "swisstopo SWISSIMAGE", ((5.9, 45.8, 10.5, 47.85),),
           "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage-product/default/{layer}/3857/{z}/{x}/{y}.jpeg", "xyz", 20,
           "Aerial photos: © swisstopo (SWISSIMAGE)", "free use with credit (swisstopo)",
           (Layer("current", "now, 10 cm", 9999, 0.1),),
           caps="https://wmts.geo.admin.ch/EPSG/3857/1.0.0/WMTSCapabilities.xml",
           page="https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10", note="older years at 25-50 cm"),
    Aerial("at", "Austria", "basemap.at", ((9.5, 46.35, 17.2, 49.05),),
           "https://mapsneu.wien.gv.at/basemap/{layer}/normal/google3857/{z}/{y}/{x}.jpeg", "xyz", 20,
           "Aerial photos: basemap.at (CC BY 4.0)", "CC BY 4.0", (Layer("bmaporthofoto30cm", "now, about 30 cm", 9999, 0.3),),
           page="https://basemap.at"),
    Aerial("es", "Spain", "IGN, PNOA", ((-9.4, 35.9, 4.4, 43.9), (-18.2, 27.6, -13.4, 29.5)),
           "https://www.ign.es/wmts/pnoa-ma?request=GetTile&service=WMTS&VERSION=1.0.0&Layer={layer}&Style=default&Format=image/jpeg"
           "&TileMatrixSet=GoogleMapsCompatible&TileMatrix={z}&TileRow={y}&TileCol={x}", "xyz", 20,
           "Aerial photos: PNOA, cedido por © Instituto Geográfico Nacional (CC BY 4.0)", "CC BY 4.0",
           (Layer("OI.OrthoimageCoverage", "now, 25 cm", 9999, 0.25),),
           caps="https://www.ign.es/wms/pnoa-historico?request=GetCapabilities&service=WMS",
           page="https://pnoa.ign.es", note="older PNOA flights from the national archive",
           more={"wms": "https://www.ign.es/wms/pnoa-historico?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&LAYERS={layer}&STYLES="
                        "&CRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg"}),
    Aerial("us", "United States", "USGS The National Map", ((-125.0, 24.4, -66.9, 49.4), (-170.0, 51.0, -129.0, 71.5), (-160.5, 18.8, -154.7, 22.3)),
           "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}", "xyz", 19,
           "Imagery: USGS The National Map (public domain; NAIP and others)", "public domain",
           (Layer("now", "now (mostly NAIP)", 9999, 0.6),), page="https://www.usgs.gov/programs/national-geospatial-program/national-map"),
)
BY_ID = {a.id: a for a in AERIALS}
CAPS_DAYS = 30


def covering(lon: float, lat: float) -> list[Aerial]:
    return [a for a in AERIALS if any(w <= lon <= e and s <= lat <= n for w, s, e, n in a.boxes)]


def parse_caps(aid: str, text: str) -> list[Layer]:
    """The years a service lists in its capabilities document (newest first), as layers."""
    out: list[Layer] = []
    if aid == "nl":
        for name in sorted(set(re.findall(r"<ows:Identifier>(\d{4}_ortho(?:25|HR))</ows:Identifier>", text)), reverse=True):
            y = int(name[:4])
            hr = name.endswith("HR")
            out.append(Layer(name, f"{y}, {'8 cm' if hr else '25 cm'}", y, 0.08 if hr else 0.25))
    elif aid == "ch":
        m = re.search(r"<ows:Identifier>ch\.swisstopo\.swissimage-product</ows:Identifier>(.*?)</Layer>", text, re.S)
        if m:
            years = sorted({int(v) for v in re.findall(r"<Value>(\d{4})(?:\d{4})?</Value>", m.group(1)) if 1940 < int(v) < 2100}, reverse=True)
            out += [Layer(str(y), str(y), y, 0.1 if y >= 2017 else 0.25 if y >= 2005 else 0.5) for y in years]
    elif aid == "es":
        for name in sorted(set(re.findall(r"<Name>([^<]*?(?:19|20)\d{2}[^<]*)</Name>", text)), reverse=True):
            ys = re.findall(r"(?:19|20)\d{2}", name)
            if not ys or not re.fullmatch(r"[A-Za-z0-9_.\-]{3,60}", name):
                continue
            y = int(ys[-1])
            out.append(Layer(name, f"{ys[0]}" + (f"-{ys[-1]}" if ys[0] != ys[-1] else ""), y, 0.5 if y < 2004 else 0.25))
    return out


def layer_ok(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,80}", name or ""))


# ----------------------------------------------------------------------------- NAIP
NAIP_BOXES: tuple[Box, ...] = ((-125.0, 24.4, -66.9, 49.4),)
NAIP_ITEM = r"^[a-z]{2}_[a-z0-9_]{8,80}$"
NAIP_TILE = ("https://planetarycomputer.microsoft.com/api/data/v1/item/tiles/WebMercatorQuad/{z}/{x}/{y}@1x"
             "?collection=naip&item={item}&assets=image&asset_bidx=image%7C1%2C2%2C3&nodata=0&format=png")
NAIP_ATTRIBUTION = "NAIP aerial photos: USDA Farm Production and Conservation (public domain), via Microsoft Planetary Computer"
NAIP_MAXZOOM = 18


def in_naip(lon: float, lat: float) -> bool:
    return any(w <= lon <= e and s <= lat <= n for w, s, e, n in NAIP_BOXES)


# ----------------------------------------------------------------------------- Maxar Open Data
MAXAR_ROOT = "https://maxar-opendata.s3.amazonaws.com/events/"
MAXAR_CATALOG = MAXAR_ROOT + "catalog.json"
MAXAR_ATTRIBUTION = "Maxar Open Data Program (CC BY-NC 4.0)"
MAXAR_MINZOOM = 11      # below this a tile would need too many of Maxar's files
MAXAR_MAXZOOM = 20
MAXAR_MOST_FILES = 6    # files read for one tile at most
MAXAR_EVENT = r"^[A-Za-z0-9][A-Za-z0-9_.\-]{2,80}$"
MAXAR_ACQ = r"^[0-9A-F]{16}$"
# The first digits of a picture's id say which satellite took it.
MAXAR_SATS = {"101": "QuickBird", "102": "WorldView-1", "103": "WorldView-2", "104": "WorldView-3", "105": "GeoEye-1", "10A": "WorldView-4",
              "106": "WorldView Legion", "107": "WorldView Legion"}


def maxar_sat(acq: str) -> str:
    return MAXAR_SATS.get(acq[:3], "Maxar")


# Vantor Open Data: Maxar's free disaster pictures under Maxar's new name. From 2026 on new events go here (one whole
# satellite strip per picture, one cloud-optimised GeoTIFF each); the old Maxar store above keeps the events up to December 2025.
VANTOR_ROOT = "https://vantor-opendata.s3.amazonaws.com/events/"
VANTOR_CATALOG = VANTOR_ROOT + "catalog.json"
VANTOR_ATTRIBUTION = "Vantor Open Data Program, formerly Maxar (CC BY-NC 4.0)"
VANTOR_SATS = {"WV01": "WorldView-1", "WV02": "WorldView-2", "WV03": "WorldView-3", "WV04": "WorldView-4", "GE01": "GeoEye-1",
               "QB02": "QuickBird"}


def vantor_sat(vehicle: str) -> str:
    v = (vehicle or "").upper()
    return VANTOR_SATS.get(v) or ("WorldView Legion" if v.startswith(("LG", "WL")) else "Vantor")


# ICEYE Open SAR Data: sharp radar pictures (sees through cloud and at night) of selected places and events, 2020 on.
# The app reads ICEYE's one-file list of every picture's outline and shows each picture's quick-look GeoTIFF
# (4096 pixels across, 8-bit, placed by ground control points).
ICEYE_ROOT = "https://iceye-open-data-catalog.s3.amazonaws.com/"
ICEYE_LIST = ICEYE_ROOT + "stac-items/summary/footprint-summary-points.geojson"
ICEYE_ATTRIBUTION = "ICEYE Open SAR Data (CC BY 4.0)"
ICEYE_EVENT = "ICEYE-radar"   # all ICEYE pictures are kept under this one made-up event in the index
ICEYE_ACQ = r"^ICEYE_[A-Za-z0-9_]{8,90}$"
ICEYE_QUICKLOOK_PIXELS = 4096

# Planet's disaster pictures (Planet Crisis Response, on Source Cooperative): before and after pictures of big disasters,
# Pelican and SkySat about 0.5-0.8 m, PlanetScope about 3-4 m. The catalogue's own links use PLANET_SITE; the app reads the
# same files straight from the Amazon S3 store behind it.
PLANET_ROOT = "https://s3.us-west-2.amazonaws.com/us-west-2.opendata.source.coop/planet/disasterdata/"
PLANET_SITE = "https://data.source.coop/planet/disasterdata/"
PLANET_CATALOG = PLANET_ROOT + "catalog.json"
PLANET_PAGE = "https://source.coop/planet/disasterdata/"
PLANET_ATTRIBUTION = "Planet Labs PBC, Planet disaster data (CC BY-NC 4.0)"
PLANET_ACQ = r"^\d{8}_[A-Za-z0-9_]{6,60}$"   # one dated picture; the catalogue's three-month mosaics are named otherwise
PLANET_SATS = {"pelican": "Pelican", "skysat": "SkySat", "planetscope": "PlanetScope"}
PLANET_CLOUDIEST = 80   # per cent cloud; pictures with this much or more are left out

# where the pictures' files may be read from (nothing else is ever opened)
PICTURE_ROOTS = (MAXAR_ROOT, VANTOR_ROOT, ICEYE_ROOT, PLANET_ROOT)


def maxar_src_ok(src: str) -> bool:
    """'<event>/<picture id>', as used in tile addresses (Maxar, Vantor, Planet or ICEYE pictures)."""
    ev, _, acq = (src or "").partition("/")
    if ev == ICEYE_EVENT:
        return bool(re.match(ICEYE_ACQ, acq))
    return bool(re.match(MAXAR_EVENT, ev) and (re.match(MAXAR_ACQ, acq) or re.match(PLANET_ACQ, acq)))
