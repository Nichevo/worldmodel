"""The manual downloads folder: <home>/manual/<source>/.

Some sites refuse downloads from scripts, or need a sign-in, so their files are
saved by hand. Each such source has its own folder here; save the file in it and
run `.\\load.bat` (every folder) or `.\\load.bat <source>`, or just `.\\refresh.bat`,
which reads these folders for sources that are loaded by hand and falls back to
them when a download fails. Files are only ever moved to an `old` subfolder,
never deleted.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import zipfile
from pathlib import Path

from worldmodel_data.config import Paths

# Sources whose sites often block scripted downloads: they get a folder too, and a
# refresh falls back to it when the download fails.
FALLBACK = {"world_policy", "rbnz", "mbie_energy", "us_census_voting", "idea_turnout", "powell_thyne", "anthropic_aei", "ilostat_earnings", "ilostat_hours", "remote_lwb", "natixis_gri", "un_wup", "nz_corrections", "nz_election_turnout", "ms_ai_diffusion",
            "unga_votes", "un_vetoes", "imf_mona", "wto_disputes", "un_treaties", "crisiswatch", "nsidc_sea_ice",
            "celestrak_satcat", "nager_holidays", "wbl", "unodc_crime",
            "ookla_speedtest", "baci", "usgs_mcs", "wmd", "worldsteel", "faostat", "wb_pinksheet", "fao_ffpi", "anz_cpi", "iea_ev",
            "cow_religion", "cldr_languages", "glottolog",
            "owid_climate", "noaa_gml", "nasa_gistemp", "noaa_enso", "ibtracs", "gdacs", "cckp", "cckp_normals", "who_aqdb", "marine_regions", "gebco_gazetteer", "natural_earth", "eia_refineries",
            "ucdp_ged", "acled", "oryx", "opensanctions", "gfp", "bls_laus_county", "chr_health", "fhfa_hpi", "nz_property_sales", "abs_dwellings", "usda_nass",
            "bitre_sea_freight", "world_port_index", "gfw_treecover", "mine_production"}
ABOUT = "_where to get it.txt"
OLD = "old"
_SKIP_SUFFIXES = (".tmp", ".crdownload", ".part", ".partial")


def root(p: Paths) -> Path:
    return p.home / "manual"


def folder(p: Paths, source_id: str) -> Path:
    return root(p) / source_id


def files(path: Path) -> list[Path]:
    """The files to load from a folder: not this module's notes, hidden files, part downloads or subfolders."""
    if not path.is_dir():
        return []
    return sorted(f for f in path.iterdir() if f.is_file() and not f.name.startswith(("_", ".", "~$"))
                  and not f.name.lower().endswith(_SKIP_SUFFIXES) and f.name.lower() != "desktop.ini")


def wanted(connectors: dict) -> list[str]:
    """Sources that get a folder made for them: loaded by hand, or often blocked."""
    return [s for s, cls in connectors.items() if cls.manual or s in FALLBACK]


def prepare(p: Paths, connectors: dict) -> list[str]:
    """Make the folder and one subfolder per source that needs it, each with a note on
    where to get the file. Returns the subfolders made this time."""
    from worldmodel_contract.catalogue import sources

    meta = sources()
    made = []
    root(p).mkdir(parents=True, exist_ok=True)
    write_info(p, connectors)
    try:  # the inbox: save any download here and the app files it (worldmodel_contract.inbox)
        from worldmodel_contract import inbox

        (p.home / "inbox").mkdir(parents=True, exist_ok=True)
        inbox._readme(p.home / "inbox")
    except OSError:
        pass
    (root(p) / "_read me.txt").write_text(
        "Files you download yourself, one folder per source.\r\n\r\n"
        "Save the file in its source's folder (keep the name the site gives it), then run one of:\r\n"
        "  .\\load.bat              loads every folder here that has a new file\r\n"
        "  .\\load.bat SOURCE       loads one folder, for example .\\load.bat rbnz\r\n"
        "  .\\refresh.bat           also reads these folders\r\n\r\n"
        "Loading the same file again changes nothing. When .\\load.bat SOURCE FILE is given a file\r\n"
        "from elsewhere, it is copied in here, and the folder's older files move to its 'old' folder.\r\n"
        "Nothing here is ever deleted.\r\n", encoding="utf-8")
    for source_id in wanted(connectors):
        d = folder(p, source_id)
        if not d.is_dir():
            d.mkdir(parents=True)
            made.append(source_id)
        s = meta.get(source_id)
        cls = connectors[source_id]
        how = ("This source is only loaded by hand." if cls.manual else
               "A refresh downloads this source itself; a file here is used when the site blocks the download.")
        keep = ("Every file here is loaded together (for example one per election, or the current and history files), "
                "so keep them all." if cls.keeps_files else "Keep only the newest file here; move older ones to the 'old' folder.")
        (d / ABOUT).write_text(
            f"{s.name if s else source_id}\r\n\r\nGet it from: "
            f"{s.manual.get if s and s.manual else s.url if s and s.url else '(see the Sources page)'}\r\n"
            f"{s.manual.what if s and s.manual else ''}\r\n\r\n"
            f"{how}\r\n{keep}\r\nThen run: .\\load.bat {source_id}\r\n", encoding="utf-8")
    return made


