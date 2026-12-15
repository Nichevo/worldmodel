"use client";
// Page width: sets data-width on <html> for the page you are on (WidthHost, once in the layout),
// and the small width button in the top bar that keeps a width for this page (WidthButton).
// W steps through Narrow, Wide and Whole window for this page.
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "@/lib/ai";
import { nextWidth, pageKey, READING, WIDTH_STORE, WIDTHS, widthFor, type PageWidth } from "@/lib/pagewidth";
import { DEFAULT_SETTINGS, readSettings, saveSettings, useSettings, useViewOnly } from "@/lib/settings";

// Pages that always use the whole window in their own way (the map workspace).
const OWN_LAYOUT = new Set(["home"]);

function setFor(key: string, w: PageWidth | null) {
  const s = readSettings();
  const all = { ...(s.page_widths ?? {}) };
  if (w === null) delete all[key]; else all[key] = w;
  // A choice equal to what the page would get anyway is not kept.
  if (w !== null && widthFor({ page_width: s.page_width, page_widths: {} }, key) === w) delete all[key];
  return saveSettings({ page_widths: all });
}

const label = (w: PageWidth) => WIDTHS.find((x) => x.id === w)?.label ?? w;

export function WidthHost() {
  const path = usePathname();
  const s = useSettings();
  const viewOnly = useViewOnly();
  const key = pageKey(path);
  useEffect(() => {
    if (s === DEFAULT_SETTINGS) return; // not loaded yet: the copy kept in the browser already set it
    document.documentElement.dataset.width = widthFor(s, key);
    try { localStorage.setItem(WIDTH_STORE, JSON.stringify({ d: s.page_width ?? "wide", p: s.page_widths ?? {} })); } catch { /* private mode */ }
  }, [s, key]);
  const keyRef = useRef(key);
  keyRef.current = key;
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.key !== "w" && e.key !== "W") return;
      if (e.ctrlKey || e.metaKey || e.altKey || (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) return;
      if (OWN_LAYOUT.has(keyRef.current) || viewOnly || window.innerWidth < 1300) return;
      e.preventDefault();
      const w = nextWidth(widthFor(readSettings(), keyRef.current));
      setFor(keyRef.current, w).catch(() => {});
      toast(`This page: ${label(w)}`);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [viewOnly]);
  return null;
}

export function WidthButton({ path }: { path: string }) {
  const s = useSettings();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLSpanElement>(null);
  const key = pageKey(path);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (OWN_LAYOUT.has(key)) return null;
  const now = widthFor(s, key);
  const own = !!s.page_widths?.[key];
  const usual = READING.has(key) ? "narrow" : (s.page_width ?? "wide");
  return (
    <span className="width-wrap" ref={box}>
      <button className={`width-btn${own ? " own" : ""}`} aria-expanded={open} aria-label="Page width" onClick={() => setOpen(!open)}
        title={`Page width: ${label(now)}${own ? " (kept for this page)" : ""}. W steps through them.`}>
        <span aria-hidden="true">↔</span>
      </button>
      {open && (
        <div className="width-pop" role="dialog" aria-label="Page width">
          <b>Width of this page</b>
          <div className="seg" role="group" aria-label="Page width">
            {WIDTHS.map((w) => (
              <button key={w.id} className={now === w.id ? "on" : ""} aria-pressed={now === w.id} title={w.hint}
                onClick={() => setFor(key, w.id).catch(() => {})}>{w.label}</button>
            ))}
          </div>
          <span className="small ink-2">
            {own ? <>Kept for this page. <button className="link-btn" onClick={() => setFor(key, null).catch(() => {})}>Use my default here ({label(usual)})</button></>
              : READING.has(key) ? "A reading page: narrow unless you pick a width here." : "Your default, from Settings > Look and feel > Page width."}
          </span>
          <span className="small ink-2">Press W on any page to step through them.</span>
        </div>
      )}
    </span>
  );
}
