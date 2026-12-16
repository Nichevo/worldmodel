"""Religion in conflicts and in politics: two hand-saved datasets.

relac
    Religion and Armed Conflict (RELAC) data, 1975-2015 (Svensson and Nilsson, Journal of
    Conflict Resolution 2018): each UCDP armed conflict and year, marked for whether the
    fighting is over religious claims (an incompatibility stated in religious terms) and
    whether the two sides differ in religion. Saved by hand from the journal's figshare page
    (Relac-JCRrep.xlsx). Written as counts of such conflicts per country and year, and as one
    flag per UCDP conflict and year (entity world, breakdown conflict=<UCDP id>) so the Wars
    page can mark each conflict.

pew_restrictions
    Pew Research Center, Global Restrictions on Religion 2007-2022: the Government
    Restrictions Index (GRI) and Social Hostilities Index (SHI), 0-10, per country and year.
    Pew asks for a free sign-in, so the dataset is saved by hand (Excel, CSV or SPSS .sav).

Both readers find their columns by name, loosely, and say which headers they saw when they
cannot, so a changed layout fails with a clear message.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import struct
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.borders_then import gw_entity
from worldmodel_data.connectors.cities import country_by_name
from worldmodel_data.connectors.tabular import Rows, entity_for, indicator, key, num, xlsx_rows, xlsx_sheet_names

log = logging.getLogger(__name__)

RELAC_PAGE = ("https://sage.figshare.com/articles/Supplemental_Material_Relac-JCRrep_-_Disputes_over_the_Divine_"
              "Introducing_the_Religion_and_Armed_Conflict_RELAC_Data_1975_to_2015/7613681/1")


def _tables(raw_dir: Path) -> list[tuple[str, list[list]]]:
    out: list[tuple[str, list[list]]] = []
    for p in sorted(raw_dir.iterdir()):
        suf = p.suffix.lower()
        if suf == ".csv":
            out.append((p.name, list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig", errors="replace"))))))
        elif suf in (".xlsx", ".xlsm"):
            for i, name in enumerate(xlsx_sheet_names(p)):
                out.append((f"{p.name} {name}", xlsx_rows(p, i)))
        elif suf == ".sav":
            out.append((p.name, sav_rows(p.read_bytes())))
    return out


def _find(head: list[str], *options: str, starts: tuple[str, ...] = ()) -> int | None:
    """The first column whose loose header equals one of the options, else starts with one of `starts`."""
    for o in options:
        if o in head:
            return head.index(o)
    for s in starts:
        for i, h in enumerate(head):
            if h.startswith(s):
                return i
    return None


def _flag(v) -> int | None:
    """1 for yes, 0 for no, None for blank: numbers above zero count as yes (some files grade 0/1/2)."""
    if v is None or str(v).strip() == "":
        return None
    s = str(v).strip().lower()
    if s in ("yes", "y", "true"):
        return 1
    if s in ("no", "n", "false"):
        return 0
    n = num(v)
    return None if n is None else int(n > 0)


# ----------------------------------------------------------------------------- RELAC
CLAIM_HEADS = ("religiousincompatibility", "relincompatibility", "relinc", "religiousclaim", "religiousclaims",
               "relclaim", "relclaims", "reliss", "religiousissue", "religiousissues", "religiousdimension")
CLAIM_STARTS = ("relinc", "relclaim", "religiousinc", "religiousclaim", "reliss")
IDENT_HEADS = ("religiousidentity", "relidentity", "relid", "religiousdivide", "reldivide", "interreligious",
               "religiousidentitydivide", "identitydivide", "crossreligious", "differentreligion")
IDENT_STARTS = ("relid", "religiousident", "reldiv", "interrel", "crossrel")


def relac_read(table: list[list]) -> tuple[dict, dict]:
    """(per conflict {(id, year): (claim, identity)}, per country {(entity, year): [conflicts, claims, identity]})."""
    hi = None
    for i, r in enumerate(table[:20]):
        head = [key(c) for c in r]
        if _find(head, "conflictid", "conflict", "ucdpconflictid", "id", starts=("conflictid",)) is not None and \
                _find(head, "year") is not None and \
                (_find(head, *CLAIM_HEADS, starts=CLAIM_STARTS) is not None or
                 _find(head, *IDENT_HEADS, starts=IDENT_STARTS) is not None):
            hi = i
            break
    if hi is None:
        return {}, {}
    head = [key(c) for c in table[hi]]
    ci = _find(head, "conflictid", "ucdpconflictid", "conflict", "id", starts=("conflictid",))
    yi = _find(head, "year")
    cl = _find(head, *CLAIM_HEADS, starts=CLAIM_STARTS)
    idt = _find(head, *IDENT_HEADS, starts=IDENT_STARTS)
    gi = _find(head, "gwnoloc", "gwno", "gwnoa", starts=("gwnoloc",))
    li = _find(head, "location", "country", "countryname", "state")
    per_conflict: dict[tuple[str, int], tuple[int | None, int | None]] = {}
    per_country: dict[tuple[str, int], list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in table[hi + 1:]:
        def cell(j):
            return r[j] if j is not None and j < len(r) else None
        cid, y = cell(ci), num(cell(yi))
        if cid is None or str(cid).strip() == "" or not y:
            continue
        cid = str(int(num(cid))) if num(cid) is not None else str(cid).strip()
        y = int(y)
        claim, ident = _flag(cell(cl)), _flag(cell(idt))
        if (cid, y) in per_conflict:  # dyadic files repeat a conflict-year: any dyad with the mark marks it
            a, b = per_conflict[(cid, y)]
            claim = max(x for x in (a, claim) if x is not None) if a is not None or claim is not None else None
            ident = max(x for x in (b, ident) if x is not None) if b is not None or ident is not None else None
            per_conflict[(cid, y)] = (claim, ident)
            continue
        per_conflict[(cid, y)] = (claim, ident)
        ents: list[str] = []
        for g in re.split(r"[,;]\s*", str(cell(gi) or "")):
            n = num(g)
            if n is not None:
                e = gw_entity(int(n), date(y, 7, 1))
                if e:
                    ents.append(e)
        if not ents and cell(li):
            for name in re.split(r",(?![^()]*\))", str(cell(li))):
                e = country_by_name(name.strip())
                if e:
                    ents.append(e)
        for e in dict.fromkeys(ents):
            c = per_country[(e, y)]
            c[0] += 1
            c[1] += claim or 0
            c[2] += ident or 0
    return per_conflict, dict(per_country)


class RELAC(Connector):
    source_id = "relac"
    manual = True
    frozen = True  # a closed dataset (1975-2015)

    def default_release(self, fetched_at: datetime) -> str:
        return "2018"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2018"

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("relac: saved by hand: download Relac-JCRrep.xlsx from the journal's figshare page "
                             f"({RELAC_PAGE}) into var\\manual\\relac")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        per_conflict: dict = {}
        per_country: dict = {}
        seen: list[str] = []
        for label, table in _tables(raw_dir):
            a, b = relac_read(table)
            if a:
                per_conflict.update(a)
                for k, v in b.items():
                    per_country[k] = v
            elif table:
                seen.append(f"{label}: " + ", ".join(str(c) for c in table[0][:12] if c not in (None, "")))
        if not per_conflict:
            raise ConnectorError("relac: no table with a conflict id, a year and a religious claim or identity column "
                                 "was found. Headers seen: " + ("; ".join(seen[:4]) or "none"))
        rows = Rows()
        for (cid, y), (claim, ident) in per_conflict.items():
            if claim is not None:
                rows.add("iso3", "world", "relac_claim", y, claim, breakdown=f"conflict={cid}")
            if ident is not None:
                rows.add("iso3", "world", "relac_identity", y, ident, breakdown=f"conflict={cid}")
        for (e, y), (n, claims, ident) in per_country.items():
            rows.add("iso3", e, "relac_conflicts", y, n)
            rows.add("iso3", e, "relac_claim_conflicts", y, claims)
            rows.add("iso3", e, "relac_identity_conflicts", y, ident)
        note = "Svensson and Nilsson (2018), RELAC data 1975-2015, built on UCDP's armed conflicts."
        s = self.source_id
        self.listed_indicators = [
            indicator("relac_claim", "Conflict fought over religious claims (1 yes, 0 no)",
                      "For each UCDP armed conflict and year: 1 when what the sides fight over is stated in religious "
                      "terms (RELAC).", "yes/no", "conflict", s, "relac:claim", decimals=0, bounds=(0, 1),
                      breakdowns=["conflict"], default_on=False, notes=note),
            indicator("relac_identity", "Conflict sides differ in religion (1 yes, 0 no)",
                      "For each UCDP armed conflict and year: 1 when the government and the rebels mostly belong to "
                      "different religions (RELAC).", "yes/no", "conflict", s, "relac:identity", decimals=0,
                      bounds=(0, 1), breakdowns=["conflict"], default_on=False, notes=note),
            indicator("relac_conflicts", "Armed conflicts in RELAC", "Armed conflicts fought in the country that year "
                      "(UCDP, as read by RELAC).", "conflicts", "conflict", s, "relac:count", decimals=0,
                      aggregation={"method": "sum"}, notes=note),
            indicator("relac_claim_conflicts", "Armed conflicts over religious claims",
                      "Armed conflicts fought in the country that year where what the sides fight over is stated in "
                      "religious terms.", "conflicts", "conflict", s, "relac:claims", decimals=0,
                      aggregation={"method": "sum"}, notes=note),
            indicator("relac_identity_conflicts", "Armed conflicts between sides of different religions",
                      "Armed conflicts fought in the country that year where the sides mostly belong to different "
                      "religions.", "conflicts", "conflict", s, "relac:identity_count", decimals=0,
                      aggregation={"method": "sum"}, notes=note),
        ]
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- Pew restrictions
def pew_restrictions_read(table: list[list], label: str = "") -> dict[tuple[str, int], dict[str, float]]:
    """(entity, year) -> {gri, shi} from a table with a country column, a year column (or the year in the
    file name) and GRI / SHI columns; the item columns (GRI_Q1 ...) are passed over."""
    hi = None
    for i, r in enumerate(table[:20]):
        head = [key(c) for c in r]
        if any(h in ("gri", "shi") or re.fullmatch(r"(gri|shi)(index|score|\d{4})?", h) for h in head):
            hi = i
            break
    if hi is None:
        return {}
    head = [key(c) for c in table[hi]]
    ci = _find(head, "ctryeditorialname", "country", "countryname", "ctryname", "ctry", "name",
               starts=("ctryeditorial", "country"))
    yi = _find(head, "questionyear", "year", "datayear", starts=("questionyear",))
    fy = re.search(r"(20[012]\d)", label)
    cols = {}
    for i, h in enumerate(head):
        m = re.fullmatch(r"(gri|shi)(index|score)?", h)
        if m:
            cols.setdefault(m.group(1), i)
    out: dict[tuple[str, int], dict[str, float]] = {}
    if ci is None or not cols:
        return out
    for r in table[hi + 1:]:
        name = str(r[ci] if ci < len(r) else "").strip()
        y = num(r[yi]) if yi is not None and yi < len(r) else None
        y = int(y) if y else int(fy.group(1)) if fy else None
        if not name or not y:
            continue
        ent = country_by_name(name) or entity_for("iso3", name.upper())
        if not ent:
            continue
        for k, i in cols.items():
            v = num(r[i]) if i < len(r) else None
            if v is not None and 0 <= v <= 10:
                out.setdefault((ent, y), {})[k] = v
    return out


class PewRestrictions(Connector):
    source_id = "pew_restrictions"
    manual = True

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("pew_restrictions: saved by hand: Pew asks for a free sign-in; save the Global "
                             "Restrictions on Religion dataset into var\\manual\\pew_restrictions")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        found: dict[tuple[str, int], dict[str, float]] = {}
        seen: list[str] = []
        for label, table in _tables(raw_dir):
            got = pew_restrictions_read(table, label)
            if got:
                for k, v in got.items():
                    found.setdefault(k, {}).update(v)
            elif table:
                seen.append(f"{label}: " + ", ".join(str(c) for c in table[0][:10] if c not in (None, "")))
        if not found:
            raise ConnectorError("pew_restrictions: no table with a country column and GRI or SHI columns was found. "
                                 "Headers seen: " + ("; ".join(seen[:4]) or "none"))
        rows = Rows()
        for (e, y), v in found.items():
            if "gri" in v:
                rows.add("iso3", e, "pew_gov_restrictions", y, v["gri"])
            if "shi" in v:
                rows.add("iso3", e, "pew_social_hostilities", y, v["shi"])
        note = "Pew Research Center, Global Restrictions on Religion (yearly reports since 2009)."
        s = self.source_id
        self.listed_indicators = [
            indicator("pew_gov_restrictions", "Government restrictions on religion (0-10)",
                      "Pew's Government Restrictions Index: laws, policies and actions by officials that restrict "
                      "religious beliefs and practices, 0 (none) to 10 (very high).", "index (0-10)", "society", s,
                      "pew:GRI", decimals=1, bounds=(0, 10), notes=note),
            indicator("pew_social_hostilities", "Social hostilities over religion (0-10)",
                      "Pew's Social Hostilities Index: hostile acts by private people, groups and organisations over "
                      "religion, from harassment to mob and sectarian violence, 0 (none) to 10 (very high).",
                      "index (0-10)", "society", s, "pew:SHI", decimals=1, bounds=(0, 10), notes=note),
        ]
        return rows.stage(con, self.source_id, vintage)


# ----------------------------------------------------------------------------- SPSS .sav (plain, uncompressed or bytecode)
def sav_rows(data: bytes) -> list[list]:
    """Rows of an SPSS .sav file (header row of variable names first), enough for Pew's datasets: numeric
    and short string variables, uncompressed or bytecode-compressed. Long strings are cut to their first
    segment. Returns [] when the file is not one this can read (ZSAV, unusual layouts)."""
    try:
        return _sav(data)
    except (struct.error, ValueError, IndexError, UnicodeDecodeError) as exc:
        log.warning("pew_restrictions: could not read the .sav file (%s); save it as Excel or CSV instead", exc)
        return []


def _sav(data: bytes) -> list[list]:
    if data[:4] != b"$FL2":
        return []
    end = "<" if struct.unpack("<i", data[64:68])[0] in (2, 3) else ">"
    compression = struct.unpack(end + "i", data[72:76])[0]
    if compression not in (0, 1):
        return []
    bias = struct.unpack(end + "d", data[84:92])[0]
    pos = 176
    vars_: list[tuple[str, int]] = []  # (name, width; 0 numeric, -1 continuation)
    long_names: dict[str, str] = {}
    while True:
        (rec,) = struct.unpack(end + "i", data[pos:pos + 4])
        pos += 4
        if rec == 2:
            typ, has_label, n_missing, _p, _w = struct.unpack(end + "iiiii", data[pos:pos + 20])
            name = data[pos + 20:pos + 28].decode("latin-1").strip()
            pos += 28
            if has_label:
                (ln,) = struct.unpack(end + "i", data[pos:pos + 4])
                pos += 4 + ((ln + 3) // 4) * 4
            pos += abs(n_missing) * 8
            vars_.append((name, typ))
        elif rec == 3:
            (n,) = struct.unpack(end + "i", data[pos:pos + 4])
            pos += 4
            for _ in range(n):
                pos += 8
                ln = data[pos]
                pos += ((ln + 1 + 7) // 8) * 8
            pos += 4  # the record-4 tag that must follow
            (n,) = struct.unpack(end + "i", data[pos:pos + 4])
            pos += 4 + 4 * n
        elif rec == 6:
            (n,) = struct.unpack(end + "i", data[pos:pos + 4])
            pos += 4 + 80 * n
        elif rec == 7:
            sub, size, count = struct.unpack(end + "iii", data[pos:pos + 12])
            pos += 12
            body = data[pos:pos + size * count]
            pos += size * count
            if sub == 13:
                for part in body.decode("latin-1").split("\t"):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        long_names[k.strip()] = v.strip()
        elif rec == 999:
            pos += 4
            break
        else:
            raise ValueError(f"record type {rec}")
    slots = len(vars_)
    cols = [i for i, (_, t) in enumerate(vars_) if t != -1]
    names = [long_names.get(vars_[i][0], vars_[i][0]) for i in cols]
    rows: list[list] = [names]

    def values():
        nonlocal pos
        if compression == 0:
            while pos + 8 <= len(data):
                yield data[pos:pos + 8]
                pos += 8
            return
        while pos + 8 <= len(data):
            codes = data[pos:pos + 8]
            pos += 8
            for c in codes:
                if c == 0:
                    continue
                if c == 252:
                    return
                if c == 253:
                    yield data[pos:pos + 8]
                    pos += 8
                elif c == 254:
                    yield b"        "
                elif c == 255:
                    yield None
                else:
                    yield struct.pack(end + "d", c - bias)

    it = values()
    while True:
        cells = []
        try:
            for _ in range(slots):
                cells.append(next(it))
        except StopIteration:
            break
        row = []
        for i in cols:
            name, typ = vars_[i]
            if typ == 0:
                raw = cells[i]
                v = None if raw is None else struct.unpack(end + "d", raw)[0]
                row.append(None if v is None or v < -1e300 else v)
            else:
                width = (typ + 7) // 8
                s = b"".join(c or b"" for c in cells[i:i + width]).decode("latin-1").strip()
                row.append(s)
        rows.append(row)
    return rows
