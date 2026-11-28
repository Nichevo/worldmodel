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
};

// Type-ahead over entity and indicator names and synonyms (the API's /search).
export default function Search({ placeholder, kinds, onPick, queries }: Props) {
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
        }}
        aria-label={placeholder}
      />
      {open && (hits.length > 0 || asQuery) && (
        <div className="results" role="listbox">
          {asQuery && (
            <button onClick={runQuery} role="option" aria-selected={true} title="Open this on the Query page">
              Run as a query: <b>{q.trim()}</b> <span className="muted small">Query page</span>
            </button>
          )}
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
