"""Connector base class: fetch, keep the raw files, stage one vintage."""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar

import duckdb
import httpx

from worldmodel_contract import catalogue
from worldmodel_data.vintage_store import (CITY_COLUMNS, CITY_VALUE_COLUMNS, EVENT_COLUMNS, HISTORY_COLUMNS, LAYER_COLUMNS, PLACE_COLUMNS, STAGED_COLUMNS, TEXT_COLUMNS, Manifest, VintageStore,
                                          now_utc, sha256_files)

log = logging.getLogger(__name__)

# Waits, in seconds, before each new try after HTTP 429 (too many requests) or 503.
RETRY_WAITS = (15, 45, 90)
TIMEOUT_WAIT = 20  # seconds before the one more try after a site did not answer in time (connect or first byte)
USER_AGENT = "worldmodel-data/0.1 (personal research tool; https://github.com/Nichevo/worldmodel)"
# For the few sites whose firewall stalls or refuses anything that does not look like a
# browser (a page or two read rarely, never in bulk): a browser's headers, still naming us.
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36 worldmodel-data/0.1",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-AU,en;q=0.9",
}


class ConnectorError(RuntimeError):
    pass


class ConnectorWaiting(ConnectorError):
    """Nothing new this time because the site is busy, but the source is still getting somewhere
    (it read part of its data lately and keeps what it has). The refresh notes it as waiting, not as
    a failed download, so it does not open a Problem each time; the source raises a plain
    ConnectorError instead once it has made no progress for a long while."""


# A connection that drops part way through a download.
CUT_OFF = (httpx.RemoteProtocolError, httpx.ReadError, httpx.ReadTimeout)


def tls_context():
    """Certificates checked against the computer's own trust store (Windows, macOS or
    Linux) where truststore is installed. The Windows store fetches an intermediate
    certificate a site forgets to send (as www.uky.edu does), which Python's bundled
    list cannot; elsewhere, or without truststore, the usual check (True)."""
    try:
        import ssl

        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001 - fall back to httpx's own certificate bundle
        return True


def aia_context(host: str, port: int = 443):
    """A certificate check that also trusts the intermediate certificates a site should
    have sent but did not, fetched from the addresses its certificate names (Authority
    Information Access). The chain is still checked against the usual trusted roots."""
    import ssl

    import certifi

    pems: list[str] = []
    try:
        der = ssl.PEM_cert_to_DER_cert(ssl.get_server_certificate((host, port), timeout=20))
        for _ in range(3):  # leaf -> intermediate -> (another intermediate)
            urls = re.findall(rb"(https?://[\x21-\x7e]+?\.(?:crt|cer|der))", der)
            if not urls:
                break
            r = httpx.get(urls[0].decode(), timeout=20, follow_redirects=True)
            if r.status_code != 200:
                break
            if r.content.startswith(b"-----BEGIN"):
                pem = r.text
                der = ssl.PEM_cert_to_DER_cert(pem)
            else:
                der = r.content
                pem = ssl.DER_cert_to_PEM_cert(der)
            pems.append(pem)
    except (OSError, ValueError, httpx.HTTPError) as exc:
        log.info("could not fetch the missing certificate for %s: %s", host, exc)
    ctx = ssl.create_default_context(cafile=certifi.where())
    try:
        ctx.load_default_certs()
    except OSError:
        pass
    if pems:
        ctx.load_verify_locations(cadata="\n".join(pems))
    return ctx


class HttpCache:
    """Remembers each URL's ETag / Last-Modified and where its stored copy is, so a
    refresh can ask the server "changed since?" and reuse the stored file on a 304
    instead of downloading it again. Kept beside the raw files as http_cache.json."""

    def __init__(self, path: Path, home: Path):
        self.path, self.home = path, home
        try:
            self.entries: dict[str, dict] = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.entries = {}
        self.pending: dict[str, dict] = {}  # url -> validators and file name from this fetch

    def stored_file(self, url: str) -> Path | None:
        e = self.entries.get(url)
        f = self.home / e["file"] if e and e.get("file") else None
        return f if f and f.is_file() else None

    def conditional_headers(self, url: str) -> dict[str, str]:
        e = self.entries.get(url, {})
        if not self.stored_file(url):
            return {}
        h = {}
        if e.get("etag"):
            h["If-None-Match"] = e["etag"]
        if e.get("last_modified"):
            h["If-Modified-Since"] = e["last_modified"]
        return h

    def note(self, url: str, name: str, etag: str | None, last_modified: str | None) -> None:
        if etag or last_modified:
            self.pending[url] = {"name": name, "etag": etag, "last_modified": last_modified}

    def commit(self, raw_dir: Path) -> None:
        """Point this fetch's URLs at their files in the vintage that now holds them."""
        for url, p in self.pending.items():
            f = raw_dir / p["name"]
            if f.is_file():
                self.entries[url] = {"etag": p["etag"], "last_modified": p["last_modified"],
                                     "file": f.relative_to(self.home).as_posix()}
        self.pending = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, indent=2), encoding="utf-8")
        tmp.replace(self.path)


