"""Ready-made land use for New Zealand, worked out in the background once a month.

The live table (landuse.py) reads the map's pieces for every new view, which takes a while for wide
views. Here New Zealand is read once a month at the same detail (zoom 13 map pieces) and kept as:

* squares: each zoom 13 piece as 64 x 64 squares (about 60 m across in New Zealand), each square a
  16-bit mask of the kinds drawn on it (bit i = the i-th kind in landuse KINDS order, which is also the
  "more exact kind first" order used to count overlaps once; bit 15 = water);
* classes: per piece, the area of each map class (residential, wood...), for "made of";
* areas: every land use area after joining the pieces it was cut into, with its size, middle and name,
  for counts and the biggest areas.

A view inside New Zealand is then added up from these in about a second. Close-in views (zoom 14)
are still read live, which is quick and more exact.
"""
from __future__ import annotations

import logging
import math
import sqlite3
import threading
import time
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from worldmodel_contract import landuse as lu
from worldmodel_contract import local

from worldmodel_api import quiet
from worldmodel_api import landuse as L

log = logging.getLogger(__name__)

ZOOM = 13
SIDE = 64                      # squares per piece side
BLOCK = 8                      # pieces per block side (a block is worked out at once)
FINE = 4                       # each square drawn as 4 x 4 smaller ones, so its share is true
WATER_BIT = 15
KIND_IDS = list(lu.KINDS)      # bit order = priority order
NZ_BOX = (165.8, -47.6, 178.9, -34.0)  # main islands, Stewart Island and the near islands (not the Chathams)
EVERY_DAYS = 30
ATTRIBUTION = ("Land use: OpenStreetMap contributors (ODbL), via OpenFreeMap's map detail; worked out here once a month "
               "for all of New Zealand on squares about 60 m across")


def _path() -> Path:
    return local.home() / "live" / "landuse" / "nz" / "ready.sqlite"


# ----------------------------------------------------------------------------- status
_state: dict = {"state": "idle"}
_lock = threading.Lock()


def _meta(con: sqlite3.Connection) -> dict:
    return dict(con.execute("SELECT key, value FROM meta").fetchall())


def status() -> dict:
    """Whether the ready-made data is there, how old it is, and how far a build in progress has got."""
    out: dict = {}
    p = _path()
    if p.is_file():
        try:
            with sqlite3.connect(p) as con:
                m = _meta(con)
            out = {"built": m.get("built"), "pieces": int(m.get("pieces", 0)), "missing": int(m.get("missing", 0))}
        except sqlite3.Error:
            out = {}
    with _lock:
        return {**out, **_state}


def ready() -> bool:
    return _path().is_file()


def covers(box) -> bool:
    w, s, e, n = box
    W, S, E, N = NZ_BOX
    return w >= W and s >= S and e <= E and n <= N


# ----------------------------------------------------------------------------- building
def _nz_land():
    """New Zealand's outline in Web Mercator, widened by 2 km so coastal pieces are kept."""
    g = L._country_shape("NZL")
    if g is None:
        raise RuntimeError("New Zealand's outline is missing from the map shapes")
    return g.buffer(2000)


def _fetch_quiet(z: int, x: int, y: int) -> bytes | None:
    """A map piece, from the copy kept here if there is one, else online without keeping it (a whole
    country of pieces would fill the disk)."""
    p = L._cache(z, x, y)
    if p.is_file() and time.time() - p.stat().st_mtime < L.KEEP_DAYS * 86400:
        return p.read_bytes()
    r = L._client().get(L._tiles_url().replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y)))
    if r.status_code in (204, 404):
        return b""
    r.raise_for_status()
    return r.content


