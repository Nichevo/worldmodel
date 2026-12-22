"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Flag from "@/components/Flag";
import { api, type SearchHit } from "@/lib/api";
import { looksLikeQuery } from "@/lib/query";

type Props = {
  placeholder: string;
  kinds?: ("entity" | "indicator")[];
  onPick: (hit: SearchHit) => void;
  queries?: boolean; // offer "Run as a query" when the words look like a question (the nav box)
  jumps?: { label: string; detail: string; href: string }[]; // pages and page views to offer too (the nav box)
};

// Type-ahead over entity and indicator names and synonyms (the API's /search).
export default function Search({ placeholder, kinds, onPick, queries, jumps }: Props) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (q.trim().length < 2) {
      setHits([]);
      return;
    }
    const t = setTimeout(() => {
      api.search(q.trim())
        .then((r) => setHits(kinds ? r.filter((h) => kinds.includes(h.kind)) : r))
        .catch(() => setHits([]));
    }, 150);
    return () => clearTimeout(t);
  }, [q, kinds]);

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const asQuery = !!queries && looksLikeQuery(q);
  // Pages and views whose name has a word starting with what you typed (3 letters or more), best first.
  const want = q.trim().toLowerCase();
  const pages = jumps && want.length >= 3 ? jumps.map((j) => {
    const t = j.label.toLowerCase();
    const sc = t.startsWith(want) ? 3 : t.split(/[\s(,/-]+/).some((w) => w.startsWith(want)) ? 2 : t.includes(want) ? 1 : 0;
    return [j, sc] as const;
  }).filter(([, sc]) => sc > 0).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([j]) => j) : [];
  const goPage = (href: string) => { router.push(href); setQ(""); setOpen(false); };
  const runQuery = () => {
    router.push(`/query?t=${encodeURIComponent(q.trim())}`);
    setQ("");
    setOpen(false);
  };

  const pick = (h: SearchHit) => {
    onPick(h);
    setQ("");
    setOpen(false);
  };

  return (
    <div className="search" ref={box}>
      <input
        type="search"
        value={q}
        placeholder={placeholder}
        style={{ width: "100%" }}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && asQuery) runQuery();
          else if (e.key === "Enter" && hits[0]) pick(hits[0]);
          else if (e.key === "Enter" && pages[0]) goPage(pages[0].href);
        }}
        aria-label={placeholder}
      />
      {open && (hits.length > 0 || asQuery || pages.length > 0) && (
        <div className="results" role="listbox">
          {asQuery && (
            <button onClick={runQuery} role="option" aria-selected={true} title="Open this on the Query page">
              Run as a query: <b>{q.trim()}</b> <span className="muted small">Query page</span>
            </button>
          )}
          {pages.map((j) => (
            <button key={`page:${j.href}`} onClick={() => goPage(j.href)} role="option" aria-selected={false} title={j.href}>
              {j.label} <span className="muted small">{j.detail}</span>
            </button>
          ))}
          {hits.map((h) => (
            <button key={`${h.kind}:${h.id}`} onClick={() => pick(h)} role="option" aria-selected={false}>
              {h.kind === "entity" && <Flag id={h.id} />} {h.name} <span className="muted small">{h.detail.replace("_", " ")}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
