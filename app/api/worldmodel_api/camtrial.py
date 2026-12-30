"""A short trial of counting vehicles in traffic camera pictures (city view, "Camera counting trial").

A few NZTA cameras in one city (picked at random, Settings: cam_trial_cameras) have their picture read every few
minutes (cam_trial_every_min) for a set time (cam_trial_hours, a day to start with); a vehicle-finding model (YOLOv10, run
on the CPU with onnxruntime) counts the cars, vans, trucks, buses and motorbikes in each picture. One small copy of the picture per camera per hour is kept, so each hour's figure can be seen with
a picture behind it. Everything the trial uses is counted as it goes (pictures read, bytes downloaded, seconds of
counting, disk used) so its cost can be judged before running it longer or wider.

Two ways of counting (WAYS), picked with cam_trial_close. "close" looks at the whole picture and then at nine
overlapping pieces of it, enlarged, with a mid-sized model (62 MB). Checked by eye on 36 full-size daylight pictures
of Auckland's motorways (29 December 2026, about 500 vehicles a person can make out), it found 59 per cent of them:
most of the near ones, few of the far-off specks. Of its finds in the first 24, about 1 in 40 was wrong.
"quick" is the first trial's way, the whole picture once with the smallest model (9 MB): 12 per cent of the same
vehicles, for about a fiftieth of the work. Neither can count headlights: of 23 pictures taken at dusk even
"close" missed most vehicles, so no picture is read while the sun is down and those hours stay empty, not quiet.

Kept under <data folder>/cities/camtrial: trial.json (what runs and what it has used), counts.jsonl (one line per
picture counted) and pictures/<camera>/<YYYY-MM-DD-HH>.jpg. The model is kept in <data folder>/models.

The counts are vehicles in view in a still picture, not vehicles passing or their speed, and the whole picture is
counted (no road area is marked), so parked cars count too: the city view says so beside them.
"""

from __future__ import annotations

import io
import json
import logging
import random
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from PIL import Image

from worldmodel_api.satellites import sun_elevation
from worldmodel_contract import local
from worldmodel_contract import suburbs as S

log = logging.getLogger(__name__)
UA = {"User-Agent": "worldmodel (personal research tool)"}
MODEL_URL = "https://huggingface.co/onnx-community/{}/resolve/main/onnx/model.onnx"
WAYS = {                   # the model, the pieces across and down (besides the whole picture), and the score a find counts from
    "quick": {"model": "yolov10n", "pieces": 0, "score": 0.35},
    "close": {"model": "yolov10m", "pieces": 3, "score": 0.2},
}
SIZE = 640                 # the model's square input
OVERLAP = 0.15             # neighbouring pieces share this much, so a vehicle on a cut is whole in one of them
SAME = 0.5                 # two finds are one vehicle when they share this much of the smaller
BANNER = 0.085             # the top of NZTA's pictures is a black strip with the time: pieces leave it out
NOTICE = 0.85              # a picture this black is NZTA's "temporarily unavailable" notice, not a road
VEHICLES = {2: "car", 3: "motorbike", 5: "bus", 7: "truck"}  # COCO classes counted
KEEP_WIDTH = 240           # kept pictures are this wide: enough to see traffic, too small for faces or plates


def folder() -> Path:
    p = local.home() / "cities" / "camtrial"
    p.mkdir(parents=True, exist_ok=True)
    return p


def model_path(name: str) -> Path:
    p = local.home() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{name}.onnx"


