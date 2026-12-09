"""Pages to save: the pages verify opens, waited for all at once with no timer per page.

`worldmodel-data verify --watch` (started by the app's Pages to save, or by hand) watches
your Downloads folder, each source's var/manual folder and var/manual/_drop (files dropped on
the page) for the pages and files still due, in any order, for up to a few hours. Each file
that arrives is checked at once: a page must have the text the real page has and not be the
site's "are you a person?" check; a spreadsheet must have the name the site gives it. A good
one is moved into its source's folder; a check page is turned down with a reason. How each
page is doing is kept in warehouse/save_queue.json for the app to show. Loading is left to
the app's "Load what arrived" (load --only), so you can save some now and the rest later.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable

from worldmodel_contract import webpages

from worldmodel_data import verify
from worldmodel_data.config import Paths
from worldmodel_data.webpages import target_id

PARTIAL = (".crdownload", ".part", ".tmp", ".download", ".opdownload")


def _items(targets: list, saved: dict[str, str | None]) -> list[dict]:
    return [{"id": target_id(t), "source": t.source, "what": t.what, "url": t.url, "how": "file" if (t.download or t.link) else "page",
             "hint": _hint(t), "status": "waiting", "note": "", "file": None, "at": None, "saved_before": saved.get(target_id(t))}
            for t in targets]


def _hint(t) -> str:
    from worldmodel_data.webpages import hint
    return hint(t)


def _want_file(t, name: str) -> bool:
    """A downloaded file is this target's: right kind, and the name the site gives it."""
    suffix = Path(t.save_as).suffix.lower() or t.save_as.lower()
    if not name.lower().endswith(suffix):
        return False
    if t.link:
        m = re.search(t.link, name, re.I) or re.search(t.link.split("[")[0], name, re.I)
        return bool(m)
    stem = Path(t.save_as).stem.lower()
    url_name = Path(t.url.split("?")[0]).stem.lower()
    return bool(stem and stem in name.lower()) or bool(url_name and url_name in name.lower())


def _dest(folder: Path, t, f: Path) -> Path:
    if t.keep_name:
        return folder / (re.sub(r"[^A-Za-z0-9_.-]", "_", f.name) or f"download{t.save_as}")
    return folder / t.save_as


