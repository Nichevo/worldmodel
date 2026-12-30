"""Pictures spoiled by rain or mist: told by their own camera's clear ones, and left out of the counts (made-up
pictures; no network)."""

import io
import json
from datetime import datetime, timedelta

import numpy as np
import pytest
from PIL import Image, ImageFilter
from worldmodel_api import camclear, camcounts, camtrial
from worldmodel_api.usualweeks import TZ
from worldmodel_contract import local

MONDAY = datetime(2026, 11, 2, tzinfo=TZ)
IDS = ["nzta:1", "nzta:2", "nzta:3"]


def _road(seed: int, mist: float = 0, part: float = 1.0) -> Image.Image:
    """A busy picture of a camera's own; mist blurs that much of its width."""
    rng = np.random.default_rng(seed)
    img = Image.fromarray(rng.integers(60, 200, (54, 96), dtype=np.uint8)).resize((480, 270), Image.NEAREST).convert("RGB")
    if mist:
        box = (0, 0, round(480 * part), 270)
        img.paste(img.crop(box).filter(ImageFilter.GaussianBlur(mist)), box)
    return img


def _detail(img: Image.Image) -> np.ndarray:
    return camclear.detail(camtrial.small_copy(img))


def test_a_misted_picture_is_told_from_a_camera_that_is_always_soft():
    clear, soft = _detail(_road(1)), _detail(_road(2, mist=12))
    misted, a_drop, turned = _detail(_road(1, mist=12)), _detail(_road(1, mist=12, part=0.1)), _detail(_road(7))
    none = np.zeros(camclear.PARTS, dtype=np.uint8)
    day = np.array([[clear, soft], [clear, soft], [misted, soft], [a_drop, soft], [turned, none]])
    got = camclear.spoiled({"2026-11-02": day}, {"2026-11-02"})["2026-11-02"]
    assert got[:, 0].tolist() == [False, False, True, False, False] and not got[:, 1].any()


def test_a_wet_day_is_judged_by_a_clear_one_near_it_only():
    wet, dry = np.array([[_detail(_road(1, mist=12))]] * 4), np.array([[_detail(_road(1))]] * 4)
    assert not camclear.spoiled({"2026-11-02": wet}, {"2026-11-02"})["2026-11-02"].any()
    assert camclear.spoiled({"2026-11-02": wet, "2026-11-05": dry}, {"2026-11-02"})["2026-11-02"].all()
    assert not camclear.spoiled({"2026-11-02": wet, "2026-11-30": dry}, {"2026-11-02"})["2026-11-02"].any()


@pytest.fixture()
def counts(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    at = {"t": MONDAY + timedelta(days=2)}
    monkeypatch.setattr(camcounts, "clock", lambda: at["t"].timestamp())
    c = camcounts.of("2193733")
    c._put("state.json", {"city_id": "2193733", "city": "Auckland", "lat": -36.85, "lon": 174.76, "km": 20, "on": True})
    c._put("cameras.json", {"at": at["t"].timestamp(), "ids": IDS, "working": IDS, "cameras": {i: {"id": i, "name": i, "lat": -36.85, "lon": 174.76} for i in IDS}})
    return c


def _round(c, when, cars, mist=(0, 0, 0), detail=True):
    t = round(when.timestamp())
    imgs = [_road(n, mist=m) for n, m in enumerate(mist)]
    if detail:
        c._put_detail(t, [_detail(i) for i in imgs])
    else:
        for i, img in zip(IDS, imgs):
            camtrial.keep_picture(c.folder(), i, img, t, TZ)
    with open(c.folder() / f"counts-{when:%Y-%m}.jsonl", "a") as f:
        f.write(json.dumps({"t": t, "s": cars}) + "\n")


@pytest.mark.parametrize("kept", [True, False])  # False: rounds from before the detail was kept, from their pictures
def test_spoiled_pictures_are_left_out_of_the_counts(counts, kept, monkeypatch):
    for h in (9, 10):
        _round(counts, MONDAY + timedelta(hours=h), [10, 10, 10], detail=kept)
    _round(counts, MONDAY + timedelta(hours=11), [2, 10, 10], mist=(12, 0, 0), detail=kept)
    a, b = counts.sites("term")[:2]
    day = next(iter(a["days"].values()))
    assert day[9] == day[10] == 10 and day[11] is None and a["missed"] == "unclear" and a["unclear_pct"] == 33
    assert next(iter(b["days"].values()))[11] == 10 and b["missed"] is None and b["unclear_pct"] == 0
    assert counts.figures({"s": [2, 10, 10]}) == [None, 10, 10]
    used = counts.state({"cam_counts_every_min": 30})["used"]
    assert (used["unclear"], used["unclear_last"]) == (1, 1)
    assert len((counts.folder() / "detail-2026-11.jsonl").read_text().splitlines()) == 3  # worked out once, then read

    off = local.load_settings() | {"cam_counts_skip_unclear": False}
    monkeypatch.setattr(local, "load_settings", lambda *a: off)
    assert next(iter(counts.sites("term")[0]["days"].values()))[11] == 2 and counts.sites("term")[0]["missed"] is None


def test_a_wet_round_counts_as_half_learned_and_a_clear_day_brings_out_a_wet_one(counts):
    _round(counts, MONDAY + timedelta(hours=9), [3, 3, 3], mist=(12, 12, 12))
    assert counts.sites("term")[0]["missed"] is None and counts.reads["2026-11-02"][9] == 1  # nothing better to compare with yet
    for h in (9, 10, 11):
        _round(counts, MONDAY + timedelta(days=1, hours=h), [10, 10, 10])
    counts.sites("term")
    assert counts.unclear["2026-11-02"].all() and counts.reads["2026-11-02"][9] == 0.5 and counts.reads["2026-11-03"][9] == 1
