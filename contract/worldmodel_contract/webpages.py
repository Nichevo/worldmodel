"""Files shared by the data side and the app about sources read from web pages
(scrape) and pages you save in your own browser (verify), for the Web sources page.

Written by the data side:
* warehouse/web_sources.json: which sources the scraping tools read and which pages
  verify opens, with when each page's file was last saved (worldmodel_data.webpages).
* warehouse/page_finds.json: when a page did not look like before, the other places the
  reader looked for it and what it found there (worldmodel_data.pagefind).
* warehouse/scrape_checks.json: the last "Check all" (one page per site, nothing loaded).
* warehouse/save_queue.json: the pages waiting to be saved by hand and how each is doing
  (worldmodel_data.savequeue, while it watches for them).

Written by the app:
* user/page_moves.json: a new address you chose for a page that moved (from a find).
  The readers use it from then on; Undo removes it.
* warehouse/save_queue_opened.json: when you opened each page from the queue.
* manual/_drop/: files you dropped on the queue, for the watcher to sort.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_contract import local


def _home(root: Path | None) -> Path:
    return root or local.home()


def web_sources_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "web_sources.json"


def finds_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "page_finds.json"


def checks_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "scrape_checks.json"


def queue_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "save_queue.json"


def queue_stop_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "save_queue.stop"


def opened_path(root: Path | None = None) -> Path:
    return _home(root) / "warehouse" / "save_queue_opened.json"


def drop_dir(root: Path | None = None) -> Path:
    return _home(root) / "manual" / "_drop"


def moves_path(root: Path | None = None) -> Path:
    # With your other choices (var/user, or WORLDMODEL_USER_DIR), so a backup keeps them.
    return (root / "user" if root else local.user_dir()) / "page_moves.json"


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- moved pages
def moves(root: Path | None = None) -> dict[str, dict[str, dict]]:
    """source_id -> {old address -> {"to": new address, "at", "kind"}}."""
    data = read_json(moves_path(root))
    return {s: m for s, m in data.items() if isinstance(m, dict)}


def moved(source_id: str, url: str, root: Path | None = None) -> str:
    """The address to read for `url`: the one you chose when it moved, else url itself."""
    m = moves(root).get(source_id, {}).get(url)
    return m["to"] if isinstance(m, dict) and m.get("to") else url


def set_move(source_id: str, url: str, to: str, kind: str = "", root: Path | None = None) -> dict:
    data = moves(root)
    data.setdefault(source_id, {})[url] = {"to": to, "kind": kind, "at": now()}
    write_json(moves_path(root), data)
    return data[source_id][url]


def undo_move(source_id: str, url: str | None = None, root: Path | None = None) -> bool:
    data = moves(root)
    if source_id not in data:
        return False
    if url is None:
        data.pop(source_id)
    elif data[source_id].pop(url, None) is None:
        return False
    if source_id in data and not data[source_id]:
        data.pop(source_id)
    write_json(moves_path(root), data)
    return True


# ----------------------------------------------------------------------------- finds
def finds(root: Path | None = None) -> dict[str, dict]:
    """source_id -> {at, url, what, looked_for, problem, found: [{kind, url, label, ok, usable, note, size}]}."""
    return read_json(finds_path(root))


def drop_find(source_id: str, root: Path | None = None) -> None:
    data = finds(root)
    if data.pop(source_id, None) is not None:
        write_json(finds_path(root), data)


def opened(root: Path | None = None) -> dict[str, str]:
    return {k: v for k, v in read_json(opened_path(root)).items() if isinstance(v, str)}


def mark_opened(key: str, root: Path | None = None) -> None:
    data = opened(root)
    data[key] = now()
    write_json(opened_path(root), data)
