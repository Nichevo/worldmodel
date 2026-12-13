"""Ask AI extras: studies from the app's reading list (research.yaml) that bear on a question, given to the model
to quote as [R1], [R2]; and steps in the app the answer points to (open a country, compare countries on a
figure, two periods), offered under the answer as "Do it" buttons."""

from __future__ import annotations

import re
from functools import lru_cache

from worldmodel_contract import research as R

STOP = set("""a an and are as at be been but by can could did do does for from had has have how i if in into is it its
more most much not of on or our over so than that the their them then there these they this those to up was we were what
when where which while who why will with would you your about after before between during each other same some such
very just also any all only own out no yes like make made per year years last next new old many few one two""".split())
TOP = 3


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z\-]{2,}", text.lower()) if w not in STOP}


@lru_cache(maxsize=1)
def _claims() -> list[tuple[str, dict, set[str]]]:
    out = []
    for key, c in R.claims().items():
        text = " ".join([c.get("claim", ""), *(c.get("facts") or []), key.replace(".", " ").replace("_", " ")])
        out.append((key, c, _words(text)))
    return out


def research_for(question: str, extra: str = "", top: int = TOP) -> list[dict]:
    """The studies behind the reading-list claims that share the most words with the question (and the page's
    title), at most `top`, each once: {ref: "R1", id, who, year, title, url, finding, numbers, claim}."""
    asked = _words(question) | _words(extra)
    if not asked:
        return []
    scored = []
    for key, c, words in _claims():
        hit = len(asked & words)
        if hit >= 2:
            scored.append((hit, key, c))
    scored.sort(key=lambda t: (-t[0], t[1]))
    st = R.studies()
    out: list[dict] = []
    seen: set[str] = set()
    for _, key, c in scored:
        for ref in c.get("studies") or []:
            s = st.get(ref.get("id"))
            if not s or s["id"] in seen:
                continue
            seen.add(s["id"])
            out.append({"ref": f"R{len(out) + 1}", "id": s["id"], "who": s.get("who"), "year": s.get("year"),
                        "title": s.get("title"), "url": s.get("url"), "finding": s.get("finding"),
                        "numbers": s.get("numbers"), "claim": c.get("claim", ""), "says": ref.get("says", "supports")})
            if len(out) >= top:
                return out
    return out


def research_text(found: list[dict]) -> str:
    return "\n".join(f"[{r['ref']}] {r['who']} ({r['year']}), {r['title']}: {r['finding']}"
                     + (f" ({r['numbers']})" if r.get("numbers") else "") for r in found)


# Words in an answer that name a figure the app charts, and the indicator to open.
FIGURES = {
    "inflation": "inflation", "unemployment": "unemployment", "jobless": "unemployment",
    "gdp growth": "gdp_growth", "economic growth": "gdp_growth", "growth rate": "gdp_growth",
    "government debt": "govt_debt_gdp", "public debt": "govt_debt_gdp", "life expectancy": "life_expectancy",
    "population": "pop_total", "gdp per person": "gdp_per_capita_usd", "gdp per capita": "gdp_per_capita_usd",
    "fertility": "tfr", "birth rate": "tfr", "emissions": "co2_per_capita", "military spending": "milex_gdp",
}
SKIP_NAMES = {"world", "union", "states", "republic", "islands", "america", "europe", "asia", "africa", "guinea", "south", "north"}
MAX_STEPS = 4


def steps_for(q, question: str, answer: str, entity: str | None = None) -> list[dict]:
    """Steps in the app an answer points to: open the countries it names, compare them on a figure it names,
    or look at one country's figure over two periods. {kind, label, href}; at most MAX_STEPS."""
    text = f"{question}\n{answer}"
    low = text.lower()
    named: list[str] = []
    for r in q("SELECT entity_id, short_name, name, type FROM entities WHERE type IN ('country', 'group') AND valid_to IS NULL"):
        for nm in {r["short_name"], r["name"]}:
            if not nm or len(nm) < 4 or nm.lower() in SKIP_NAMES:
                continue
            if re.search(rf"(?<![A-Za-z]){re.escape(nm)}(?![A-Za-z])", text):
                pos = text.find(nm)
                named.append((pos, r["entity_id"], r["short_name"] or r["name"]))
                break
    named.sort()
    ids, label = [], {}
    for _, e, nm in named:
        if e not in ids:
            ids.append(e)
            label[e] = nm
    if entity and entity not in ids:
        ids.insert(0, entity)
        label.setdefault(entity, entity)
    known = {r["indicator_id"] for r in q("SELECT indicator_id FROM indicators")}
    figs = []
    for w, ind in FIGURES.items():
        if w in low and ind in known and ind not in figs:
            figs.append(ind)
    names = {r["indicator_id"]: r["name"] for r in q("SELECT indicator_id, name FROM indicators WHERE indicator_id IN (SELECT unnest(?))", [figs])} if figs else {}
    steps: list[dict] = []
    if figs and len(ids) >= 2:
        some = ids[:6]
        steps.append({"kind": "compare", "label": f"Compare {', '.join(label.get(e, e) for e in some)} on {names.get(figs[0], figs[0]).lower()}",
                      "href": f"/compare?ids={','.join(some)}&indicator={figs[0]}"})
    if figs and ids:
        steps.append({"kind": "chart", "label": f"{label.get(ids[0], ids[0])}: {names.get(figs[0], figs[0]).lower()} over time",
                      "href": f"/indicator/{figs[0]}?e={ids[0]}"})
    if ids and re.search(r"\b(19|20)\d0s\b|\bsince (19|20)\d\d\b|\bbefore and after\b|\bcompared with the\b", low):
        steps.append({"kind": "periods", "label": f"{label.get(ids[0], ids[0])} in two periods",
                      "href": f"/compare?tab=periods&entity={ids[0]}"})
    for e in ids:
        if e != entity:
            steps.append({"kind": "page", "label": f"Open {label.get(e, e)}", "href": f"/entity/{e}"})
    seen, out = set(), []
    for s in steps:
        if s["href"] not in seen:
            seen.add(s["href"])
            out.append(s)
    return out[:MAX_STEPS]
