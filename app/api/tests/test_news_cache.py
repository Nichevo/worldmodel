"""news.items() reads and tones items.json once per version of the file (news.py)."""

import json
import os

from worldmodel_api import news


def test_items_toned_once_per_file_version(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "root", lambda: tmp_path)
    p = tmp_path / "items.json"
    p.write_text(json.dumps([{"key": "a", "source": "feeds", "headline": "Ceasefire agreed", "detail": ""}]))
    toned = []
    real = news.word_tone
    monkeypatch.setattr(news, "word_tone", lambda *a: toned.append(1) or real(*a))
    first = news.items()
    assert first[0]["tone"] == "good" and news.items()[0]["tone"] == "good" and len(toned) == 1
    first[0]["tone"] = "changed"  # callers get copies
    assert news.items()[0]["tone"] == "good"
    p.write_text(json.dumps([{"key": "a", "source": "feeds", "headline": "Earthquake kills 30", "detail": ""}]))
    os.utime(p, ns=(p.stat().st_mtime_ns + 10**9,) * 2)
    assert news.items()[0]["tone"] == "bad" and len(toned) == 2
