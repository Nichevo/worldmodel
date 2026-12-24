"""Links from one page of the app to another: each must open a page that exists and a view (tab) that page has. The views are
listed in app/web/lib/views.ts, which the menus, the tabs and the search are made from; a link written anywhere else (a card,
a find from the API, a guided tour, the Connections page) goes stale without a sound when a view moves or is renamed."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "app" / "web"
SOURCES = [*(p for d in ("app", "components", "lib") for p in (WEB / d).rglob("*.ts*")),
           *(ROOT / "app" / "api" / "worldmodel_api").glob("*.py"), *(ROOT / "contract" / "worldmodel_contract").rglob("*.yaml"), ROOT / "README.md"]
OTHER_SITES = {"emergency_outcomes.py", "feed_docs.yaml"}  # the links in these are on other sites' pages
# Names a page still takes from old bookmarks and passes on to where the view is now.
OLD = {("transport", "land"), ("forecasts", "scores")}


def _views() -> dict[str, tuple[str, set[str]]]:
    """{page: (the word its address names a view with, its views)}, such as "space": ("view", {"above", "moons", …})."""
    out: dict[str, tuple[str, set[str]]] = {}
    for block in (WEB / "lib" / "views.ts").read_text(encoding="utf-8").split("export const ")[1:]:
        page = re.search(r'(?:href: |= row\()"/([a-z-]+)"', block)
        if not page or "own: true" in block:  # own: each view is a page of its own, with nothing after its address
            continue
        param = (re.search(r'param: "(\w+)"', block) or [None, "tab"])[1]
        for vid, at in re.findall(r'\["([a-z0-9-]+)", "[^"]*"(?:, "[^"]*")?(?:, "/([a-z-]+)")?\]', block):
            out.setdefault(at or page[1], (param, set()))[1].add(vid)
    sections = re.search(r"const SECTIONS = \[(.*?)\n\];", (WEB / "app" / "entity" / "[id]" / "page.tsx").read_text(encoding="utf-8"), re.S)
    out["entity"] = ("tab", {*re.findall(r'key: "([a-z]+)"', sections[1]), "overview", "everything"})
    return out


def _links(pattern: str, files: list[Path] = SOURCES) -> dict[tuple, set[str]]:
    found: dict[tuple, set[str]] = {}
    for p in files:
        for m in re.finditer(pattern, p.read_text(encoding="utf-8")):
            found.setdefault(m.groups(), set()).add(p.name)
    return found


def test_links_to_a_view_open_one_that_exists():
    views = _views()
    assert len(views) > 30 and "nature" in views["climate"][1] and views["space"][0] == "view" and "money" in views["entity"][1]  # the patterns still find them
    links = _links(r'[ "\'`(]/([a-z-]+)(?:/[^\s"\'`?]*)?\?(?:[^\s"\'`]*&)?(tab|view)=([A-Za-z0-9_-]+)')
    assert len(links) > 80
    wrong = {f"/{page}?{param}={vid}": sorted(files) for (page, param, vid), files in links.items()
             if page in views and param == views[page][0] and vid not in views[page][1] and (page, vid) not in OLD}
    assert not wrong, f"links to a view that its page does not have: {wrong}"


def test_links_open_a_page_that_exists():
    pages = {p.name for p in (WEB / "app").iterdir() if p.is_dir()}
    links = _links(r'(?:href|"open)["\']?\s*[:=]\s*\{?\s*f?["\'`]/([a-z][a-z-]*)')
    links |= _links(r'path: "/([a-z][a-z-]*)', [p for p in SOURCES if p.name == "learn.yaml"])  # the guided tours' stops
    assert len(links) > 60
    wrong = {f"/{page}": sorted(files) for (page,), files in links.items() if page not in pages and not files <= OTHER_SITES}
    assert not wrong, f"links to a page that does not exist: {wrong}"