def _safe(cam_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", cam_id)[:80]


# ----------------------------------------------------------------------------- counting
def letterbox(img: Image.Image, size: int = SIZE) -> tuple[np.ndarray, float, int, int]:
    """The picture scaled to fit a size x size square (grey bars round it), as the model's input."""
    img = img.convert("RGB")
    scale = min(size / img.width, size / img.height)
    w, h = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    left, top = (size - w) // 2, (size - h) // 2
    canvas.paste(img.resize((w, h), Image.BILINEAR), (left, top))
    x = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    return x, scale, left, top


def finds(out: np.ndarray, scale: float, left: int, top: int, x: int = 0, y: int = 0, min_score: float = 0.0) -> np.ndarray:
    """The vehicles in YOLOv10's answer (rows of x1, y1, x2, y2, score, class), placed on the picture that the
    piece at x, y was cut from."""
    r = out.reshape(-1, 6) if out.size else np.zeros((0, 6), dtype=np.float32)
    r = r[(r[:, 4] >= min_score) & np.isin(r[:, 5].astype(int), list(VEHICLES))].astype(float)
    r[:, [0, 2]] = (r[:, [0, 2]] - left) / scale + x
    r[:, [1, 3]] = (r[:, [1, 3]] - top) / scale + y
    return r


def once(r: np.ndarray) -> np.ndarray:
    """The finds with each vehicle kept once, the surest: the whole picture and its pieces see some of them twice."""
    keep: list[int] = []
    area = np.maximum(0, r[:, 2] - r[:, 0]) * np.maximum(0, r[:, 3] - r[:, 1])
    for i in np.argsort(-r[:, 4], kind="stable"):
        k = r[keep]
        w = np.minimum(r[i, 2], k[:, 2]) - np.maximum(r[i, 0], k[:, 0])
        h = np.minimum(r[i, 3], k[:, 3]) - np.maximum(r[i, 1], k[:, 1])
        if not ((w > 0) & (h > 0) & (w * h > SAME * np.minimum(area[i], area[keep]))).any():
            keep.append(int(i))
    return r[keep]


def pieces(width: int, height: int, n: int) -> list[tuple[int, int, int, int]]:
    """n x n overlapping pieces of a picture, under its banner."""
    if not n:
        return []
    top = round(height * BANNER)
    wide, tall = width / (n - (n - 1) * OVERLAP), (height - top) / (n - (n - 1) * OVERLAP)
    return [(round(i * wide * (1 - OVERLAP)), round(top + j * tall * (1 - OVERLAP)), round(i * wide * (1 - OVERLAP) + wide), round(top + j * tall * (1 - OVERLAP) + tall))
            for i in range(n) for j in range(n)]


def notice(img: Image.Image) -> bool:
    """Whether this is NZTA's black "temporarily unavailable" card instead of a road."""
    return float((np.asarray(img.convert("L")) < 12).mean()) > NOTICE


class Down(OSError):
    """NZTA shows its notice instead of a picture."""


def opened(content: bytes) -> Image.Image:
    """A camera's picture; OSError when it is not one, Down when it is NZTA's notice."""
    img = Image.open(io.BytesIO(content))
    img.load()
    if notice(img):
        raise Down("the camera is not available just now")
    return img


def small_copy(img: Image.Image) -> bytes:
    """The small JPEG that is kept of a picture."""
    small, out = img.convert("RGB"), io.BytesIO()
    small.thumbnail((KEEP_WIDTH, KEEP_WIDTH))
    small.save(out, "JPEG", quality=70)
    return out.getvalue()


def keep_picture(base: Path, cam_id: str, img: Image.Image | bytes, t: float, tz: ZoneInfo) -> int:
    """Keep one small copy per camera per hour under base; the bytes it took (0 when that hour has one)."""
    path = base / "pictures" / _safe(cam_id) / f"{datetime.fromtimestamp(t, tz):%Y-%m-%d-%H}.jpg"
    if path.exists():
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(img if isinstance(img, bytes) else small_copy(img))
    return path.stat().st_size


def sun_up(t: float, lat: float, lon: float) -> bool:
    return sun_elevation(lon, lat, 2440587.5, t / 86400) > 0


class Counter:
    """The models, each loaded once (downloaded the first time)."""

    def __init__(self) -> None:
        self.sessions: dict[str, object] = {}
        self.lock = threading.Lock()

    def load(self, client: httpx.Client, used: dict, way: str) -> None:
        name = WAYS[way]["model"]
        with self.lock:
            if name in self.sessions:
                return
            try:
                import onnxruntime as ort
            except ImportError as exc:
                raise RuntimeError("The counting needs onnxruntime: run update.bat to install it.") from exc
            path = model_path(name)
            if not path.exists() or path.stat().st_size < 1_000_000:
                r = client.get(MODEL_URL.format(name), follow_redirects=True, timeout=300)
                r.raise_for_status()
                tmp = local.spare(path)
                tmp.write_bytes(r.content)
                local.swap(tmp, path)
                used["bytes_down"] = used.get("bytes_down", 0) + len(r.content)
            used["model_bytes"] = path.stat().st_size
            t = time.perf_counter()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2  # leave the rest of the PC alone
            self.sessions[name] = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
            used["model_load_s"] = round(time.perf_counter() - t, 2)

    def count(self, img: Image.Image, way: str) -> tuple[dict[str, int], float]:
        """Vehicles by kind, and the seconds it took."""
        how = WAYS[way]
        session = self.sessions[how["model"]]
        img = img.convert("RGB")
        t = time.perf_counter()
        got = []
        for box in [(0, 0, img.width, img.height), *pieces(img.width, img.height, how["pieces"])]:
            x, *placed = letterbox(img.crop(box))
            out = session.run(None, {session.get_inputs()[0].name: x})[0]
            got.append(finds(out, *placed, box[0], box[1], how["score"]))
        kinds = [VEHICLES[int(c)] for c in once(np.concatenate(got))[:, 5]]
        return {k: kinds.count(k) for k in VEHICLES.values()}, time.perf_counter() - t


COUNTER = Counter()


# ----------------------------------------------------------------------------- the trial
def _read(name: str, default):
    try:
        return json.loads((folder() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data) -> None:
    path = folder() / name
    tmp = local.spare(path)
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    local.swap(tmp, path)


def disk_bytes() -> int:
    return sum(p.stat().st_size for p in folder().rglob("*") if p.is_file())


def pick_cameras(cams: list[dict], lat: float, lon: float, km: float, n: int, seed: int | None = None) -> list[dict]:
    """n working cameras with a picture within km of a point, picked at random."""
    near = []
    for f in cams:
        p = f.get("properties") or {}
        lon2, lat2 = (f.get("geometry") or {}).get("coordinates") or [None, None]
        if not p.get("image") or p.get("offline") or lat2 is None:
            continue
        if S.km_between(lat, lon, lat2, lon2) <= km:
            near.append({"id": p["id"], "name": p.get("name"), "about": p.get("about"), "image": p["image"],
                         "lat": lat2, "lon": lon2})
    rnd = random.Random(seed)
    return rnd.sample(near, min(n, len(near)))


class Trial:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.stop_flag = threading.Event()
        self.lock = threading.Lock()

    def state(self) -> dict:
        st = _read("trial.json", {})
        if st:
            st["used"] = dict(st.get("used") or {}, disk_bytes=disk_bytes())
            st["running"] = bool(self.thread and self.thread.is_alive())
            cam = (st.get("cameras") or [None])[0]
            st["dark"] = bool(cam) and not sun_up(time.time(), cam["lat"], cam["lon"])
        return st

    def start(self, city: dict, settings: dict, cams: list[dict], seed: int | None = None, client: httpx.Client | None = None) -> dict:
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise RuntimeError("A trial is already running: stop it first.")
            n = int(settings.get("cam_trial_cameras") or 4)
            hours = float(settings.get("cam_trial_hours") or 24)
            every = max(5, int(settings.get("cam_trial_every_min") or 15))
            km = S.radius_km(city.get("population"))
            picked = pick_cameras(cams, float(city["lat"]), float(city["lon"]), km, n, seed)
            if not picked:
                raise RuntimeError(f"No NZTA cameras with pictures within {km:g} km of {city.get('name')}.")
            now = time.time()
            st = {"city_id": str(city["city_id"]), "city": city.get("name"), "tz": city.get("timezone") or "Pacific/Auckland",
                  "started": now, "ends": now + hours * 3600, "every_min": every, "cameras": picked, "state": "running",
                  "way": "close" if settings.get("cam_trial_close", True) else "quick",
                  "used": {"pictures": 0, "failed": 0, "bytes_down": 0, "count_seconds": 0.0}}
            _write("trial.json", st)
            self._go(client)
            return self.state()

    def stop(self) -> dict:
        self.stop_flag.set()
        st = _read("trial.json", {})
        if st and st.get("state") == "running":
            st["state"], st["stopped"] = "stopped", time.time()
            _write("trial.json", st)
        return self.state()

    def resume(self) -> None:
        """After a restart: carry on a trial that has time left."""
        st = _read("trial.json", {})
        if st.get("state") == "running" and time.time() < float(st.get("ends") or 0):
            self._go(None)

    def _go(self, client: httpx.Client | None) -> None:
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._run, args=(client,), daemon=True, name="camera-trial")
        self.thread.start()

    def _run(self, client: httpx.Client | None) -> None:
        own = client is None
        client = client or httpx.Client(timeout=30, headers=UA, follow_redirects=True)
        try:
            while not self.stop_flag.is_set():
                st = _read("trial.json", {})
                if st.get("state") != "running":
                    return
                if time.time() >= float(st["ends"]):
                    st["state"], st["finished"] = "done", time.time()
                    _write("trial.json", st)
                    return
                if sun_up(time.time(), st["cameras"][0]["lat"], st["cameras"][0]["lon"]):
                    self.round(st, client)
                self.stop_flag.wait(float(st["every_min"]) * 60)
        except Exception as exc:  # noqa: BLE001 - shown on the trial card
            log.warning("camera trial: %s", exc)
            st = _read("trial.json", {})
            st["state"], st["error"] = "failed", str(exc)[:300]
            _write("trial.json", st)
        finally:
            COUNTER.sessions.clear()  # a loaded model takes a few hundred MB of memory
            if own:
                client.close()

    def round(self, st: dict, client: httpx.Client) -> int:
        """Read and count each camera's picture once; returns how many were counted."""
        used = st.setdefault("used", {})
        way = st.get("way") or "quick"  # a trial from before there were two
        COUNTER.load(client, used, way)
        tz = ZoneInfo(st.get("tz") or "Pacific/Auckland")
        done = 0
        lines = []
        for cam in st["cameras"]:
            try:
                r = client.get(cam["image"], timeout=20)
                r.raise_for_status()
                used["bytes_down"] = used.get("bytes_down", 0) + len(r.content)
                img = opened(r.content)
            except (httpx.HTTPError, OSError) as exc:
                used["failed"] = used.get("failed", 0) + 1
                log.info("camera trial %s: %s", cam["id"], exc)
                continue
            got, secs = COUNTER.count(img, way)
            used["pictures"] = used.get("pictures", 0) + 1
            used["count_seconds"] = round(used.get("count_seconds", 0.0) + secs, 3)
            now = time.time()
            lines.append(json.dumps({"cam": cam["id"], "t": round(now), "n": sum(got.values()), "by": got, "way": way}, separators=(",", ":")))
            keep_picture(folder(), cam["id"], img, now, tz)
            done += 1
        if lines:
            with open(folder() / "counts.jsonl", "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        st["last_round"] = time.time()
        fresh = _read("trial.json", {})
        if fresh.get("state") == "running":  # not stopped meanwhile
            _write("trial.json", st)
        return done


TRIAL = Trial()


# ----------------------------------------------------------------------------- reading
def counts() -> list[dict]:
    out = []
    try:
        with open(folder() / "counts.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def hourly_sites() -> list[dict]:
    """The trial's cameras as hourly sites (vehicles in view, averaged within each local hour). Only pictures counted
    the trial's own way: the two ways find such different shares that their counts can't be averaged together."""
    st = _read("trial.json", {})
    if not st.get("cameras"):
        return []
    tz = ZoneInfo(st.get("tz") or "Pacific/Auckland")
    by: dict[str, dict[str, list[list[float]]]] = {}
    way = st.get("way") or "quick"
    for c in counts():
        if (c.get("way") or "quick") != way:
            continue
        d = datetime.fromtimestamp(float(c["t"]), tz)
        day = by.setdefault(c["cam"], {}).setdefault(d.date().isoformat(), [[] for _ in range(24)])
        day[d.hour].append(float(c["n"]))
    out = []
    for cam in st["cameras"]:
        days = {d: [round(sum(v) / len(v), 2) if v else None for v in hrs] for d, hrs in (by.get(cam["id"]) or {}).items()}
        out.append({"id": f"cam:{cam['id']}", "name": cam.get("name"), "about": cam.get("about"), "kind": "camera",
                    "lat": cam["lat"], "lon": cam["lon"], "unit": "vehicles in view", "days": days,
                    "source": "NZTA camera, counted here", "image": cam.get("image"), "city_id": st.get("city_id")})
    return out


def picture(cam_id: str, hour: str, base: Path | None = None) -> Path | None:
    """The kept picture of a camera nearest to a local hour (YYYY-MM-DD-HH), else the latest."""
    d = (base or folder()) / "pictures" / _safe(cam_id)
    if not d.is_dir():
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{2}", hour or "") and (d / f"{hour}.jpg").exists():
        return d / f"{hour}.jpg"
    files = sorted(d.glob("*.jpg"))
    if not files:
        return None
    if re.fullmatch(r"\d{2}", hour or ""):  # an hour of any day: the latest such
        same = [f for f in files if f.stem.endswith(f"-{hour}")]
        if same:
            return same[-1]
    return files[-1]
