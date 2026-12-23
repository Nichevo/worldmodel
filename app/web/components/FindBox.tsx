"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import FindList, { useFindKeys } from "@/components/FindList";
import { useFind, type Found } from "@/lib/find";

export const FIND_HINT = "Find a page, country or figure";

// The search box in the menu bar (and where an address leads nowhere, `start` being what was asked for).
export default function FindBox({ start = "", autoFocus = false }: { start?: string; autoFocus?: boolean }) {
  const router = useRouter();
  const [q, setQ] = useState(start);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const { items, waiting } = useFind(q, open);
  const close = useCallback(() => { setQ(""); setOpen(false); }, []);
  const go = useCallback((i: Found) => { router.push(i.href); close(); }, [router, close]);
  const { at, setAt, onKeyDown } = useFindKeys(q, items, waiting, go);
  useEffect(() => {
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);
  return (
    <div className="search find-box" ref={box}>
      <input type="search" value={q} placeholder={FIND_HINT} aria-label={FIND_HINT} autoFocus={autoFocus} style={{ width: "100%" }}
        title="Pages and their views, figures, countries and other places. Up and down move, Enter opens the marked line; Ctrl+K opens the same search from anywhere"
        onFocus={() => setOpen(true)}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); else onKeyDown(e); }} />
      {open && q.trim() !== "" && (items.length > 0 || (!waiting && q.trim().length >= 2)) && (
        <div className="results">
          {items.length ? <FindList items={items} at={at} setAt={setAt} go={go} close={close} /> : <p className="small muted find-none">Nothing matches.</p>}
        </div>
      )}
    </div>
  );
}