def write_info(p: Paths, connectors: dict) -> None:
    """Tell the app how each source is fetched and keeps its files (manual/_sources.json):
    the inbox, the To do list and the source table read it, since the app cannot see connectors."""
    info = {}
    for sid, cls in connectors.items():
        info[sid] = {"manual": bool(cls.manual), "fallback": sid in FALLBACK, "keeps_files": bool(cls.keeps_files),
                     "every_days": cls.fetch_every_days, "frozen": bool(getattr(cls, "frozen", False)),
                     "needs_env": list(cls.needs_env), "needs_settings": list(cls.needs_settings),
                     "pack": cls.pack, "switch": cls.switch, "files_only": bool(getattr(cls, "files_only", False))}
    try:
        (root(p) / "_sources.json").write_text(json.dumps(info, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


# Files that are plainly for another source, by name: moved to 'old' before the folder is read,
# so one misplaced file does not fail the source at every refresh.
NOT_THIS_SOURCE = {
    "un_wup": (re.compile(r"WPP\d{4}", re.IGNORECASE), "a World Population Prospects file (country totals)"),
}


def set_aside(p: Paths, source_id: str) -> list[str]:
    """Move files that belong to another source out of the way, into the folder's 'old'
    subfolder. Returns a line for each file moved."""
    rule = NOT_THIS_SOURCE.get(source_id)
    if not rule:
        return []
    d = folder(p, source_id)
    said = []
    for f in files(d):
        if rule[0].search(f.name):
            try:
                (d / OLD).mkdir(exist_ok=True)
                shutil.move(str(f), str(d / OLD / f.name))
            except OSError:
                continue
            said.append(f"{source_id}: moved {f.name} to {d / OLD} ({rule[1]}, not this source's file)")
    return said


# Sources whose file can come inside another source's download: Global Energy Monitor's
# "download everything" is one zip of every tracker, saved in the gem_infrastructure folder.
BUNDLED = {
    "gem_oil_gas_fields": ("gem_infrastructure", re.compile(r"Oil[- ]and[- ]Gas[- ]Extraction[- ]Tracker.*\.xlsx$", re.IGNORECASE)),
    "gem_steel_plants": ("gem_infrastructure", re.compile(r"^Plant-level data - Global Iron and Steel Tracker.*\.xlsx$", re.IGNORECASE)),
    "gem_cement_plants": ("gem_infrastructure", re.compile(r"^Plant-level data - Global Cement.*\.xlsx$", re.IGNORECASE)),
    "gem_iron_mines": ("gem_infrastructure", re.compile(r"Iron Ore Mines Tracker.*\.xlsx$", re.IGNORECASE)),
    "gem_coal_mines": ("gem_infrastructure", re.compile(r"^Global[- ]Coal[- ]Mine[- ]Tracker(?!.*Supplement).*\.xlsx$", re.IGNORECASE)),
    "gem_power": ("gem_infrastructure", re.compile(r"^Global[- ]Integrated[- ]Power.*\.xlsx$", re.IGNORECASE)),
    "gem_chemicals": ("gem_infrastructure", re.compile(r"Global[- ]Chemicals[- ]Tracker.*\.xlsx$", re.IGNORECASE)),
}


def unbundle(p: Paths, source_id: str) -> list[str]:
    """Take this source's workbook out of the newest bundle zip that holds one (see BUNDLED)
    into its own folder, unless a file there is already newer than that zip. Older files in
    the folder move to 'old'. Returns a line for what was taken."""
    rule = BUNDLED.get(source_id)
    if not rule:
        return []
    zips = sorted((f for f in files(folder(p, rule[0])) if f.suffix.lower() == ".zip"),
                  key=lambda f: f.stat().st_mtime, reverse=True)
    d = folder(p, source_id)
    own = files(d)
    for zp in zips:
        when = zp.stat().st_mtime
        if any(f.stat().st_mtime >= when for f in own):
            return []  # a file saved here by hand (or taken before) is as new as the bundle
        try:
            with zipfile.ZipFile(zp) as zf:
                hits = sorted((i for i in zf.infolist() if not i.is_dir() and rule[1].search(Path(i.filename).name)),
                              key=lambda i: i.file_size, reverse=True)
                if not hits:
                    continue
                name = Path(hits[0].filename).name
                d.mkdir(parents=True, exist_ok=True)
                for f in own:
                    (d / OLD).mkdir(exist_ok=True)
                    shutil.move(str(f), str(d / OLD / f.name))
                with zf.open(hits[0]) as src, open(d / name, "wb") as out:
                    shutil.copyfileobj(src, out)
        except (OSError, zipfile.BadZipFile) as exc:
            return [f"{source_id}: could not read {zp.name} ({exc})"]
        os.utime(d / name, (when, when))
        return [f"{source_id}: took {name} from {rule[0]}\\{zp.name}"]
    return []


def keep_copy(p: Paths, source_id: str, file: Path, keeps_files: bool) -> Path:
    """Copy a file loaded from elsewhere into its source's folder, so it stays with the
    others. For a source that loads one file at a time, older files move to 'old'."""
    d = folder(p, source_id)
    d.mkdir(parents=True, exist_ok=True)
    file = Path(file).resolve()
    if file.parent == d.resolve():
        return file
    if not keeps_files:
        for f in files(d):
            if f.name != file.name:
                (d / OLD).mkdir(exist_ok=True)
                shutil.move(str(f), str(d / OLD / f.name))
    target = d / file.name
    shutil.copy2(file, target)
    return target
