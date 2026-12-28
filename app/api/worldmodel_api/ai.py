"""Ask your local AI: questions about what is on screen, answered by a model in Ollama.

The app's server talks to Ollama (Settings: Ollama address), so a page opened from
another PC on the network can ask too. A question goes with the context the page
attached (the chart's figures as a table, descriptions, events, a highlighted
passage), each part ticked or unticked by the user. With "Search the web" ticked,
the model first writes a search query, the search engine in Settings answers it
(Brave Search with BRAVE_API_KEY, which can cost money past its monthly credit, or
SearXNG running locally, which is free), and the results go in as numbered sources
the answer cites as [1], [2] ...

Every answer is kept in the user folder (ai_answers.json) with its question,
context, model, sources and Ollama's own timings (tokens in and out, tokens a
second, load time), plus the time to the first word measured here; the AI notes
page lists them and its Statistics tab adds them up. Brave searches are counted
per day (ai_search_usage.json) and held to the daily and monthly limits in Settings.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Iterator

import httpx

from worldmodel_api import gpu, userdata

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
SYSTEM = (
    "You are a careful analyst inside a personal data app about countries. Answer the user's question using the "
    "context they attached (figures from the app's data, with units, years and sources) and, if given, the "
    "numbered web results. Rules: use figures from the context rather than from memory, and say which year and "
    "source a figure comes from; mark projections as projections; when the context does not answer the question, "
    "say so plainly before adding what you know in general; cite web results by their number in square brackets, "
    "like [2], and only for what they actually say; keep the answer short and clear, in plain English, with short "
    "paragraphs or a short list. When a numbered study from the app's reading list (like [R1]) bears on the "
    "answer, say what it found and cite it by that number; never invent studies."
)
QUERY_PROMPT = ("Write one web search query (at most 12 words) that would find up-to-date facts to answer this "
                "question. Reply with the query only, no quotes.\n\nQuestion: {q}")
_lock = threading.Lock()
MAX_ANSWERS = 5000


class SearchLimit(Exception):
    """A Brave search would go past a limit set in Settings."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _client(timeout: float = 30) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(timeout, connect=5), follow_redirects=True)


