"""Research notes: what studies say about a forecast input, a pressure, a condition or a page (contract
catalogues/research.yaml), and beside it the app's own result where it has one.

A note's `ours` names a key; RESOLVERS turns it into {text, value, lo, hi, n, unit, href}. A resolver is found by
the key itself first, then by its first part ("pressure", "condition"), so a new kind of result is one line here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from worldmodel_contract import research as R

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]


def _pressures(q: Q, build: str, key: str) -> dict | None:
    from worldmodel_api import pressures as P
    return P.ours(P.panel(q, build), build, key)


RESOLVERS: dict[str, Callable[[Q, str, str], dict | None]] = {
    "pressure": _pressures,
    "condition": _pressures,
}


def register(key: str, fn: Callable[[Q, str, str], dict | None]) -> None:
    """Add a resolver for a key, or for every key starting with `key.`."""
    RESOLVERS[key] = fn


def ours(q: Q, build: str, key: str) -> dict | None:
    fn = RESOLVERS.get(key) or RESOLVERS.get(key.split(".", 1)[0])
    if not fn:
        return None
    try:
        return fn(q, build, key)
    except Exception as exc:  # noqa: BLE001 - a note without the app's own figure still shows the studies
        log.info("research ours %s: %s", key, exc)
        return None


def notes(q: Q, build: str, keys: list[str], with_ours: bool = True) -> dict[str, dict]:
    """{asked key: note} for the keys that have one; `ours` filled in where the app has a result."""
    out = {}
    for k in keys:
        n = R.note(k)
        if not n:
            continue
        ok = n.get("ours")
        out[k] = {**n, "ours_key": ok, "ours": ours(q, build, ok) if (ok and with_ours) else None}
    return out
