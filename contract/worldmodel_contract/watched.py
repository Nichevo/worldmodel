"""Who watched here: which satellites passed over a place, and the public pictures they left (Satellite page).

The idea comes from the open-source Watched app (MIT code; its name is its own). Each satellite that
can see the ground is given a profile: what it carries, how wide a strip it sees (or how far to the side
it can point), how sharp it is, and which public archive holds its pictures. A satellite in the orbit
lists with no profile here is treated as a steerable camera that may point up to 30 degrees to the side.

Every pass gets one of four marks:

    picture   A real picture of the place from this pass is in a public archive (Sentinel-2, Landsat,
              Sentinel-1 radar), or the satellite's camera feeds NASA's daily world picture (VIIRS, MODIS).
    on        A camera that is always on covered the place, but no picture of it was found
              (Sentinel-2 or Landsat in daylight with nothing published yet, weather satellites, Planet).
    could     A steerable or commercial camera, or a radar, was in range. Its owner does not say
              whether it looked.
    passed    It crossed the sky with no camera known to be recording: the space stations, or a
              camera in the dark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# CelesTrak groups read for the pass search (orbit elements, one file each, read at most every 12 hours), and
# by name the satellites whose pictures are searched, as new ones (Sentinel-1C, 1D) can be missing from the groups.
PASS_GROUPS = ("resource", "weather", "planet", "stations", "by_sentinel", "by_landsat")
# Only these from the space stations group: the ISS and China's Tiangong (their core modules).
CREW_IDS = {25544: "ISS", 48274: "Tiangong"}

PAST_DAYS = 7          # "In the last 7 days"
NEXT_DAYS = 3          # or the coming days (no pictures, of course)
MIN_ELEVATION = 10.0   # crew: at least this high in the sky
KEEP_HOURS = 3         # one place's answer is kept this long
DEFAULT_POINT_DEG = 30.0  # a satellite with no profile: may point this far to the side

MARKS = {
    "picture": ("◆", "Picture published"),
    "on": ("◇", "Camera was on, no picture published"),
    "could": ("□", "Could have pointed here"),
    "passed": ("+", "Only passed overhead"),
}


@dataclass(frozen=True)
class Profile:
    """What one satellite (or family, by name) carries and sees."""
    pattern: str              # matched against CelesTrak's OBJECT_NAME (upper case, search)
    kind: str                 # camera | radar | weather | crew | steer | steer_radar | science
    carries: str              # in plain words, for the table
    res_m: float              # sharpest pixel, metres
    swath_km: float = 0.0     # fixed strip width (camera, radar, weather)
    point_deg: float = 0.0    # how far it can point to the side (steer, steer_radar)
    archive: str = ""         # s2 | landsat | s1 | viirs | modis | ""
    daylight: bool = True     # its camera only sees in daylight

    def matches(self, name: str) -> bool:
        return re.search(self.pattern, name.upper()) is not None


PROFILES: tuple[Profile, ...] = (
    Profile(r"^SENTINEL-1B", "science", "Radar, out of service since December 2021", 0, swath_km=50, daylight=False),
    Profile(r"^SENTINEL-2[A-Z]", "camera", "Camera, 10 m, 290 km strip", 10, swath_km=290, archive="s2"),
    Profile(r"^LANDSAT [89]\b", "camera", "Camera, 30 m (15 m grey), 185 km strip", 30, swath_km=185, archive="landsat"),
    # Sentinel-1 looks to one side; its strips (IW, and the wider EW) lie up to about 600 km off the track, either side here.
    Profile(r"^SENTINEL-1[A-Z]", "radar", "Radar, 20 m, sees through cloud and at night", 20, swath_km=1200, archive="s1", daylight=False),
    Profile(r"^SENTINEL-3[A-Z]", "weather", "Ocean and land colour camera, 300 m, 1,270 km strip", 300, swath_km=1270),
    Profile(r"^(SUOMI NPP|NOAA 2[0-9]|JPSS)", "weather", "VIIRS camera, 375 m, 3,000 km strip (NASA's daily world picture)", 375,
            swath_km=3040, archive="viirs"),
    Profile(r"^(TERRA|AQUA)$", "weather", "MODIS camera, 250 m, 2,330 km strip (NASA's daily world picture)", 250, swath_km=2330, archive="modis"),
    Profile(r"^(METOP|NOAA 1[5-9]|FENGYUN 3|FY-3|METEOR-M)", "weather", "Weather camera (infrared too), about 1 km, 2,900 km strip", 1000,
            swath_km=2900, daylight=False),
    Profile(r"^SENTINEL-5P", "weather", "Air-quality camera (gases), 5 km, 2,600 km strip", 5500, swath_km=2600),
    Profile(r"^(DMSP|WSF-M|HAIYANG-1)", "weather", "Weather or ocean-colour camera, 0.5-1 km, wide strip", 600, swath_km=2500, daylight=False),
    # Science satellites: measure sea and ice height, soil moisture, gravity, gases or the air, with no camera.
    Profile(r"^(SENTINEL-6|JASON|SWOT|ICESAT|SMAP|SMOS|GOSAT|MICROCARB|CRYOSAT|GRACE|AURA|SARAL|GPM|TIANMU|IONOSFERA|BIOMASS|SCATSAT|OCO|CALIPSO|"
            r"CLOUDSAT|AEOLUS|EARTHCARE|HAIYANG-2|CFOSAT|COSMIC|SPIRE|LEMUR|PROJECT SUNCATCHER)", "science",
            "Science instruments (sea and ice height, soil moisture, gases, the air), no camera", 0, swath_km=50, daylight=False),
    Profile(r"^YAOGAN", "steer", "Chinese military reconnaissance (camera or radar), not public", 1, point_deg=35, daylight=False),
    Profile(r"^(FLOCK|DOVE|SUPERDOVE)", "camera", "Planet camera, 3 m, about 25 km strip (pictures sold, not public)", 3, swath_km=25),
    Profile(r"^(SKYSAT|PELICAN|TANAGER)", "steer", "Planet SkySat or Pelican, steerable, 0.5-1 m", 0.5, point_deg=30),
    Profile(r"^(WORLDVIEW|GEOEYE|LEGION|WV LEGION)", "steer", "Vantor (Maxar) steerable camera, 0.3 m", 0.3, point_deg=35),
    Profile(r"^(PLEIADES|PNEO|SPOT [67])", "steer", "Airbus steerable camera, 0.3-1.5 m", 0.5, point_deg=35),
    Profile(r"^(BLACKSKY|GLOBAL-)", "steer", "BlackSky steerable camera, about 1 m", 1, point_deg=35),
    Profile(r"^(JILIN|SUPERVIEW|GAOFEN|GF-|ZIYUAN|ZY-|BEIJING)", "steer", "Chinese steerable camera, 0.5-2 m", 0.75, point_deg=30),
    Profile(r"^(KOMPSAT-[23]|CARTOSAT|RESURS|KANOPUS|SATELLOGIC|NEWSAT|DMC)", "steer", "Steerable camera, about 0.5-5 m", 1, point_deg=30),
    Profile(r"^(ICEYE|CAPELLA|UMBRA|RADARSAT|RCM|TERRASAR|TANDEM|COSMO-SKYMED|CSG|SAOCOM|KOMPSAT-5|NOVASAR|PAZ|ALOS)", "steer_radar",
            "Radar, steerable, 0.25-3 m, sees through cloud and at night", 1, point_deg=45, daylight=False),
)

# Strip widths are where a camera looks; the ground it can see at all is much wider.
NO_PROFILE = Profile(r".", "steer", "Earth-watching satellite (camera not known), steerable", 5, point_deg=DEFAULT_POINT_DEG)
CREW = Profile(r".", "crew", "Crew on board, no camera known to be recording", 0, daylight=False)


def profile_for(name: str, norad: int | None = None) -> Profile:
    if norad in CREW_IDS:
        return CREW
    return next((p for p in PROFILES if p.matches(name or "")), NO_PROFILE)


def platform_key(name: str) -> str:
    """One spelling for a satellite name in the orbit lists and in an archive (SENTINEL-2A, Sentinel-2A,
    landsat-9, LANDSAT 9 -> SENTINEL2A, LANDSAT9)."""
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


# Archives searched (Microsoft Planetary Computer, keyless). A picture is matched to the pass of the same
# satellite whose closest approach falls from 10 minutes before to 60 minutes after the picture's time
# (Sentinel-2's time is when the strip started being recorded, up to minutes before it reached the place).
MATCH_BEFORE_MIN = 10
MATCH_AFTER_MIN = 60
ARCHIVES = {
    "s2": {"collection": "sentinel-2-l2a", "set": "s2scene", "zoom": 13, "res": "10 m"},
    "landsat": {"collection": "landsat-c2-l2", "set": "lsscene", "zoom": 12, "res": "30 m", "platforms": ["landsat-8", "landsat-9"]},
    "s1": {"collection": "sentinel-1-grd", "set": "s1scene", "zoom": 12, "res": "20 m"},
}
LANDSAT_ITEM = r"^L[CE]0[89]_L2SP_\d{6}_\d{8}_(\d{8}_)?\d{2}_T[12]$"   # Planetary Computer: LC09_L2SP_160043_20261221_02_T1
S1_ITEM = r"^S1[A-D]_[A-Z0-9]{2}_GRD[A-Z]_[A-Z0-9_]+$"
# Landsat scene tiles in true colour (the same look as the Landsat timelapse) and Sentinel-1 radar in grey.
PC_ITEM = "https://planetarycomputer.microsoft.com/api/data/v1/item/tiles/WebMercatorQuad/{z}/{x}/{y}@1x?collection={collection}&item={item}&{query}"
LS_SCENE_QUERY = ("assets=red&assets=green&assets=blue&nodata=0&format=png"
                  "&color_formula=gamma+RGB+2.7,+saturation+1.5,+sigmoidal+RGB+15+0.55")
S1_SCENE_QUERY = "assets=vv&rescale=0,600&nodata=0&format=png"
# Cloud at the place itself, not the whole scene: Sentinel-2's scene classes and Landsat's quality bits.
PC_POINT = "https://planetarycomputer.microsoft.com/api/data/v1/item/point/{lon},{lat}?collection={collection}&item={item}&assets={asset}"
S2_CLOUD_CLASSES = {3: "cloud shadow", 8: "cloudy", 9: "cloudy", 10: "thin cloud", 11: "snow or ice"}
LS_CLOUD_BITS = {3: "cloudy", 4: "cloud shadow", 2: "thin cloud", 1: "cloudy"}   # QA_PIXEL bit -> what it means

# NASA's daily world pictures, for the satellites whose cameras feed them (a picture of the whole day).
GIBS_DAILY = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/{day}/GoogleMapsCompatible_Level9/{z}/{y}/{x}.jpg"
GIBS_DAILY_LAYERS = {
    "SUOMINPP": "VIIRS_SNPP_CorrectedReflectance_TrueColor",
    "NOAA20": "VIIRS_NOAA20_CorrectedReflectance_TrueColor",
    "NOAA21": "VIIRS_NOAA21_CorrectedReflectance_TrueColor",
    "TERRA": "MODIS_Terra_CorrectedReflectance_TrueColor",
    "AQUA": "MODIS_Aqua_CorrectedReflectance_TrueColor",
}

# Weather satellites that hang over one spot on the equator and watch all week. Those NASA's GIBS carries
# (newest infrared picture, cloud tops by temperature); the others are listed with a link.
GEO_SLOTS = (  # (name, longitude, GIBS layer or "", minutes between full pictures, link)
    ("GOES-East", -75.2, "GOES-East_ABI_Band13_Clean_Infrared", 10, "https://www.star.nesdis.noaa.gov/GOES/"),
    ("GOES-West", -137.0, "GOES-West_ABI_Band13_Clean_Infrared", 10, "https://www.star.nesdis.noaa.gov/GOES/"),
    ("Himawari", 140.7, "Himawari_AHI_Band13_Clean_Infrared", 10, "https://www.data.jma.go.jp/mscweb/data/himawari/"),
    ("Meteosat (0°)", 0.0, "", 10, "https://view.eumetsat.int/"),
    ("Meteosat (Indian Ocean)", 45.5, "", 15, "https://view.eumetsat.int/"),
    ("GEO-KOMPSAT-2A", 128.2, "", 10, "https://nmsc.kma.go.kr/"),
    ("Fengyun-4", 105.0, "", 15, "https://www.nsmc.org.cn/"),
    ("INSAT-3D", 82.0, "", 30, "https://www.mosdac.gov.in/"),
)
GIBS_GEO = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/default/"
            "GoogleMapsCompatible_Level6/{z}/{y}/{x}.png")
GEO_MIN_ELEVATION = 10.0   # a geostationary satellite this high in the place's sky sees it well enough

ATTRIBUTION = ("Orbits: CelesTrak (US Space Force data), passes by SGP4. Pictures: Copernicus Sentinel data, Landsat (USGS/NASA), "
               "via Microsoft Planetary Computer; NASA GIBS. Idea from the open-source Watched app.")