# ----------------------------------------------------------------------------- Ollama
def ollama_url(settings: dict | None = None) -> str:
    s = settings or userdata.settings()
    return direct((s.get("ollama_url") or os.environ.get("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/").removesuffix("/v1"))


def direct(url: str) -> str:
    """"localhost" as 127.0.0.1. On Windows, Python tries localhost's IPv6 address first and a refused
    connection there takes about 2 seconds before it falls back to IPv4, where Ollama and SearXNG listen,
    so every ask to them (AI status: two, the picture models: one) lost 2 seconds."""
    return re.sub(r"^(https?://)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", url, flags=re.IGNORECASE)


def models(settings: dict | None = None) -> list[dict]:
    """The models installed in Ollama, largest first: name, size (bytes), parameters, family, quantisation."""
    with _client(5) as c:
        r = c.get(f"{ollama_url(settings)}/api/tags")
        r.raise_for_status()
    out = []
    for m in r.json().get("models", []):
        d = m.get("details") or {}
        out.append({"name": m.get("name") or m.get("model"), "size": m.get("size"), "parameters": d.get("parameter_size"),
                    "family": d.get("family"), "quantization": d.get("quantization_level"), "modified_at": m.get("modified_at")})
    return sorted(out, key=lambda m: -(m["size"] or 0))


def default_model(settings: dict, installed: list[dict]) -> str | None:
    names = [m["name"] for m in installed]
    if settings.get("ai_model") in names:
        return settings["ai_model"]
    return names[0] if names else (settings.get("ai_model") or None)


def _options(settings: dict, **extra) -> dict:
    return {"temperature": settings["ai_temperature"], "num_ctx": settings["ai_context_tokens"], **extra}


def chat(settings: dict, body: dict, timeout: float = 600) -> dict:
    """One model call to Ollama's /api/chat, answered as its non-streamed reply ({"message": {"content"}, ...}).

    Sent streamed under the GPU guard (gpu.py), so a pause from another program (Forge) stops it at the next
    piece. Raises gpu.Paused when the AI is paused, httpx.HTTPStatusError when Ollama refuses (its own words),
    other httpx errors when it cannot be reached."""
    body = {**body, "stream": True}
    url = ollama_url(settings)
    parts: list[str] = []
    final: dict = {}
    with gpu.GUARD.using(str(body.get("model") or ""), url) as use, _client(timeout) as c, \
            c.stream("POST", f"{url}/api/chat", json=body) as r:
        if r.status_code >= 400:
            r.read()
            raise httpx.HTTPStatusError(_ollama_error_text(r), request=r.request, response=r)
        for line in r.iter_lines():
            use.check()
            if not line.strip():
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise httpx.HTTPStatusError(str(chunk["error"]), request=r.request, response=r)
            parts.append((chunk.get("message") or {}).get("content") or "")
            if chunk.get("done"):
                final = chunk
    return {**final, "message": {"role": "assistant", "content": "".join(parts)}}


def write_query(question: str, model: str, settings: dict) -> str:
    """The model's search query for a question (the question itself if the model gives nothing usable or the AI is paused)."""
    try:
        got = chat(settings, {
            "model": model,
            "messages": [{"role": "user", "content": QUERY_PROMPT.format(q=question[:2000])}],
            "options": _options(settings, temperature=0, num_predict=60)}, timeout=120)
        text = (got.get("message") or {}).get("content") or ""
    except (httpx.HTTPError, ValueError, gpu.Paused):
        text = ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip().splitlines()
    q = text[0].strip().strip('"').strip("'") if text else ""
    return q[:200] if 2 <= len(q) else question[:200]


# ----------------------------------------------------------------------------- web search
def _usage() -> dict:
    data = userdata._read_json("ai_search_usage.json", {})
    return data if isinstance(data, dict) else {}


def search_usage(settings: dict | None = None) -> dict:
    """Brave searches today and this month (UTC), the limits, and the estimated cost past the free credit."""
    s = settings or userdata.settings()
    days = _usage().get("brave", {})
    today, month = _now().strftime("%Y-%m-%d"), _now().strftime("%Y-%m")
    used_today = int(days.get(today, 0))
    used_month = sum(int(v) for d, v in days.items() if d.startswith(month))
    over = max(0, used_month - s["brave_free_monthly"])
    return {"engine": s["ai_search_engine"], "today": used_today, "month": used_month,
            "daily_limit": s["brave_daily_limit"] or None, "monthly_limit": s["brave_monthly_limit"] or None,
            "free_monthly": s["brave_free_monthly"], "price_per_1000": s["brave_price_per_1000"],
            "estimated_cost_usd": round(over * s["brave_price_per_1000"] / 1000, 2),
            "by_day": {d: v for d, v in sorted(days.items())[-62:]}}


def _count_brave() -> None:
    with _lock:
        data = _usage()
        days = data.setdefault("brave", {})
        today = _now().strftime("%Y-%m-%d")
        days[today] = int(days.get(today, 0)) + 1
        userdata._write_json("ai_search_usage.json", data)


def search_ready(settings: dict) -> tuple[bool, str]:
    engine = settings["ai_search_engine"]
    if engine == "off":
        return False, "Web search is off (Settings: Local AI)."
    if engine == "brave" and not os.environ.get("BRAVE_API_KEY"):
        return False, "No Brave key: add BRAVE_API_KEY=... to the .env file in the worldmodel folder and restart."
    if engine == "brave":
        u = search_usage(settings)
        if u["daily_limit"] and u["today"] >= u["daily_limit"]:
            return False, f"Today's Brave limit is used up ({u['today']} of {u['daily_limit']}; Settings: Local AI)."
        if u["monthly_limit"] and u["month"] >= u["monthly_limit"]:
            return False, f"This month's Brave limit is used up ({u['month']} of {u['monthly_limit']}; Settings: Local AI)."
    return True, ""


def web_search(query: str, settings: dict) -> list[dict]:
    """Results (title, url, snippet) from the engine in Settings. Raises SearchLimit or httpx errors."""
    ok, why = search_ready(settings)
    if not ok:
        raise SearchLimit(why)
    n = settings["ai_search_results"]
    if settings["ai_search_engine"] == "brave":
        with _client(20) as c:
            r = c.get(BRAVE_URL, params={"q": query, "count": n},
                      headers={"Accept": "application/json", "X-Subscription-Token": os.environ["BRAVE_API_KEY"]})
        if r.status_code < 500:
            _count_brave()  # Brave counts every request it answers
        r.raise_for_status()
        items = (r.json().get("web") or {}).get("results") or []
        return [{"title": _plain(i.get("title")), "url": i.get("url"), "snippet": _plain(i.get("description"))}
                for i in items[:n] if i.get("url")]
    with _client(20) as c:
        r = c.get(f"{direct(settings['searxng_url'])}/search", params={"q": query, "format": "json"})
        if r.status_code == 403:
            raise SearchLimit("SearXNG refused JSON answers: add 'json' under search: formats: in its settings.yml.")
        r.raise_for_status()
    items = r.json().get("results") or []
    return [{"title": _plain(i.get("title")), "url": i.get("url"), "snippet": _plain(i.get("content"))}
            for i in items[:n] if i.get("url")]


def _plain(text) -> str:
    return re.sub(r"<[^>]+>", "", str(text or "")).replace("&quot;", '"').replace("&#x27;", "'").replace("&amp;", "&")[:600]


# ----------------------------------------------------------------------------- answers
def answers() -> list[dict]:
    items = userdata._read_json("ai_answers.json", [])
    return items if isinstance(items, list) else []


def _save(rec: dict) -> None:
    with _lock:
        items = [x for x in answers() if x["id"] != rec["id"]] + [rec]
        userdata._write_json("ai_answers.json", items[-MAX_ANSWERS:])


def update_answer(answer_id: str, patch: dict) -> dict:
    with _lock:
        items = answers()
        rec = next((x for x in items if x["id"] == answer_id), None)
        if rec is None:
            raise KeyError(answer_id)
        if "rating" in patch:
            rec["rating"] = patch["rating"] if patch["rating"] in (-1, 0, 1) else rec.get("rating", 0)
        if "note" in patch:
            rec["note"] = str(patch["note"] or "")[:5000]
        if "tags" in patch:
            rec["tags"] = clean_tags(patch["tags"])
        userdata._write_json("ai_answers.json", items)
        return rec


def delete_answer(answer_id: str) -> bool:
    with _lock:
        items = answers()
        kept = [x for x in items if x["id"] != answer_id]
        if len(kept) == len(items):
            return False
        userdata._write_json("ai_answers.json", kept)
        return True


def clean_tags(tags) -> list[str]:
    if isinstance(tags, str):
        tags = tags.split(",")
    out = []
    for t in tags or []:
        t = " ".join(str(t).split()).lower()[:40]
        if t and t not in out:
            out.append(t)
    return out[:20]


def _prompt(question: str, context: list[dict], web: dict | None) -> str:
    parts = []
    for c in context:
        text = str(c.get("text") or "").strip()
        if text:
            parts.append(f"## {str(c.get('label') or 'Context')[:120]}\n{text[:200_000]}")
    if web and web.get("results"):
        lines = [f"[{i}] {r['title']} ({r['url']})\n{r['snippet']}" for i, r in enumerate(web["results"], 1)]
        parts.append(f"## Web results for \"{web.get('query', '')}\"\n" + "\n\n".join(lines))
    head = "\n\n".join(parts)
    return (f"{head}\n\n## Question\n{question}" if head else question)


MAX_IMAGE_BYTES = 6_000_000


def _images(found) -> list[str]:
    """Pictures sent with a question, as Ollama wants them: base64 without the data URL prefix."""
    out = []
    for v in (found or [])[:2] if isinstance(found, list) else []:
        if isinstance(v, str) and v.startswith("data:image/") and "," in v:
            v = v.split(",", 1)[1]
        if isinstance(v, str) and 0 < len(v) <= MAX_IMAGE_BYTES:
            out.append(v)
    return out


_SEES: dict[tuple[str, str], bool] = {}


def can_see(model: str, settings: dict, timeout: float = 5) -> bool:
    """Whether a model takes pictures (Ollama lists "vision" among its capabilities). The model
    list asks with a short wait; a question asks with a longer one, so a busy Ollama does not
    make a picture model look blind (an answer that timed out is not remembered)."""
    key = (ollama_url(settings), model)
    if key not in _SEES:
        try:
            with _client(timeout) as c:
                r = c.post(f"{ollama_url(settings)}/api/show", json={"model": model})
                caps = r.json().get("capabilities") or [] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return False
        _SEES[key] = "vision" in caps
    return _SEES[key]


def ask(req: dict, settings: dict | None = None) -> Iterator[dict]:
    """Stream one answer: events start, token (text), done (the saved record) or error.

    req: question, context [{label, text}], model, web {query, results} (from /ai/search),
    title, page, entity, indicator, group (shared by side-by-side answers)."""
    s = settings or userdata.settings()
    question = str(req.get("question") or "").strip()[:20_000]
    if not question:
        yield {"type": "error", "message": "Type a question first."}
        return
    model = req.get("model") or s.get("ai_model")
    if not model:
        try:
            model = default_model(s, models(s))
        except httpx.HTTPError as exc:
            yield {"type": "error", "message": _ollama_problem(exc, s)}
            return
    if not model:
        yield {"type": "error", "message": "No model installed in Ollama. Install one, for example: ollama pull qwen3:32b"}
        return
    context = [{"label": str(c.get("label") or "")[:120], "text": str(c.get("text") or "")} for c in req.get("context") or []
               if isinstance(c, dict) and str(c.get("text") or "").strip()]
    web = req.get("web") if isinstance(req.get("web"), dict) else None
    rec = {"id": secrets.token_hex(6), "created_at": userdata.now(), "question": question, "context": context,
           "model": model, "temperature": s["ai_temperature"], "web": web, "answer": "", "stats": {},
           "title": str(req.get("title") or "")[:200], "page": str(req.get("page") or "")[:2000],
           "entity": str(req.get("entity") or "")[:60] or None, "indicator": str(req.get("indicator") or "")[:80] or None,
           "group": str(req.get("group") or "")[:20] or None, "rating": 0, "tags": [], "note": ""}
    yield {"type": "start", "id": rec["id"], "model": model}
    images = _images(req.get("images"))
    sent = list(context)
    if s.get("ai_research_quotes", True):
        try:
            from worldmodel_api import ai_extras
            found = ai_extras.research_for(question, rec["title"])
        except Exception:  # the reading list is a nice-to-have: never stop an answer for it
            found = []
        if found:
            rec["research"] = found
            sent.append({"label": "Studies from the app's reading list", "text": ai_extras.research_text(found)})
    user = {"role": "user", "content": _prompt(question, sent, web)}
    if images:
        if can_see(model, s, timeout=30):
            user["images"] = images
            rec["picture"] = "sent"
        else:
            rec["picture"] = "not sent: this model cannot see pictures"
    messages = [{"role": "system", "content": SYSTEM}, user]
    started, first, final = time.monotonic(), None, {}
    try:
        with gpu.GUARD.using(model, ollama_url(s)) as use, _client(600) as c, c.stream("POST", f"{ollama_url(s)}/api/chat", json={
                "model": model, "messages": messages, "stream": True, "options": _options(s)}) as r:
            if r.status_code >= 400:
                r.read()
                raise httpx.HTTPStatusError(_ollama_error_text(r), request=r.request, response=r)
            for line in r.iter_lines():
                use.check()
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                msg = chunk.get("message") or {}
                if msg.get("thinking") and first is None:
                    yield {"type": "thinking"}
                text = msg.get("content") or ""
                if text:
                    if first is None:
                        first = time.monotonic() - started
                    rec["answer"] += text
                    yield {"type": "token", "text": text}
                if chunk.get("done"):
                    final = chunk
    except (httpx.HTTPError, RuntimeError, json.JSONDecodeError, gpu.Paused) as exc:
        msg = _ollama_problem(exc, s)
        if isinstance(exc, gpu.Paused) and rec["answer"]:
            msg += " The answer stopped part-way; ask again once it is free."
        if rec["answer"]:
            rec["stats"] = {"error": msg}
            _save(rec)
        yield {"type": "error", "message": msg, **({"id": rec["id"]} if rec["answer"] else {})}
        return
    ns = 1e9
    ev, evd = final.get("eval_count"), final.get("eval_duration")
    rec["stats"] = {
        "prompt_tokens": final.get("prompt_eval_count"), "answer_tokens": ev,
        "tokens_per_s": round(ev / (evd / ns), 1) if ev and evd else None,
        "first_token_s": round(first, 2) if first is not None else None,
        "load_s": round(final["load_duration"] / ns, 2) if final.get("load_duration") else None,
        "total_s": round(time.monotonic() - started, 2),
    }
    rec["answer"] = strip_thinking(rec["answer"])
    if s.get("ai_steps", True):
        try:
            from worldmodel_api import ai_extras
            from worldmodel_api.core import rows
            rec["steps"] = ai_extras.steps_for(rows, question, rec["answer"], rec["entity"])
        except Exception:  # steps are offered when they can be worked out; the answer stands without them
            rec["steps"] = []
    _save(rec)
    if rec["page"] or rec["title"]:
        try:
            userdata.add_history({"kind": "ai", "title": f"Asked {model}: {question[:200]}", "url": "/ai?answer=" + rec["id"],
                                  "entity": rec["entity"], "indicator": rec["indicator"]})
        except ValueError:
            pass
    yield {"type": "done", "answer": rec}


def strip_thinking(text: str) -> str:
    """The answer without a reasoning model's <think> ... </think> part."""
    return re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S).strip()