class Watch:
    """One watch over the due pages (see the module note)."""

    def __init__(self, p: Paths, targets: list, echo: Callable[[str], None], places: list[Path] | None = None,
                 clock: Callable[[], float] = time.time):
        from worldmodel_data import manual

        self.p, self.echo, self.clock = p, echo, clock
        self.targets = {target_id(t): t for t in targets}
        from worldmodel_data.webpages import _saved_at
        self.items = _items(targets, {target_id(t): _saved_at(p, t) for t in targets})
        self.by_id = {i["id"]: i for i in self.items}
        self.drop = webpages.drop_dir(p.home)
        self.folders = {t.source: manual.folder(p, t.source) for t in targets}
        self.places = places if places is not None else [self.drop, verify.downloads_dir(), *dict.fromkeys(self.folders.values())]
        self.start = clock() - 1
        self.seen: dict[Path, float] = {}
        self.notes: list[str] = []

    # -- state ------------------------------------------------------------------
    def pending(self, how: str | None = None) -> list[dict]:
        return [i for i in self.items if i["status"] != "arrived" and (how is None or i["how"] == how)]

    def write(self, running: bool, until: float | None = None) -> None:
        webpages.write_json(webpages.queue_path(self.p.home), {
            "updated_at": webpages.now(), "running": running, "pid": os.getpid(),
            "until": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(until)) if until else None,
            "watching": [str(x) for x in self.places], "drop": str(self.drop), "items": self.items, "notes": self.notes[-10:]})

    def _set(self, item: dict, status: str, note: str, file: Path | None = None) -> None:
        item.update(status=status, note=note, at=webpages.now(), file=str(file) if file else item.get("file"))
        self.echo(f"  {item['what']}: {note}")

    # -- one file ---------------------------------------------------------------
    def handle(self, f: Path) -> None:
        dropped = f.parent == self.drop
        if f.suffix.lower() in (".html", ".htm", ".js", ".json") and self.pending("page"):
            self._page(f, dropped)
        elif self.pending("file"):
            self._file(f, dropped)
        elif dropped:
            self.notes.append(f"{f.name} was dropped but no page waiting is of that kind.")

    def _page(self, f: Path, dropped: bool) -> None:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        fits = [i for i in self.pending("page") if re.search(self.targets[i["id"]].expect or r"(?!)", text)
                and not verify.looks_like_check(text, self.targets[i["id"]].expect)]
        if fits:
            item = max(fits, key=lambda i: len(self.targets[i["id"]].expect))  # the most particular pattern wins
            t = self.targets[item["id"]]
            folder = self.folders[t.source]
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / t.save_as
            if f != dest:
                verify._move(f, dest)
            self.seen[dest] = dest.stat().st_mtime
            self._set(item, "arrived", f"Looks like the real page ({max(1, len(text) // 1024)} KB, "
                      f"from {'the page' if dropped else f.parent.name}).", dest)
            return
        if verify.CHECK_WORDS.search(text[:20000]):
            item = self._last_opened("page")
            why = ("This is the site's \"are you a person?\" check, not the page. Wait until the real page shows, "
                   "then save it again.")
            if item:
                self._set(item, "turned_down", f"{f.name}: {why}")
            elif dropped:
                self.notes.append(f"{f.name}: {why}")
        elif dropped:
            self.notes.append(f"{f.name} does not look like any page waiting (it lacks the text each real page has).")

    def _file(self, f: Path, dropped: bool) -> None:
        fits = [i for i in self.pending("file") if _want_file(self.targets[i["id"]], f.name)]
        if not fits and dropped:
            same = [i for i in self.pending("file")
                    if f.suffix.lower() == (Path(self.targets[i["id"]].save_as).suffix.lower() or self.targets[i["id"]].save_as)]
            fits = same if len(same) == 1 else []
        if not fits:
            if dropped:
                self.notes.append(f"{f.name}: could not tell which file waiting it is.")
            return
        item = fits[0]
        t = self.targets[item["id"]]
        folder = self.folders[t.source]
        folder.mkdir(parents=True, exist_ok=True)
        dest = _dest(folder, t, f)
        if f != dest:
            verify._move(f, dest)
        self.seen[dest] = dest.stat().st_mtime
        self._set(item, "arrived", f"Arrived: {dest.name} ({max(1, dest.stat().st_size // 1024)} KB).", dest)

    def _last_opened(self, how: str) -> dict | None:
        opened = webpages.opened(self.p.home)
        waiting = [i for i in self.pending(how) if i["id"] in opened]
        return max(waiting, key=lambda i: opened[i["id"]]) if waiting else (self.pending(how)[0] if len(self.pending(how)) == 1 else None)

    # -- the loop ---------------------------------------------------------------
    def scan(self) -> None:
        for place in self.places:
            if not place.is_dir():
                continue
            for f in sorted(place.iterdir()):
                try:
                    if not f.is_file() or f.name.startswith((".", "~$", "_")) or f.name.lower().endswith(PARTIAL):
                        continue
                    m = f.stat().st_mtime
                    if self.seen.get(f) == m:
                        continue
                    self.seen[f] = m
                    if place != self.drop and verify._arrived_at(f) < self.start:
                        continue
                except OSError:
                    continue
                self.handle(f)

    def run(self, hours: float = 3.0, poll: float = 2.0, sleep: Callable[[float], None] = time.sleep,
            rounds: int | None = None) -> list[dict]:
        until = self.clock() + hours * 3600
        stop = webpages.queue_stop_path(self.p.home)
        stop.unlink(missing_ok=True)
        self.drop.mkdir(parents=True, exist_ok=True)
        self.echo(f"Waiting for {len(self.items)} page(s) to be saved, in any order, until "
                  f"{time.strftime('%H:%M', time.localtime(until))}:")
        for i in self.items:
            self.echo(f"  {i['what']}: {i['url']}")
        self.echo("Watching: " + ", ".join(str(x) for x in self.places))
        n = 0
        while self.pending() and self.clock() < until and not stop.exists():
            self.scan()
            self.write(True, until)
            n += 1
            if rounds is not None and n >= rounds:
                break
            sleep(poll)
        stop.unlink(missing_ok=True)
        self.write(False)
        got = [i for i in self.items if i["status"] == "arrived"]
        self.echo(f"{len(got)} of {len(self.items)} arrived." + ("" if not self.pending() else
                  " The rest stay on the list for next time."))
        return got


def due_targets(p: Paths, connectors: dict, ids: list[str] | None = None) -> list:
    """The verify pages to wait for: those named (by page id, verify name or source), else those due."""
    from worldmodel_data.webpages import write_list

    listed = write_list(p, connectors)["verify"]
    every = [t for t in verify.targets() if not t.pdf_archive]
    if ids:
        want = set(ids)
        return [t for t in every if target_id(t) in want or t.key in want or t.source in want]
    due = {x["id"] for x in listed if x["due"]}
    return [t for t in every if target_id(t) in due]
