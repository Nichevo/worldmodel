"""Your tables: tables on web pages you chose on Web sources > Add a page (see
worldmodel_contract.mytables). Each is read again when its schedule says so, politely
(PageReader, one page each), and turned into figures (indicator my_<id>). A page the site
refuses, or whose table is gone, keeps its last good copy (var/manual/my_tables/<id>.html,
where you can also save the page by hand), so a bad day never empties a table.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_contract import mytables

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.tabular import Rows, indicator

log = logging.getLogger(__name__)
DEFS = "my_tables.json"


def due(item: dict, saved: Path) -> bool:
    if not saved.is_file():
        return True
    days = max(1, int(item.get("every_days") or 30))
    return time.time() - saved.stat().st_mtime >= days * 86400 - 3600


class MyTables(Connector):
    source_id = mytables.SOURCE_ID
    stage_version = 1
    may_be_empty = True  # every table removed: an empty vintage takes their figures away
    latest_only = True  # the build reads only the newest vintage (build.latest_only)

    @classmethod
    def idle(cls, home: Path) -> str | None:
        """Nothing to read until you add a table: the refresh skips it quietly."""
        if mytables.read() or mytables.path().is_file():  # tables, or all removed (read once more to empty them)
            return None
        return "no tables added yet (Web sources > Add a page)"

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        from worldmodel_data.scrape import PageReader, ScrapeStopped

        home = None  # the app's home and user folder, as the app saw them (worldmodel_contract.local)
        items = mytables.read()
        (raw_dir / DEFS).write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
        if not items:  # you removed them all: an empty copy, so their figures go
            return "no tables (all removed)"
        todo = [i for i in items if due(i, mytables.saved_page(i["id"], home))]
        read, kept, missing = [], [], []
        if todo:
            with PageReader(self, planned=len(todo)) as pages:
                for item in todo:
                    dest = raw_dir / f"{item['id']}.html"
                    head = next((h for h in item.get("headers") or [] if h and not h.startswith("Column ")), "")
                    try:
                        pages.read(item["url"], dest, expect=re.escape(head[:40]) if head else None, what=item["name"])
                    except ScrapeStopped as exc:
                        log.warning("my_tables: %s", exc)
                        # one site stopping must not stop the others: a reader per page from here on
                        pages.stopped = None
                        dest.unlink(missing_ok=True)
                        continue
                    text = dest.read_text(encoding="utf-8", errors="replace")
                    if mytables.find(text, item) is None:
                        log.warning("my_tables: %s: the table is not on the page any more; keeping the last copy", item["name"])
                        dest.unlink(missing_ok=True)
                        continue
                    saved = mytables.saved_page(item["id"], home)
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(dest, saved)
                    read.append(item["id"])
        for item in items:
            dest = raw_dir / f"{item['id']}.html"
            if dest.exists():
                continue
            saved = mytables.saved_page(item["id"], home)
            if saved.is_file():
                shutil.copyfile(saved, dest)
                kept.append(item["id"])
            else:
                missing.append(item["name"])
        if not read and not kept:
            raise ConnectorError("my_tables: no page could be read and none was saved before: " + ", ".join(missing))
        return (f"{len(read)} page(s) read, {len(kept)} kept from the last read"
                + (f"; not read: {', '.join(missing)}" if missing else ""))

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        try:
            items = json.loads((raw_dir / DEFS).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConnectorError(f"my_tables: {DEFS} missing from {raw_dir}") from exc
        rows = Rows()
        listed = []
        for item in items:
            page = raw_dir / f"{item['id']}.html"
            if not page.is_file():
                continue
            t = mytables.find(page.read_text(encoding="utf-8", errors="replace"), item)
            if t is None:
                log.warning("my_tables: %s: table not found in the saved page", item["name"])
                continue
            ind = mytables.indicator_id(item["id"])
            got, _ = mytables.extract(t, item)
            for _, ent, year, value in got:
                rows.add("iso3", ent, ind, year, value)
            if got:
                where = item["url"]
                listed.append(indicator(
                    ind, item["name"], (item.get("description") or f"Read from a table on {where}.") + " Added by you.",
                    item.get("unit") or "", item.get("domain") or "mine", self.source_id, ind,
                    decimals=int(item.get("decimals") if item.get("decimals") is not None else 1), default_on=True,
                    notes=f"Your table from {where}"))
        self.listed_indicators = listed
        return rows.stage(con, self.source_id, vintage)