def _ollama_error_text(r: httpx.Response) -> str:
    try:
        return r.json().get("error") or r.text
    except ValueError:
        return r.text[:300]


def _ollama_problem(exc: Exception, s: dict) -> str:
    if isinstance(exc, gpu.Paused):
        return str(exc)
    if isinstance(exc, httpx.ConnectError):
        return (f"Could not reach Ollama at {ollama_url(s)}. Is it running? Start it (the Ollama app, or `ollama serve`), "
                "or change the address in Settings: Local AI.")
    if isinstance(exc, httpx.TimeoutException):
        return "Ollama took too long to answer; a large model may still be loading. Try again in a minute."
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Ollama said: {exc.args[0] if exc.args else exc.response.status_code}"
    return f"Ollama: {exc}"


def status(settings: dict | None = None) -> dict:
    s = settings or userdata.settings()
    out = {"enabled": s["ai_enabled"], "ollama": {"url": ollama_url(s), "ok": False, "error": None, "version": None},
           "models": [], "default_model": None, "compare_model": s["ai_model_compare"] or None}
    try:
        found = models(s)
        # Asked side by side: one at a time, a busy Ollama (loading a big model) made this call
        # slower than the web server waits, and the Ask AI box then showed "No models".
        # What each model can see is kept in the user folder (by model and its install time), so the
        # first status after the API starts does not ask Ollama about every model again (~10 s).
        kept = userdata._read_json("ai_vision.json", {})
        kept = kept if isinstance(kept, dict) else {}
        keys = [f"{ollama_url(s)}|{m['name']}|{m.get('modified_at') or ''}" for m in found]
        ask = [m for m, k in zip(found, keys) if k not in kept]
        if ask:
            with ThreadPoolExecutor(max_workers=8) as pool:
                seen = dict(zip((m["name"] for m in ask), pool.map(lambda m: can_see(m["name"], s), ask)))
            fresh = {k: seen[m["name"]] for m, k in zip(found, keys)
                     if m["name"] in seen and (ollama_url(s), m["name"]) in _SEES}  # timed-out asks are not kept
            if fresh:
                userdata._write_json("ai_vision.json", {k: v for k, v in {**kept, **fresh}.items() if k in keys})
            kept = {**kept, **{k: seen[m["name"]] for m, k in zip(found, keys) if m["name"] in seen}}
        sees = [bool(kept.get(k)) for k in keys]
        out["models"] = [{**m, "vision": v} for m, v in zip(found, sees)]
        out["ollama"]["ok"] = True
        with _client(5) as c:
            v = c.get(f"{ollama_url(s)}/api/version")
            out["ollama"]["version"] = v.json().get("version") if v.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as exc:
        out["ollama"]["error"] = _ollama_problem(exc, s)
    out["default_model"] = default_model(s, out["models"])
    out["gpu"] = gpu.status()
    ready, why = search_ready(s)
    out["search"] = {"engine": s["ai_search_engine"], "ready": ready, "why": why or None,
                     "brave_key": bool(os.environ.get("BRAVE_API_KEY")), "usage": search_usage(s)}
    return out


