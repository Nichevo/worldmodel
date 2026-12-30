"""Webcams round Auckland that their owners publish on their own pages: beaches, a harbour, a
suburb's sky, an airfield. No agency lists them, so they are typed in here (all looked at on
30 December 2026). Two kinds:

- With a picture: the owner puts its latest still picture on the open web. The card shows it straight
  from the owner's server, only while the card is open, with the owner named and linked.
- Page only (page_only): the card links to the owner's page and shows no picture. The yacht clubs'
  cameras run on PredictWind, whose terms do not allow its content to be shown elsewhere; the tennis
  club keeps all rights; Eden Park says nothing either way about its stream, so it is left there.

Nothing is fetched by the server, saved or counted. YouTube streams are left out on purpose.
Few owners say exactly where the camera stands: most are placed at the beach, club or suburb.
"""

from __future__ import annotations

SURF = "https://windsurf.co.nz/"
ARDMORE = "https://ardmoreairport.co.nz/"
_STILL = f"{ARDMORE}wp-content/themes/ardmore/static/webcams/"

# id, name, kind, latitude, longitude, what it shows, owner, page, picture (None: only on the owner's page)
ROWS: list[tuple] = [
    *((f"surf-{key}", name, "beach", lat, lon, about, "windsurf.co.nz", f"{SURF}windsurf_cam_{page}.asp", f"{SURF}webcams/{pic}")
      for key, name, lat, lon, about, page, pic in (
        ("bayswater", "Bayswater", -36.8184, 174.7679, "Harbour off Bayswater", "bayswater", "bayswater.jpg"),
        ("brownsbay", "Browns Bay", -36.7145, 174.7500, "Boat ramp and beach", "brownsbay", "brownsbay/brownsbay.jpg"),
        ("mairangi", "Mairangi Bay, looking north", -36.7375, 174.7564, "Beach towards Murrays Bay", "mairangibay", "mairangi1_lg.jpg"),
        ("manly", "Big Manly Beach", -36.6300, 174.7584, "Reserve and beach", "manly", "manly/manly_sm.jpg"),
        ("muriwai", "Muriwai", -36.8288, 174.4267, "Golf links and west coast surf", "muriwai", "muriwai/muriwai.jpg"),
        ("orewa", "Orewa, the water", -36.5918, 174.6998, "Sea off the beach", "orewa", "orewa.jpg"),
        ("orewa2", "Orewa, the beach", -36.5925, 174.6993, "Beach", "orewa2", "orewa2.jpg"),
        ("ptchev", "Point Chevalier", -36.8601, 174.6994, "Harbour from the sailing club", "ptchev", "ptchev/ptchev.jpg"),
        ("takapuna", "Takapuna Beach", -36.7864, 174.7750, "Beach and water's edge", "takapuna", "takapuna/takapuna1.jpg"),
        ("takapuna2", "Takapuna, the water", -36.7858, 174.7752, "Sea off the beach", "takapuna2", "takapuna/takapuna2.jpg"),
    )),
    ("greylynn", "Grey Lynn sky", "nature", -36.8601, 174.7389, "Sky over the western suburbs, with a home weather station's readings",
     "Grey Lynn Weather", "https://greylynnweather.net/", "https://greylynnweather.net/jpgwebcam.jpg"),
    ("ardmore-ne", "Ardmore Airport, north east", "nature", -37.0294, 174.9736, "Airfield and sky from the tower", "Ardmore Airport",
     f"{ARDMORE}pilots/weather/", f"{_STILL}northeast.jpg"),
    ("ardmore-sw", "Ardmore Airport, south west", "nature", -37.0300, 174.9731, "Airfield and sky from the tower", "Ardmore Airport",
     f"{ARDMORE}pilots/weather/", f"{_STILL}southwest.jpg"),
    ("wakatere", "Narrow Neck Beach", "beach", -36.8131, 174.8021, "Beach and promenade", "Wakatere Boating Club",
     "https://www.wakatere.org.nz/webcam-and-weather", None),
    ("akarana", "Ōkahu Bay", "city", -36.8496, 174.8105, "Marina and bay", "Royal Akarana Yacht Club", "https://rayc.co.nz/webcam/", None),
    ("squadron", "Westhaven", "city", -36.8350, 174.7475, "Two cameras: the club and the race start", "Royal New Zealand Yacht Squadron",
     "https://rnzys.org.nz/sailing/weather/", None),
    ("bucklands", "Half Moon Bay", "city", -36.8802, 174.8968, "Two cameras: the marina and the ferry terminal", "Bucklands Beach Yacht Club",
     "https://bbyc.org.nz/webcam/", None),
    ("murrays", "Murrays Bay", "beach", -36.7333, 174.7533, "Beach and sea", "Murrays Bay Sailing Club", "https://murraysbay.org/mbsc-webcam/", None),
    ("manly-club", "Manly Sailing Club", "beach", -36.6305, 174.7575, "Two cameras at the club", "Manly Sailing Club",
     "https://www.manlysailingclub.org.nz/webcam.html", None),
    ("gulf-harbour", "Gulf Harbour", "city", -36.6234, 174.7853, "Boat ramp and marina", "Gulf Harbour Yacht Club",
     "https://www.ghyc.co.nz/page/webcam", None),
    ("eden-park", "Eden Park", "city", -36.8753, 174.7460, "The pitch, live from two cameras", "Eden Park", "https://edenpark.co.nz/turf-cam/", None),
    ("campbell-park", "Campbell Park tennis courts", "city", -36.8924, 174.7880, "Courts", "Campbell Park Tennis Club",
     "https://cptc.co.nz/club-camera/", None),
]


def features() -> list[dict]:
    """The cameras as map dots, shaped like cameras.py's."""
    return [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
             "properties": {"id": f"local:{cid}", "name": name, "kind": kind, "source": "local", "about": about, "owner": owner, "page": page,
                            **({"image": image} if image else {"page_only": True})}}
            for cid, name, kind, lat, lon, about, owner, page, image in ROWS]
