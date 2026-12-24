"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ago, readRecent, type Recent } from "@/lib/recent";
import { useSettings } from "@/lib/settings";

// Your favourites and the pages you opened last: the top of the Mine menu, on the bar and on a phone.
export default function MineLists({ here, onOpen }: { here: string; onOpen?: () => void }) {
  const favs = useSettings().favourites ?? [];
  const [recent, setRecent] = useState<Recent[]>([]);
  useEffect(() => setRecent(readRecent()), []);
  return (
    <>
      <div className="nav-col">
        <div className="nav-col-head">Favourites</div>
        {favs.length ? favs.map((f) => <Link key={f.href} href={f.href} className={here === f.href ? "active" : ""} title={f.href} onClick={onOpen}>★ {f.name}</Link>)
          : <span className="nav-empty">Press ☆ at the top of a page to keep it here</span>}
      </div>
      {recent.length > 0 && (
        <div className="nav-col">
          <div className="nav-col-head">Recent</div>
          {recent.map((r) => <Link key={r.href} href={r.href} title={r.href} onClick={onOpen}>{r.label} <span className="muted small">· {ago(r.at)}</span></Link>)}
        </div>
      )}
    </>
  );
}
