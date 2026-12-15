"use client";

// The starter layouts in the map page's Layouts menu: a Find box, then the groups (lib/starters). On a narrow
// window one group is open at a time (the last one opened is remembered in this browser); on a wide one every
// group shows, side by side. A layout whose layers are switched off, or which needs a free key that is not set,
// says so beside its name; it still opens, and the layer says what is missing.

import { useEffect, useMemo, useState } from "react";
import { api, type Settings } from "@/lib/api";
import { mapLayers, type MapLayerInfo } from "@/lib/layers";
import { useSettings } from "@/lib/settings";
import { STARTER_GROUPS, STARTERS, starterLetters, type Starter, type StarterGroup } from "@/lib/starters";
import { MAP_LAYERS } from "@/lib/workspace";
import { layerStatus } from "@/components/LayersPanel";

const OPEN_KEY = "worldmodel-starter-group";

function useWideWindow(px: number): boolean {
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const q = window.matchMedia(`(min-width: ${px}px)`);
    const on = () => setWide(q.matches);
    on();
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, [px]);
  return wide;
}

// What a starter is missing: layers switched off in Settings, keys not set.
function needsOf(st: Starter, s: Settings, have: Map<string, MapLayerInfo> | null, keysSet: Set<string> | null): string[] {
  const out: string[] = [];
  for (const c of starterLetters(st.query)) {
    const m = MAP_LAYERS.find((x) => x.letter === c);
    if (!m) continue;
    const got = layerStatus(m, s, have);
    if (!got.ok && got.why) out.push(`${m.label}: ${got.why}`);
  }
  for (const k of st.keys ?? []) if (keysSet && !keysSet.has(k)) out.push(`The free key ${k} is not set (Data status > Keys)`);
  return out;
}

// The tag's word: what to do first (a key to add, a switch in Settings, or a refresh to load a layer).
const needsWord = (needs: string[]) => needs.some((n) => n.includes("free key")) ? "needs key"
  : needs.some((n) => /switched off|off in settings/i.test(n)) ? "partly off" : "needs refresh";

export default function StarterLayouts({ onLoad, wideFrom = 1100 }: { onLoad: (query: string) => void; wideFrom?: number }) {
  const s = useSettings();
  const wide = useWideWindow(wideFrom);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<StarterGroup | null>(null);
  const [have, setHave] = useState<Map<string, MapLayerInfo> | null>(null);
  const [keysSet, setKeysSet] = useState<Set<string> | null>(null);
  useEffect(() => {
    try { setOpen((window.localStorage.getItem(OPEN_KEY) as StarterGroup | null) || null); } catch { /* storage blocked */ }
    mapLayers().then((l) => setHave(new Map(l.map((x) => [x.layer_id, x])))).catch(() => setHave(null));
    api.keys().then((ks) => setKeysSet(new Set(ks.flatMap((k) => k.env.filter((e) => e.set).map((e) => e.name))))).catch(() => setKeysSet(null));
  }, []);
  const pick = (g: StarterGroup) => {
    const next = open === g ? null : g;
    setOpen(next);
    try { if (next) window.localStorage.setItem(OPEN_KEY, next); else window.localStorage.removeItem(OPEN_KEY); } catch { /* storage blocked */ }
  };
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const groups = useMemo(() => STARTER_GROUPS.map((g) => ({
    ...g, items: STARTERS.filter((st) => st.groups.includes(g.id)
      && words.every((w) => `${st.name} ${st.hint} ${g.label}`.toLowerCase().includes(w))),
  })).filter((g) => g.items.length), [words.join(" ")]); // eslint-disable-line react-hooks/exhaustive-deps
  const found = new Set(groups.flatMap((g) => g.items.map((i) => i.name))).size;
  const all = wide || words.length > 0; // every group open: wide window, or while finding

  const item = (st: Starter) => {
    const needs = needsOf(st, s, have, keysSet);
    return (
      <div className="starter" key={st.name}>
        <button type="button" className="link" onClick={() => onLoad(st.query)} title={st.hint}>{st.name}</button>
        <small className="muted">
          {st.maps === 1 ? "1 map" : `${st.maps} panels`}{st.style ? ` · ${st.style}` : ""}
          {needs.length > 0 && <span className="starter-needs" title={needs.join("\n")}>{needsWord(needs)}</span>}
        </small>
        {!wide && <span className="starter-hint">{st.hint}</span>}
      </div>
    );
  };

  return (
    <div className={`starters${wide ? " wide" : ""}`}>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Find a layout (${STARTERS.length} of them)`}
        aria-label="Find a starter layout" className="starter-find" />
      {words.length > 0 && <p className="caption">{found ? `${found} layout${found === 1 ? "" : "s"} in ${groups.length} group${groups.length === 1 ? "" : "s"}` : "No layout matches."}</p>}
      <div className={all ? "starter-cols" : "starter-list"}>
        {groups.map((g) => (
          <div className="starter-group" key={g.id}>
            {all ? <div className="starter-head">{g.label}</div> : (
              <button type="button" className={`starter-fold${open === g.id ? " on" : ""}`} aria-expanded={open === g.id} onClick={() => pick(g.id)}>
                <span>{g.label}</span><span className="muted">{g.items.length} {open === g.id ? "▾" : "▸"}</span>
              </button>)}
            {(all || open === g.id) && <div className="starter-items">{g.items.map(item)}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}
