"""Which camera pictures are spoiled by rain or mist on the glass (or by failing light), so that a wet hour is not
taken for a quiet one.

Checked by eye on 20 of Auckland's cameras on a wet afternoon, the counting (camtrial.py) found about 65% of the
vehicles in clear pictures and about 40% behind drops and mist, down to none in the worst.

How sharp a picture is says little by itself, as some cameras are always softer than others. So each is compared with
its own camera's: the small copy that is kept is split into 8 x 5 parts, and each part's detail (how much neighbouring
points differ) is set against what that camera usually shows there in good conditions, the upper quarter of the
readings of the two weeks before and after. A picture is spoiled when at least a fifth more of its parts have lost two
fifths of their detail than have gained as much. The gains are taken off because a camera that was turned to look
elsewhere has both.

On six cameras' pictures of three days, in sun, shade and showers, this picked the ones with drops, mist or dusk and
no clear daylight one, and in three rounds of all 78 on that wet afternoon 13, each with drops or haze to be seen. A camera whose glass is always dirty is not noticed, having nothing better to compare with,
and a day of rain without a clear one near it only partly.
"""

from __future__ import annotations

import io
from datetime import date

import numpy as np
from PIL import Image

ACROSS, DOWN = 8, 5
PARTS = ACROSS * DOWN
SIZE = (240, 135)
BANNER = 16                # the rows of NZTA's black banner on a picture of that size
SCALE = 4                  # detail is kept as a whole number this many times larger, up to 255; 0 is no picture
PLAIN = 3 * SCALE          # a part with less detail than this at its best (sky, water) has none to lose
LOST = 0.6                 # a part has lost its detail when it is below this share of the usual
SPOILED = 0.2              # a picture is spoiled when this share of its parts has (less those that gained as much)
NEAR = 14                  # days before and after that a picture is compared with
GOOD = 0.75                # the share of readings that the usual detail is above


def detail(copy: bytes) -> np.ndarray:
    """The detail in each part of a picture, from its small JPEG copy."""
    a = np.asarray(Image.open(io.BytesIO(copy)).convert("L").resize(SIZE), dtype=np.float32)[BANNER:]
    d = np.hypot(np.diff(a, axis=1)[:-1], np.diff(a, axis=0)[:, :-1])
    h, w = d.shape
    out = [d[h * j // DOWN : h * (j + 1) // DOWN, w * i // ACROSS : w * (i + 1) // ACROSS].mean() for j in range(DOWN) for i in range(ACROSS)]
    return np.clip(np.round(np.array(out) * SCALE), 1, 255).astype(np.uint8)


def _good(v: np.ndarray) -> np.ndarray:
    """The upper quarter's edge over the first axis, of what is there (not a number where nothing is)."""
    s = np.sort(v, axis=0)  # what is missing goes last
    at = GOOD * np.maximum((~np.isnan(v)).sum(0) - 1, 0)
    low = np.floor(at).astype(int)
    a, b = (np.take_along_axis(s, i[None], 0)[0] for i in (low, np.ceil(at).astype(int)))
    return a + (b - a) * (at - low)


def spoiled(days: dict[str, np.ndarray], which: set[str]) -> dict[str, np.ndarray]:
    """For each of the days asked for, which pictures are spoiled, [reading, camera]. days has every day's detail,
    [reading, camera, part], 0 where there was no picture."""
    some = {d: np.where(v > 0, v, np.nan).astype(np.float32) for d, v in days.items() if len(v)}
    good = {d: _good(v) for d, v in some.items()}
    num = {d: date.fromisoformat(d).toordinal() for d in some}
    out = {}
    for d in which & set(some):
        usual = _good(np.stack([good[k] for k in good if abs(num[k] - num[d]) <= NEAR]))
        fits = usual >= PLAIN
        share = np.divide(some[d], usual, out=np.ones_like(some[d]), where=fits & ~np.isnan(some[d]))
        lost = (share < LOST).sum(2) - (share > 1 / LOST).sum(2)
        out[d] = lost >= SPOILED * np.maximum(fits.sum(1), PARTS / 4)
    return out