class Connector(ABC):
    source_id: str = ""
    frozen = False                     # True: a refresh skips the source once it has a vintage (a closed archive)
    pack: str | None = None            # a country pack ("nz"): fetched only while Settings switches it on (pack_<x>)
    switch: str | None = None          # a Settings switch that must be on for refresh to fetch it
    manual = False                     # True: never downloaded; loaded with `fetch <source> --from FILE` only
    keeps_files = False                # True: files of the last vintage that this fetch did not bring again are
                                       # carried into the new one (files loaded by hand one at a time add up)
    files_only = False                 # the site no longer offers the file: refresh skips it quietly until one is saved by hand
    alongside: bool | str = False      # slow, polite site: refresh fetches it in a lane of its own beside the others
                                       # (setting refresh_alongside). True: a site no other source asks; a name: the
                                       # site's lane, shared by every source marked with that name (one at a time)
    needs_env: tuple[str, ...] = ()    # API keys in .env it needs: refresh skips it quietly until they are set
    needs_settings: tuple[str, ...] = ()  # settings it needs filled in (a guestbook form): skipped quietly until they are,
                                          # unless files were saved by hand
    fetch_every_days: int | None = None  # a refresh skips the source until its last fetch is this many days old
    keep_vintages: int | None = None   # keep only this many newest vintages (raw and staged) of a source whose
                                       # every vintage carries all earlier ones (crowd forecasts)
    # Raise when stage() changes in a way that alters stored output: vintages staged by an
    # older version are staged again from their raw files (by `upgrade`, or the next fetch).
    stage_version = 1
    # Raise when download() starts fetching more files: the next refresh fetches the source
    # even if its schedule says it is not due yet (or it is a frozen archive).
    fetch_version = 1
    # Series the source has stopped publishing: indicator_id -> why. A vintage without them takes their
    # rows (and their entry in indicators.json) from the newest stored vintage that has them, so the
    # last published figures stay in the app instead of vanishing (and failing the shrinkage check).
    carried_series: ClassVar[dict[str, str]] = {}

    def __init__(self, client: httpx.Client | None = None):
        self._client = client
        self._cache: HttpCache | None = None
        self.downloaded_bytes = 0  # over the network, this run; for the refresh log
        self.fetched_urls: list[str] = []  # addresses that answered, for the weekly address check
        self._reused: list[str] = []  # earlier_copy() folders used this run, told in one line by _say_reused()
        # How a long wait is going, in a few words ("3 of 8 requests collected"): refresh shows it on Data
        # status while the source is fetched alongside the others. Set by refresh; does nothing otherwise.
        self.note: Callable[[str], None] = lambda text: None
        # Set by stage() for sources that describe themselves; saved beside the vintage.
        self.listed_indicators: list[dict] = []   # indicators.json: catalogue-shaped, see catalogue.source_indicators
        self.listed_memberships: list[dict] = []  # memberships.json: rows shaped like memberships.csv
        self.texts_query: str | None = None  # texts.parquet: a SQL query producing TEXT_COLUMNS, for sources with text
        self.events_query: str | None = None  # events.parquet: a SQL query producing EVENT_COLUMNS, for dated events
        # layers.parquet: map overlays, dicts with layer_id, name, description, kind (line or point), geojson
        self.layers: list[dict] = []
        # cities.parquet / city_values.parquet: SQL queries producing CITY_COLUMNS / CITY_VALUE_COLUMNS
        # (without source_id and vintage), for sources of places and of figures about cities.
        self.cities_query: str | None = None
        self.city_values_query: str | None = None
        # places.parquet: a SQL query producing PLACE_COLUMNS (without source_id and vintage).
        self.places_query: str | None = None
        # The long view: table name in HISTORY_COLUMNS -> a SQL query producing its columns
        # (without source_id and vintage); written as <table>.parquet.
        self.history_queries: dict[str, str] = {}

    @staticmethod
    def env(name: str) -> str:
        import os
        v = os.environ.get(name, "").strip()
        if not v:
            raise ConnectorError(f"{name} is not set in .env (see Data status: Keys you can add)")
        return v

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=120, follow_redirects=True,
                                        verify=tls_context(), event_hooks={"response": [self._answered]})
        return self._client

    def _answered(self, response: httpx.Response) -> None:
        if response.status_code < 400 and response.request.method == "GET" and len(self.fetched_urls) < 50:
            self.fetched_urls.append(str(response.request.url))

    # -- to implement ------------------------------------------------------------
    @abstractmethod
    def default_release(self, fetched_at: datetime) -> str:
        """The release a fetch made now would get, for example "2024" or "2025-10"."""

    @abstractmethod
    def download(self, raw_dir: Path, release: str) -> str:
        """Download the source files into raw_dir. Returns a description of where from."""

    @abstractmethod
    def release_from_files(self, files: list[Path]) -> str | None:
        """Work out the release from local file names, if possible."""

    @abstractmethod
    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        """Return a SQL query over the raw files producing STAGED_COLUMNS."""

    # -- shared ------------------------------------------------------------------
    def series_map(self) -> dict[str, tuple[str, float]]:
        """source series code -> (indicator_id, scale) for this source, from the catalogue."""
        out = {}
        for ind in catalogue.indicators().values():
            for s in ind.sources:
                if s.source_id == self.source_id:
                    out[s.series] = (ind.id, s.scale)
        return out

    def earlier_copy(self, raw_dir: Path, name: str) -> Path | None:
        """The newest copy of `name` in this source's other stored vintages, for a file this
        vintage lacks because one of several downloads failed that day: one bad day should
        not wipe a whole series out of the warehouse (the build's shrinkage gate stops it)."""
        root = Path(raw_dir).parent.parent  # raw/<source>/<release>/<fetched>
        if root.name != self.source_id:
            return None
        here = Path(raw_dir).resolve()
        found = [p for p in root.glob(f"*/*/{name}") if p.is_file() and p.parent.resolve() != here
                 and p.parent.parent.name != "_incoming"]
        if not found:
            return None
        best = max(found, key=lambda p: (p.parent.name, p.parent.parent.name))
        log.debug("%s: %s missing from this vintage; using the copy from %s", self.source_id, name, best.parent.name)
        self._reused.append(best.parent.name)
        return best

    def _say_reused(self) -> None:
        """One console line for all the files earlier_copy() took from stored vintages this run,
        instead of one line per file (a source with many yearly files would fill the screen)."""
        if not self._reused:
            return
        folders = sorted(set(self._reused))
        where = folders[0] if len(folders) == 1 else f"{len(folders)} earlier downloads, newest {folders[-1]}"
        n = len(self._reused)
        log.info("%s: %d file%s reused from %s", self.source_id, n, "" if n == 1 else "s", where)
        self._reused = []

    @classmethod
    def more_due(cls, raw_dir: Path) -> bool:
        """True when the stored vintage in raw_dir is a part read (a source read in pieces over
        several refreshes): a refresh then fetches it even though fetch_every_days has not passed."""
        return False

    def last_vintage_dir(self, raw_dir: Path) -> Path | None:
        """The raw folder of this source's newest other stored vintage, so a download can skip
        what keeps_files will carry over from it (years already complete, details already read)."""
        root = Path(raw_dir).parent.parent
        if root.name != self.source_id:
            return None
        here = Path(raw_dir).resolve()
        dirs = [p for p in root.glob("*/*") if p.is_dir() and p.resolve() != here and p.parent.name != "_incoming"]
        return max(dirs, key=lambda p: (p.name, p.parent.name)) if dirs else None

    def known_codes(self, scheme: str) -> set[str]:
        return {c["code"] for c in catalogue.entity_codes() if c["scheme"] == scheme}

    def ingest(self, store: VintageStore, from_path: Path | None = None, release: str | None = None) -> tuple[Manifest, bool]:
        """Fetch (or copy from from_path), store and stage one vintage.

        Returns (manifest, is_new). If the content matches a stored vintage
        exactly, nothing is written and that vintage is returned.
        """
        fetched_at = now_utc()
        staging = store.paths.raw / self.source_id / "_incoming" / fetched_at.strftime("%Y%m%dT%H%M%SZ")
        staging.mkdir(parents=True, exist_ok=True)
        try:
            if from_path:
                origin = self._copy_local(from_path, staging)
                release = release or self.release_from_files(list(staging.iterdir())) or self.default_release(fetched_at)
            else:
                release = release or self.default_release(fetched_at)
                self._cache = HttpCache(store.paths.raw / self.source_id / "http_cache.json", store.paths.home)
                try:
                    origin = self.download(staging, release)
                finally:
                    self._say_reused()
                if self.fetched_urls:
                    from worldmodel_data import addresses
                    addresses.remember(store.paths.home, self.source_id, self.fetched_urls)
            files = [p for p in staging.iterdir() if p.is_file()]
            if not files:
                raise ConnectorError(f"{self.source_id}: no files fetched")
            if self.keeps_files:
                self._carry_files(store, staging)
                files = [p for p in staging.iterdir() if p.is_file()]
            sha, file_info = sha256_files(files)
            existing = store.find_by_hash(self.source_id, sha)
            if existing:
                log.info("%s: content unchanged since vintage %s", self.source_id, existing.vintage)
                shutil.rmtree(staging, ignore_errors=True)
                if self._cache:
                    self._cache.commit(store.paths.home / existing.raw_dir)
                if existing.stage_version < self.stage_version:
                    existing = self.restage(store, existing)
                return existing, False

            vintage = store.vintage_name(self.source_id, release, fetched_at)
            raw_dir = store.new_raw_dir(self.source_id, vintage, fetched_at)
            for f in files:
                shutil.move(str(f), raw_dir / f.name)
            shutil.rmtree(staging, ignore_errors=True)
            if self._cache:
                self._cache.commit(raw_dir)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

        manifest = Manifest(
            source_id=self.source_id, vintage=vintage, release=release, retrieved_at=fetched_at.isoformat(),
            origin=origin, sha256=sha, raw_dir=str(raw_dir.relative_to(store.paths.home)), files=file_info,
            fetch_version=self.fetch_version,
        )
        self._stage_vintage(store, manifest)
        log.info("%s: stored vintage %s (%s)", self.source_id, vintage, self._counts(manifest))
        self._review(store, manifest)
        if self.keep_vintages:
            gone = store.prune(self.source_id, self.keep_vintages)
            if gone:
                log.info("%s: removed %d older vintage(s); the newest carries their history", self.source_id, gone)
        return manifest, True

    @staticmethod
    def _counts(manifest) -> str:
        """What a vintage holds, for the log: figures, plus history rows (crowd questions, forecasts)
        for sources that keep none, so "0 rows" does not read as a failure."""
        parts = [f"{manifest.row_count:,} rows"]
        if getattr(manifest, "history_count", 0):
            parts.append(f"{manifest.history_count:,} history rows")
        return ", ".join(parts)

    def restage(self, store: VintageStore, manifest: Manifest) -> Manifest:
        """Stage a stored vintage again from its raw files, after a fix to stage()."""
        raw_dir = store.paths.home / manifest.raw_dir
        if not raw_dir.is_dir():
            raise ConnectorError(f"{self.source_id}: raw files for vintage {manifest.vintage} are gone ({raw_dir})")
        self._stage_vintage(store, manifest)
        log.info("%s: staged vintage %s again (%s)", self.source_id, manifest.vintage, self._counts(manifest))
        if manifest.held:  # the loader was fixed since: see whether the download is all right now
            manifest.held = None
            manifest.write(store.vintage_dir(self.source_id, manifest.vintage) / "manifest.json")
            self._review(store, manifest)
        return manifest

    def _review(self, store: VintageStore, manifest: Manifest) -> None:
        """Compare a new vintage with the last one (layout.py); it may be held back. Never fails a fetch."""
        from worldmodel_data import layout

        try:
            layout.review(store, manifest, self)
        except Exception as exc:  # noqa: BLE001 - a check on the side: the download itself is fine
            log.warning("%s: could not compare its layout with the last download (%s)", self.source_id, exc)

    def _stage_vintage(self, store: VintageStore, manifest: Manifest) -> None:
        """Write the staged parquet files and manifest for a vintage whose raw files are stored."""
        raw_dir, release, vintage = store.paths.home / manifest.raw_dir, manifest.release, manifest.vintage
        out_dir = store.vintage_dir(self.source_id, vintage)
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in ("texts.parquet", "events.parquet", "layers.parquet", "cities.parquet", "city_values.parquet", "places.parquet",
                     *(f"{t}.parquet" for t in HISTORY_COLUMNS)):
            (out_dir / name).unlink(missing_ok=True)
        con = duckdb.connect()
        try:
            try:
                query = self.stage(con, raw_dir, release, vintage)
            finally:
                self._say_reused()
            cols = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in STAGED_COLUMNS.items())
            con.execute(f"CREATE TABLE staged AS SELECT {cols} FROM ({query}) WHERE value IS NOT NULL")
            self._carry_series(store, manifest, con)
            rows = con.execute("SELECT count(*) FROM staged").fetchone()[0]
            texts = 0
            if self.texts_query:
                tcols = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in TEXT_COLUMNS.items())
                con.execute(f"CREATE TABLE staged_texts AS SELECT {tcols} FROM ({self.texts_query}) "
                            "WHERE content IS NOT NULL AND content <> ''")
                texts = con.execute("SELECT count(*) FROM staged_texts").fetchone()[0]
                if texts:
                    con.execute(f"COPY staged_texts TO '{(out_dir / 'texts.parquet').as_posix()}' "
                                "(FORMAT parquet, COMPRESSION zstd)")
            events = 0
            if self.events_query:
                ecols = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in EVENT_COLUMNS.items())
                con.execute(f"CREATE TABLE staged_events AS SELECT {ecols} FROM ({self.events_query}) "
                            "WHERE start_date IS NOT NULL AND kind IS NOT NULL")
                events = con.execute("SELECT count(*) FROM staged_events").fetchone()[0]
                if events:
                    con.execute(f"COPY staged_events TO '{(out_dir / 'events.parquet').as_posix()}' "
                                "(FORMAT parquet, COMPRESSION zstd)")
            if self.layers:
                con.execute(f"CREATE TABLE staged_layers ({', '.join(f'{c} {t}' for c, t in LAYER_COLUMNS.items())})")
                con.executemany(f"INSERT INTO staged_layers VALUES ({', '.join('?' * len(LAYER_COLUMNS))})", [
                    (self.source_id, manifest.vintage, lay["layer_id"], lay["name"], lay.get("description", ""), lay["kind"],
                     lay.get("feature_count", 0), lay["geojson"]) for lay in self.layers])
                con.execute(f"COPY staged_layers TO '{(out_dir / 'layers.parquet').as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
            city_counts = []
            for q, cols, name in ((self.cities_query, CITY_COLUMNS, "cities"), (self.city_values_query, CITY_VALUE_COLUMNS, "city_values"),
                                  (self.places_query, PLACE_COLUMNS, "places")):
                n = 0
                if q:
                    sel = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in cols.items() if c not in ("source_id", "vintage"))
                    con.execute(f"CREATE TABLE staged_{name} AS SELECT '{self.source_id}' AS source_id, "
                                f"'{vintage}' AS vintage, {sel} FROM ({q})")
                    n = con.execute(f"SELECT count(*) FROM staged_{name}").fetchone()[0]
                    if n:
                        con.execute(f"COPY staged_{name} TO '{(out_dir / f'{name}.parquet').as_posix()}' "
                                    "(FORMAT parquet, COMPRESSION zstd)")
                city_counts.append(n)
            history = 0
            for name, q in self.history_queries.items():
                cols = HISTORY_COLUMNS[name]
                sel = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in cols.items() if c not in ("source_id", "vintage"))
                con.execute(f"CREATE TABLE staged_{name} AS SELECT '{self.source_id}' AS source_id, "
                            f"'{vintage}' AS vintage, {sel} FROM ({q})")
                n = con.execute(f"SELECT count(*) FROM staged_{name}").fetchone()[0]
                if n:
                    con.execute(f"COPY staged_{name} TO '{(out_dir / f'{name}.parquet').as_posix()}' "
                                "(FORMAT parquet, COMPRESSION zstd)")
                history += n
            if rows == 0 and texts == 0 and events == 0 and not self.layers and not any(city_counts) and not history \
                    and not getattr(self, "may_be_empty", False):
                raise ConnectorError(f"{self.source_id}: staged 0 rows from {raw_dir}")
            parquet = out_dir / "observations.parquet"
            con.execute(f"COPY staged TO '{parquet.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        finally:
            con.close()

        # What the source lists about itself: its own series as indicators, and group memberships.
        for name, data in (("indicators.json", self.listed_indicators), ("memberships.json", self.listed_memberships)):
            if data:
                (out_dir / name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

        manifest.row_count, manifest.stage_version = rows, self.stage_version
        manifest.text_count, manifest.event_count, manifest.layer_count = texts, events, len(self.layers)
        manifest.city_count, manifest.city_value_count, manifest.place_count = city_counts
        manifest.history_count = history
        manifest.write(out_dir / "manifest.json")

    def _carry_series(self, store: VintageStore, manifest: Manifest, con: duckdb.DuckDBPyConnection) -> None:
        """Copy into `staged` the rows of each carried series this vintage lacks, from the newest other
        vintage that has them (one fetched earlier if there is one), under this vintage's name."""
        if not self.carried_series:
            return
        have = {r[0] for r in con.execute("SELECT DISTINCT indicator_id FROM staged").fetchall()}
        others = [m for m in store.manifests(self.source_id) if m.vintage != manifest.vintage]
        others.sort(key=lambda m: (m.retrieved_at <= manifest.retrieved_at, m.retrieved_at), reverse=True)
        cols = ", ".join(f"{sql_str(manifest.vintage)} AS vintage" if c == "vintage" else c for c in STAGED_COLUMNS)
        for ind, why in self.carried_series.items():
            if ind in have:
                continue
            for m in others:
                folder = store.vintage_dir(self.source_id, m.vintage)
                parquet = sql_str((folder / "observations.parquet").as_posix())
                if not (folder / "observations.parquet").exists():
                    continue
                n = con.execute(f"SELECT count(*) FROM read_parquet({parquet}) WHERE indicator_id = ?", [ind]).fetchone()[0]
                if not n:
                    continue
                con.execute(f"INSERT INTO staged SELECT {cols} FROM read_parquet({parquet}) WHERE indicator_id = ?", [ind])
                try:
                    listed = json.loads((folder / "indicators.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    listed = []
                if not any(i.get("id") == ind for i in self.listed_indicators):
                    self.listed_indicators += [i for i in listed if i.get("id") == ind]
                log.info("%s: %s is no longer published (%s); kept %s rows from vintage %s",
                         self.source_id, ind, why, f"{n:,}", m.vintage)
                break

    def _carry_files(self, store: VintageStore, staging: Path) -> None:
        """Copy into `staging` the last vintage's files whose names it does not have."""
        last = store.latest(self.source_id, held=True)  # a held-back copy too: its files must not be lost
        if not last:
            return
        have = {p.name.lower() for p in staging.iterdir()}
        old = store.paths.home / last.raw_dir
        for f in sorted(old.iterdir()) if old.is_dir() else []:
            if f.is_file() and f.name.lower() not in have and f.name != "http_cache.json":
                shutil.copy2(f, staging / f.name)

    def _copy_local(self, from_path: Path, dest: Path) -> str:
        from_path = Path(from_path)
        if from_path.is_file():
            files = [from_path]
        else:
            from worldmodel_data.manual import files as folder_files  # skips notes, part downloads, subfolders
            files = folder_files(from_path)
            if not files:
                raise FileNotFoundError(f"no files to load in {from_path}")
        for f in files:
            shutil.copy2(f, dest / f.name)
        return f"file:{from_path.as_posix()}"

    def get(self, url: str, dest: Path, headers: dict[str, str] | None = None, cached: bool = True,
            timeout: float | None = None, retry_waits: tuple[int, ...] = RETRY_WAITS) -> None:
        """Download url to dest, unless the server says our stored copy is still current.
        A download cut off part way is resumed where it stopped (HTTP Range); a site that
        does not send its intermediate certificate gets it fetched from the address its
        own certificate names (AIA), then the download is tried again. `headers` are sent
        as well (an API key); cached=False for a URL that carries a key, so it is neither
        logged nor kept in http_cache.json. `timeout` (seconds) replaces the usual two minutes
        and `retry_waits` the waits after HTTP 429/503, for a source with a fallback of its own."""
        cache = self._cache if cached else None
        extra = dict(headers or {})
        headers = {**(cache.conditional_headers(url) if cache else {}), **extra}
        log.info("GET %s%s", url if cached else re.sub(r"(api_key|key)=[^&]+", r"\1=...", url),
                 " (if changed)" if cache and len(headers) > len(extra) else "")
        fixed_chain = timed_out = False
        attempt = 0
        while True:
            try:
                with self.client.stream("GET", url, headers=headers,
                                        **({"timeout": timeout} if timeout else {})) as r:
                    if r.status_code in (429, 503) and attempt < len(retry_waits):
                        wait = _retry_after(r.headers.get("retry-after"), retry_waits[attempt])
                        log.info("HTTP %s (server busy or asking us to slow down); trying again in %ss",
                                 r.status_code, wait)
                        attempt += 1
                        time.sleep(wait)
                        continue
                    try:
                        self._save(r, url, dest, cache)
                        return
                    except CUT_OFF as exc:
                        cut, first = exc, r.headers
                self._resume(url, dest, cut)
                if cache:
                    cache.note(url, dest.name, first.get("etag"), first.get("last-modified"))
                return
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                # A site that did not answer in time (or a Windows "connected party did not properly
                # respond", WinError 10060) is often a passing fault: wait and try once more.
                if not timed_out and _no_answer(exc):
                    timed_out = True
                    log.info("%s did not answer in time (%s); trying once more in %ss", httpx.URL(url).host,
                             exc or type(exc).__name__, TIMEOUT_WAIT)
                    time.sleep(TIMEOUT_WAIT)
                    continue
                if not isinstance(exc, httpx.ConnectError) or fixed_chain \
                        or "certificate verify failed" not in str(exc).lower():
                    raise
                fixed_chain = True
                self._client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=120, follow_redirects=True,
                                            verify=aia_context(httpx.URL(url).host))
                log.info("%s did not send its full certificate chain; fetched the missing certificate and trying again",
                         httpx.URL(url).host)

    def _resume(self, url: str, dest: Path, exc: Exception, tries: int = 6) -> None:
        """Carry on a download that was cut off, from the bytes already in dest."""
        total = None
        for i in range(tries):
            have = dest.stat().st_size if dest.exists() else 0
            if total is not None and have >= total:
                return
            log.warning("download of %s cut off after %.0f MB (%s); resuming", url, have / 1e6, exc)
            time.sleep(2 * (i + 1))
            try:
                with self.client.stream("GET", url, headers={"Range": f"bytes={have}-"}) as r:
                    if r.status_code == 416:  # nothing left to send
                        return
                    if r.status_code not in (200, 206):
                        raise ConnectorError(f"GET {url} returned HTTP {r.status_code} while resuming")
                    if r.status_code == 206:
                        m = re.search(r"/(\d+)$", r.headers.get("content-range", ""))
                        total = int(m.group(1)) if m else None
                    else:  # the server ignores ranges: start again
                        have, total = 0, int(r.headers["content-length"]) if r.headers.get("content-length") else None
                    with dest.open("ab" if r.status_code == 206 else "wb") as fh:
                        for chunk in r.iter_bytes():
                            fh.write(chunk)
                            self.downloaded_bytes += len(chunk)
                if total is None or dest.stat().st_size >= total:
                    return
            except CUT_OFF as e:
                exc = e
        raise ConnectorError(f"GET {url}: the download was cut off {tries + 1} times (last: {exc}); "
                             "the next refresh tries again")

    def _save(self, r: httpx.Response, url: str, dest: Path, cache: HttpCache | None) -> None:
        """Store a response, or reuse the stored copy on 304 Not Modified."""
        if r.status_code == 304 and cache and (stored := cache.stored_file(url)):
            log.info("not modified, reusing %s", stored)
            shutil.copy2(stored, dest)
            cache.note(url, dest.name, cache.entries[url].get("etag"), cache.entries[url].get("last_modified"))
            return
        if r.status_code != 200:
            raise ConnectorError(f"GET {url} returned HTTP {r.status_code}")
        with dest.open("wb") as fh:
            for chunk in r.iter_bytes():
                fh.write(chunk)
                self.downloaded_bytes += len(chunk)
        if cache:
            cache.note(url, dest.name, r.headers.get("etag"), r.headers.get("last-modified"))


def _no_answer(exc: Exception) -> bool:
    """A request that got no answer in time, as opposed to one refused or with a bad certificate."""
    if isinstance(exc, httpx.TimeoutException):
        return True
    text = str(exc).lower()
    return "10060" in text or "timed out" in text


def _retry_after(header: str | None, default: int) -> int:
    """Seconds to wait from a Retry-After header (seconds only), capped at two minutes."""
    try:
        return max(1, min(int(header), 120)) if header else default
    except ValueError:
        return default


def sql_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"
