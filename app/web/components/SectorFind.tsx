"use client";

// Under the "Find a sector or product" box: the ways of making things, methods still being
// researched and expected inventions whose words match, each linking to its sector stage.

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type SectorFind } from "@/lib/api";

const READY: Record<string, string> = { lab: "lab", pilot: "pilot", demo: "demo plant", early: "first plants" };

export default function SectorFindResults({ q }: { q: string }) {
  const [r, setR] = useState<SectorFind | null>(null);
  const text = q.trim();
  useEffect(() => {
    if (text.length < 3) { setR(null); return; }
    let live = true;
    const t = setTimeout(() => api.sectorFind(text).then((x) => live && setR(x)).catch(() => live && setR(null)), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text]);
  if (!r || !(r.methods.length + r.research.length + r.inventions.length)) return null;
  return (
    <div className="card sx-find small">
      <b>Inside the sectors: “{text}”</b>
      {r.methods.length ? <><h4>Ways of making it</h4><ul>{r.methods.map((m) => (
        <li key={`${m.sector}:${m.name}`}><Link href={`/sectors/${m.sector}?stage=${m.stage}#how`}>{m.sector_name}: {m.name}</Link><em>{m.note || "in use"}</em></li>))}</ul></> : null}
      {r.research.length ? <><h4>Still being researched</h4><ul>{r.research.map((m) => (
        <li key={`${m.sector}:${m.name}`}><Link href={`/sectors/${m.sector}?stage=${m.stage}#how`}>{m.sector_name}: {m.name}</Link><em>{READY[m.ready] ?? m.ready}</em></li>))}</ul></> : null}
      {r.inventions.length ? <><h4>Coming next on Inventions</h4><ul>{r.inventions.map((v) => (
        <li key={v.id}><Link href={`/inventions?tab=next&id=${v.id}`}>{v.name}</Link></li>))}</ul></> : null}
    </div>
  );
}
