"use client";

import { useEffect, useState } from "react";
import { FactorChips, Ladder } from "@/components/religion/ReligionLinks";
import { api, type RelLinks, type RelLinksMeta } from "@/lib/api";

// Relationships page, one pair: the two figures compared across countries (each country's average over the years),
// plain and with income, temperature, region and other ticked factors held level, and within countries over time.
// The same ladder as Religion > Links, for any pair.
export default function FairCompare({ x, y }: { x: string; y: string }) {
  const [meta, setMeta] = useState<RelLinksMeta | null>(null);
  const [account, setAccount] = useState(["income", "temp", "region"]);
  const [d, setD] = useState<RelLinks | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { if (open && !meta) api.religionLinksMeta().then(setMeta).catch(() => setMeta(null)); }, [open, meta]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    setD(null);
    api.relationFair(x, y, account.join(","), 1990, 2023).then((r) => { if (live) { setD(r); setErr(null); } }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [open, x, y, account]);
  return (
    <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="small">Across countries, fairly: how much of the link is left after income, temperature and region</summary>
      {meta && <FactorChips factors={meta.factors} on={account}
        toggle={(f) => setAccount((a) => (a.includes(f) ? a.filter((v) => v !== f) : [...a, f]))} />}
      {err ? <p className="error small">{err}</p> : <Ladder d={d} research={null} />}
    </details>
  );
}
