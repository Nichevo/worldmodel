"""A short trial of counting vehicles in traffic camera pictures (city view, "Camera counting trial").

A few NZTA cameras in one city (picked at random, Settings: cam_trial_cameras) have their picture read every few
minutes (cam_trial_every_min) for a set time (cam_trial_hours, a day to start with); a small vehicle-finding model
(YOLOv10n, about 9 MB, run on the CPU with onnxruntime) counts the cars, vans, trucks, buses and motorbikes in
each picture. One small copy of the picture per camera per hour is kept, so each hour's figure can be seen with
a picture behind it. Everything the trial uses is counted as it goes (pictures read, bytes downloaded, seconds of
counting, disk used) so its cost can be judged before running it longer or wider.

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

from worldmodel_contract import local
from worldmodel_contract import suburbs as S

log = logging.getLogger(__name__)
UA = {"User-Agent": "worldmodel (personal research tool)"}
MODEL_URL = "https://huggingface.co/onnx-community/yolov10n/resolve/main/onnx/model.onnx"
MODEL_NAME = "yolov10n.onnx"
SIZE = 640                 # the model's square input
MIN_SCORE = 0.35           # a find counts from this score up
VEHICLES = {2: "car", 3: "motorbike", 5: "bus", 7: "truck"}  # COCO classes counted
KEEP_WIDTH = 240           # kept pictures are this wide: enough to see traffic, too small for faces or plates


def folder() -> Path:
    p = local.home() / "cities" / "camtrial"
    p.mkdir(parents=True, exist_ok=True)
    return p


def model_path() -> Path:
    p = local.home() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p / MODEL_NAME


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


def vehicles(out: np.ndarray, min_score: float = MIN_SCORE) -> dict[str, int]:
    """Vehicles by kind from YOLOv10's answer: rows of x1, y1, x2, y2, score, class (no overlap removal needed)."""
    got = {k: 0 for k in VEHICLES.values()}
    rows = out.reshape(-1, 6) if out.size else out
    for r in rows:
        if r[4] >= min_score and int(r[5]) in VEHICLES:
            got[VEHICLES[int(r[5])]] += 1
    return got


class Counter:
    """The model, loaded once (downloaded the first time)."""

    def __init__(self) -> None:
        self.session = None
        self.lock = threading.Lock()

    def load(self, client: httpx.Client, used: dict) -> None:
        with self.lock:
            if self.session is not None:
                return
            try:
                import onnxruntime as ort
            except ImportError as exc:
                raise RuntimeError("The counting needs onnxruntime: run update.bat to install it.") from exc
            path = model_path()
            if not path.exists() or path.stat().st_size < 1_000_000:
                r = client.get(MODEL_URL, follow_redirects=True, timeout=120)
                r.raise_for_status()
                tmp = local.spare(path)
                tmp.write_bytes(r.content)
                local.swap(tmp, path)
                used["bytes_down"] = used.get("bytes_down", 0) + len(r.content)
            used["model_bytes"] = path.stat().st_size
            t = time.perf_counter()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2  # leave the rest of the PC alone
            self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
            used["model_load_s"] = round(time.perf_counter() - t, 2)

    def count(self, img: Image.Image) -> tuple[dict[str, int], float]:
        x, *_ = letterbox(img)
        t = time.thread_time()
        out = self.session.run(None, {self.session.get_inputs()[0].name: x})[0]
        return vehicles(out), time.thread_time() - t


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
                self.round(st, client)
                self.stop_flag.wait(float(st["every_min"]) * 60)
        except Exception as exc:  # noqa: BLE001 - shown on the trial card
            log.warning("camera trial: %s", exc)
            st = _read("trial.json", {})
            st["state"], st["error"] = "failed", str(exc)[:300]
            _write("trial.json", st)
        finally:
            if own:
                client.close()

    def round(self, st: dict, client: httpx.Client) -> int:
        """Read and count each camera's picture once; returns how many were counted."""
        used = st.setdefault("used", {})
        COUNTER.load(client, used)
        tz = ZoneInfo(st.get("tz") or "Pacific/Auckland")
        done = 0
        lines = []
        for cam in st["cameras"]:
            try:
                r = client.get(cam["image"], timeout=20)
                r.raise_for_status()
                used["bytes_down"] = used.get("bytes_down", 0) + len(r.content)
                img = Image.open(io.BytesIO(r.content))
                img.load()
            except (httpx.HTTPError, OSError) as exc:
                used["failed"] = used.get("failed", 0) + 1
                log.info("camera trial %s: %s", cam["id"], exc)
                continue
            got, secs = COUNTER.count(img)
            used["pictures"] = used.get("pictures", 0) + 1
            used["count_seconds"] = round(used.get("count_seconds", 0.0) + secs, 3)
            now = time.time()
            lines.append(json.dumps({"cam": cam["id"], "t": round(now), "n": sum(got.values()), "by": got}, separators=(",", ":")))
            hour = datetime.fromtimestamp(now, tz).strftime("%Y-%m-%d-%H")
            keep = folder() / "pictures" / _safe(cam["id"]) / f"{hour}.jpg"
            if not keep.exists():
                keep.parent.mkdir(parents=True, exist_ok=True)
                small = img.convert("RGB")
                small.thumbnail((KEEP_WIDTH, KEEP_WIDTH))
                small.save(keep, "JPEG", quality=70)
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
    """The trial's cameras as hourly sites (vehicles in view, averaged within each local hour)."""
    st = _read("trial.json", {})
    if not st.get("cameras"):
        return []
    tz = ZoneInfo(st.get("tz") or "Pacific/Auckland")
    by: dict[str, dict[str, list[list[float]]]] = {}
    for c in counts():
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


def picture(cam_id: str, hour: str) -> Path | None:
    """The kept picture of a camera nearest to a local hour (YYYY-MM-DD-HH), else the latest."""
    d = folder() / "pictures" / _safe(cam_id)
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