def stats() -> dict:
    """Totals per model: questions, tokens in and out, typical speed and time to the first word, ratings."""
    per: dict[str, dict] = defaultdict(lambda: {"questions": 0, "prompt_tokens": 0, "answer_tokens": 0, "speeds": [],
                                                "firsts": [], "up": 0, "down": 0, "searched": 0})
    for a in answers():
        m = per[a["model"]]
        st = a.get("stats") or {}
        m["questions"] += 1
        m["prompt_tokens"] += st.get("prompt_tokens") or 0
        m["answer_tokens"] += st.get("answer_tokens") or 0
        if st.get("tokens_per_s"):
            m["speeds"].append(st["tokens_per_s"])
        if st.get("first_token_s") is not None:
            m["firsts"].append(st["first_token_s"])
        m["up"] += a.get("rating") == 1
        m["down"] += a.get("rating") == -1
        m["searched"] += bool((a.get("web") or {}).get("results"))

    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None

    rows = [{"model": k, "questions": v["questions"], "prompt_tokens": v["prompt_tokens"], "answer_tokens": v["answer_tokens"],
             "tokens_per_s": median(v["speeds"]), "first_token_s": median(v["firsts"]), "thumbs_up": v["up"],
             "thumbs_down": v["down"], "with_web": v["searched"]} for k, v in per.items()]
    by_day: dict[str, int] = defaultdict(int)
    for a in answers():
        by_day[a["created_at"][:10]] += 1
    return {"models": sorted(rows, key=lambda r: -r["questions"]), "questions_by_day": dict(sorted(by_day.items())[-90:]),
            "search": search_usage()}
