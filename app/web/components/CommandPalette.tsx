"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FIND_HINT } from "@/components/FindBox";
import FindList, { useFindKeys } from "@/components/FindList";
import { readRecent } from "@/components/Nav";
import { useFind, type Found } from "@/lib/find";

// Ctrl+K (Cmd+K on a Mac), or Search on the phone bar: the menu bar's search from anywhere. Before you type it lists the pages you opened last.
export default function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [recent, setRecent] = useState<Found[]>([]);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      } else if (e.key === "Escape") setOpen(false);
    };
    const show = () => setOpen(true); // the phone bar's Search button
    window.addEventListener("keydown", key);
    window.addEventListener("worldmodel-search", show);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("worldmodel-search", show); };
  }, []);
  useEffect(() => {
    if (!open) return;
    setQ("");
    setRecent(readRecent().map((r) => ({ key: `r:${r.href}`, group: "Recent" as const, label: r.label, detail: "", href: r.href })));
    setTimeout(() => input.current?.focus(), 0);
  }, [open]);
  const { items: found, waiting } = useFind(q, open);
  const items = useMemo(() => (q.trim() ? found : recent), [q, found, recent]);
  const close = useCallback(() => setOpen(false), []);
  const go = useCallback((i: Found) => { setOpen(false); router.push(i.href); }, [router]);
  const { at, setAt, onKeyDown } = useFindKeys(q, items, waiting, go);
  if (!open) return null;
  return (
    <div className="cmdk-back" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="cmdk card" role="dialog" aria-label={FIND_HINT}>
        <input ref={input} type="search" value={q} placeholder={FIND_HINT} aria-label={FIND_HINT} onChange={(e) => setQ(e.target.value)} onKeyDown={onKeyDown} />
        <FindList items={items} at={at} setAt={setAt} go={go} close={close} />
        {q.trim().length >= 2 && !waiting && !items.length && <p className="small muted find-none">Nothing matches.</p>}
        <p className="small muted cmdk-foot">↑ ↓ to move · Enter to open · Esc to close · Ctrl+K any time</p>
      </div>
    </div>
  );
}