def _blocks(land) -> list[tuple[int, int, list[tuple[int, int]]]]:
    """(block x, block y, the zoom 13 pieces in it that touch New Zealand)."""
    from shapely.geometry import box as sbox
    from shapely.prepared import prep

    pl = prep(land)
    out: dict[tuple[int, int], list] = {}
    for x, y in L.pieces_for(land, ZOOM):
        if pl.intersects(sbox(*L.tile_box(ZOOM, x, y))):
            out.setdefault((x // BLOCK, y // BLOCK), []).append((x, y))
    return [(bx, by, sorted(v)) for (bx, by), v in sorted(out.items())]


def _block_box(bx: int, by: int):
    from shapely.geometry import box as sbox

    x0, _, _, y1 = L.tile_box(ZOOM, bx * BLOCK, by * BLOCK)
    _, y0, x1, _ = L.tile_box(ZOOM, bx * BLOCK + BLOCK - 1, by * BLOCK + BLOCK - 1)
    return sbox(x0, y0, x1, y1)


def _name_of(part, named, tree) -> str | None:
    if tree is None:
        return None
    best, nm = 0.0, None
    for i in tree.query(part):
        try:
            ov = named[i][0].intersection(part).area
        except Exception:  # noqa: BLE001 - a bad shape only loses its name
            continue
        if ov > best:
            best, nm = ov, named[i][1]
    return nm


def work_block(bx: int, by: int, pieces: list[tuple[int, int]], land, fetch=None) -> dict:
    """One block: its squares per piece, classes per piece, areas wholly inside the block and the
    areas that reach its edge (joined with the neighbours' at the end)."""
    import numpy as np
    from shapely.strtree import STRtree

    bb = _block_box(bx, by)
    area = L._overlay("intersection", bb, land)
    if area is None:
        return {"tiles": {}, "classes": [], "parts": [], "edge": {}, "missing": 0}
    want = set(pieces)
    got = L.read_pieces(area, ZOOM, fetch or _fetch_quiet)
    # squares for the whole block, then cut per piece
    n = BLOCK * SIDE
    minx, _, _, maxy = bb.bounds
    px = (bb.bounds[2] - minx) / n
    bits = np.zeros((n, n), dtype=np.uint16)
    for i, k in enumerate(KIND_IDS):
        u = L._union([g for g, _, _ in got["kinds"][k]])
        if u is not None:
            bits |= (L._mask(u, (minx, maxy, px), (n, n), FINE).astype(np.uint16) << i)
    w = L._union(got["water"])
    if w is not None:
        bits |= (L._mask(w, (minx, maxy, px), (n, n), FINE).astype(np.uint16) << WATER_BIT)
    tiles = {}
    for (x, y) in want:
        i, j = (x - bx * BLOCK) * SIDE, (y - by * BLOCK) * SIDE
        tiles[(x, y)] = bits[j:j + SIDE, i:i + SIDE].copy()
    # classes per piece (by where each piece of map lies)
    size = 2 * L.HALF / 2 ** ZOOM
    classes: dict[tuple, float] = {}
    for k, items in got["kinds"].items():
        for g, c, _ in items:
            pt = g.representative_point()
            x, y = int((pt.x + L.HALF) // size), int((L.HALF - pt.y) // size)
            key = (x, y, k, c or "other")
            classes[key] = classes.get(key, 0.0) + L.true_km2(g)
    # areas: joined within the block; those touching the block's edge wait for the neighbours
    edge_line = bb.exterior.buffer(1.0)
    parts, edge = [], {}
    for k, items in got["kinds"].items():
        u = L._union([g for g, _, _ in items])
        if u is None:
            continue
        named = [(g, nm) for g, _, nm in items if nm]
        tree = STRtree([g for g, _ in named]) if named else None
        for p in getattr(u, "geoms", [u]):
            if p.intersects(edge_line):
                edge.setdefault(k, {"parts": [], "named": []})["parts"].append(p)
            else:
                parts.append(_part(k, p, _name_of(p, named, tree)))
        if k in edge:
            edge[k]["named"] += [(g.simplify(5), nm) for g, nm in named if g.intersects(edge_line)]
    return {"tiles": tiles, "classes": [(*key, v) for key, v in classes.items()], "parts": parts, "edge": edge,
            "missing": got["missing"]}


def _part(k: str, p, name: str | None) -> tuple:
    pt = p.representative_point()
    lon, lat = L.unmerc(pt.x, pt.y)
    return (k, name, round(L.true_km2(p), 6), round(lon, 5), round(lat, 5))


def _create(con: sqlite3.Connection) -> None:
    con.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE tiles (x INTEGER, y INTEGER, mask BLOB, PRIMARY KEY (x, y));
        CREATE TABLE classes (x INTEGER, y INTEGER, kind TEXT, class TEXT, km2 REAL);
        CREATE INDEX classes_xy ON classes (x, y);
        CREATE TABLE parts (kind TEXT, name TEXT, km2 REAL, lon REAL, lat REAL);
        CREATE INDEX parts_ll ON parts (lon, lat);
    """)


def build(fetch=None, progress: Callable[..., None] | None = None, land=None) -> dict:
    """Works out all of New Zealand into a new file and swaps it in when done."""
    from shapely.strtree import STRtree

    land = land if land is not None else _nz_land()
    blocks = _blocks(land)
    total = sum(len(t) for _, _, t in blocks)
    out = _path()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    missing = 0
    try:
        _create(con)
        edges: dict[str, dict] = {}
        done = 0
        for bx, by, pieces in blocks:
            b = work_block(bx, by, pieces, land, fetch)
            missing += b["missing"]
            con.executemany("INSERT INTO tiles VALUES (?, ?, ?)",
                            [(x, y, zlib.compress(m.tobytes(), 6)) for (x, y), m in b["tiles"].items() if m.any()])
            con.executemany("INSERT INTO classes VALUES (?, ?, ?, ?, ?)", b["classes"])
            con.executemany("INSERT INTO parts VALUES (?, ?, ?, ?, ?)", b["parts"])
            for k, e in b["edge"].items():
                d = edges.setdefault(k, {"parts": [], "named": []})
                d["parts"] += e["parts"]
                d["named"] += e["named"]
            con.commit()
            done += len(pieces)
            if progress:
                progress(done, total)
        if progress:
            progress(total, total, "joining areas cut by the blocks")
        for k, e in edges.items():
            u = L._union(e["parts"])
            if u is None:
                continue
            named = e["named"]
            tree = STRtree([g for g, _ in named]) if named else None
            con.executemany("INSERT INTO parts VALUES (?, ?, ?, ?, ?)",
                            [_part(k, p, _name_of(p, named, tree)) for p in getattr(u, "geoms", [u])])
        built = datetime.now(UTC).isoformat(timespec="seconds")
        con.executemany("INSERT INTO meta VALUES (?, ?)", [("built", built), ("pieces", str(total)),
                                                         ("missing", str(missing)), ("zoom", str(ZOOM)),
                                                         ("side", str(SIDE))])
        con.commit()
    finally:
        con.close()
    tmp.replace(out)
    return {"built": built, "pieces": total, "missing": missing}


def start_build() -> bool:
    """Starts a build in the background unless one is running."""
    with _lock:
        if _state.get("state") == "working":
            return False
        _state.clear()
        _state.update(state="working", done=0, of=0, step="map pieces read")

    def prog(i: int, of: int, step: str = "map pieces read") -> None:
        with _lock:
            _state.update(state="working", done=i, of=of, step=step)

    def go() -> None:
        try:
            from worldmodel_api import offload

            r = offload.run(build, progress=prog)  # in the helper program beside the API (offload.py)
            log.info("landuse: New Zealand ready-made land use built (%s pieces, %s missing)", r["pieces"], r["missing"])
            with _lock:
                _state.clear()
                _state.update(state="idle")
        except Exception as exc:  # noqa: BLE001 - shown in the panel, tried again later
            log.warning("landuse: New Zealand ready-made land use: %s", exc)
            with _lock:
                _state.clear()
                _state.update(state="failed", error=str(exc), at=time.time())

    threading.Thread(target=go, daemon=True, name="landuse-nz").start()
    return True


def due() -> bool:
    st = status()
    if not st.get("built"):
        return True
    try:
        age = datetime.now(UTC) - datetime.fromisoformat(st["built"])
    except ValueError:
        return True
    return age.total_seconds() > EVERY_DAYS * 86400


def start(settings: Callable[[], dict], first_wait: float = 180, every: float = 6 * 3600) -> None:
    """While the app runs: builds New Zealand's ready-made land use when it is missing or a month old."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            quiet.wait_turn(settings, "NZ ready-made land use", "night")  # waits for a quiet moment in quiet hours (quiet.py)
            try:
                if settings().get("landuse_nz_ready", True) and due():
                    start_build()
            except Exception as exc:  # noqa: BLE001 - tried again next time
                log.warning("landuse ready: %s", exc)
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="landuse-nz-timer").start()


# ----------------------------------------------------------------------------- reading a view
def _read_squares(con: sqlite3.Connection, box):
    """The view's squares as one array (zoom 13 pieces x 64), its origin, and which squares are inside the box."""
    import numpy as np

    sq = L.tiles_for(box, ZOOM)
    xs = sorted({x for x, _ in sq})
    ys = sorted({y for _, y in sq})
    x0, y0 = xs[0], ys[0]
    W, H = (xs[-1] - x0 + 1) * SIDE, (ys[-1] - y0 + 1) * SIDE
    bits = np.zeros((H, W), dtype=np.uint16)
    seen = np.zeros((H, W), dtype=bool)
    rows = con.execute("SELECT x, y, mask FROM tiles WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
                       [xs[0], xs[-1], ys[0], ys[-1]]).fetchall()
    for x, y, blob in rows:
        m = np.frombuffer(zlib.decompress(blob), dtype=np.uint16).reshape(SIDE, SIDE)
        i, j = (x - x0) * SIDE, (y - y0) * SIDE
        bits[j:j + SIDE, i:i + SIDE] = m
        seen[j:j + SIDE, i:i + SIDE] = True
    minx, _, _, maxy = L.tile_box(ZOOM, x0, y0)
    px = 2 * L.HALF / 2 ** ZOOM / SIDE
    bx0, by0 = L.merc(box[0], box[1])
    bx1, by1 = L.merc(box[2], box[3])
    cx = minx + (np.arange(W) + 0.5) * px
    cy = maxy - (np.arange(H) + 0.5) * px
    inside = ((cy >= by0) & (cy <= by1))[:, None] & ((cx >= bx0) & (cx <= bx1))[None, :]
    # pieces kept are those touching land; the rest of the view is open sea
    bits[~seen] = 1 << WATER_BIT
    return bits, (minx, maxy, px), inside, (x0, y0, xs[-1], ys[-1])


def view(box) -> dict:
    """The live view's answer (same shape), added up from the ready-made squares and areas."""
    import numpy as np

    with sqlite3.connect(_path()) as con:
        meta = _meta(con)
        bits, origin, inside, (x0, y0, x1, y1) = _read_squares(con, box)
        km2 = L._pixel_km2(origin, bits.shape[0])[:, None] * np.ones((1, bits.shape[1]))
        area_km2 = L.true_km2(L.box_geom(box))
        water = inside & ((bits >> WATER_BIT) & 1).astype(bool)
        water_km2 = float(km2[water].sum())
        # the first kind set on a square is the one it counts for once
        low = np.full(bits.shape, -1, dtype=np.int8)
        for i in range(len(KIND_IDS) - 1, -1, -1):
            low[((bits >> i) & 1).astype(bool)] = i
        # classes: each piece's share inside the view
        frac: dict[tuple[int, int], float] = {}
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                i, j = (x - x0) * SIDE, (y - y0) * SIDE
                f = float(inside[j:j + SIDE, i:i + SIDE].mean())
                if f > 0:
                    frac[(x, y)] = f
        made: dict[str, dict[str, float]] = {}
        for x, y, k, c, v in con.execute("SELECT x, y, kind, class, km2 FROM classes WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
                                         [x0, x1, y0, y1]).fetchall():
            f = frac.get((x, y), 0.0)
            if f:
                made.setdefault(k, {})[c] = made.setdefault(k, {}).get(c, 0.0) + v * f
        w, s, e, n = box
        parts: dict[str, list] = {}
        for k, nm, a, lon, lat in con.execute("SELECT kind, name, km2, lon, lat FROM parts WHERE lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?",
                                              [w, e, s, n]).fetchall():
            parts.setdefault(k, []).append((a, nm, lon, lat))
    kinds = []
    mapped = 0.0
    for i, k in enumerate(KIND_IDS):
        label, colour, _ = lu.KINDS[k]
        on = inside & ((bits >> i) & 1).astype(bool)
        once = inside & (low == i)
        once_km2 = float(km2[once].sum())
        mapped += once_km2
        ps = sorted(parts.get(k, []), key=lambda p: -p[0])
        kinds.append({"id": k, "label": label, "colour": colour, "km2": round(float(km2[on].sum()), 4),
                      "once_km2": round(once_km2, 4), "count": len(ps),
                      "made_of": {c: round(v, 4) for c, v in sorted(made.get(k, {}).items(), key=lambda kv: -kv[1])},
                      "biggest": [{"name": nm, "km2": round(a, 4), "lon": lon, "lat": lat} for a, nm, lon, lat in ps[:5]]})
    return {"box": list(box), "zoom": ZOOM, "pieces": len(L.tiles_for(box, ZOOM)), "missing": 0,
            "area_km2": round(area_km2, 3), "water_km2": round(water_km2, 3),
            "land_km2": round(max(area_km2 - water_km2, 0.0), 3), "mapped_km2": round(mapped, 3), "kinds": kinds,
            "worked_out": meta.get("built"), "ready": {"built": meta.get("built"), "square_m": _square_m(box)},
            "attribution": ATTRIBUTION, "_bits": (bits, origin, inside)}


def _square_m(box) -> int:
    lat = (box[1] + box[3]) / 2
    return round(2 * L.HALF / 2 ** ZOOM / SIDE * math.cos(math.radians(lat)))


def masks_on(bits_origin, origin, shape) -> dict:
    """Each kind's squares resampled onto another picture's pixels (nearest square), for the satellite step."""
    import numpy as np

    bits, (minx, maxy, px), inside = bits_origin
    ominx, omaxy, opx = origin
    H, W = shape
    cx = ominx + (np.arange(W) + 0.5) * opx
    cy = omaxy - (np.arange(H) + 0.5) * opx
    ix = np.clip(((cx - minx) / px).astype(int), 0, bits.shape[1] - 1)
    iy = np.clip(((maxy - cy) / px).astype(int), 0, bits.shape[0] - 1)
    sub = bits[np.ix_(iy, ix)]
    ins = inside[np.ix_(iy, ix)]
    return {k: (((sub >> i) & 1).astype(bool) & ins) for i, k in enumerate(KIND_IDS)}
