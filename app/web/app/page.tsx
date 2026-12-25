"use client";

import Flag from "@/components/Flag";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CardGuard } from "@/components/Grid";
import Panel, { effectiveYear, type Activate, type At, type PanelPopup, type Value } from "@/components/Panel";
import PopupCard from "@/components/PopupCard";
import Search from "@/components/Search";
import StarterLayouts from "@/components/StarterLayouts";
import { makeScale, type Scale } from "@/components/WorldMap";
import { api, type Indicator, type SavedLayout } from "@/lib/api";
import { CameraBus } from "@/lib/camera";
import { DIVERGING, seriesVar } from "@/lib/colors";
import { BRIEFING_SEEN } from "@/lib/briefing";
import { logHistory } from "@/lib/history";
import { rememberCameras, rememberQuery, rememberedCameras, rememberedQuery, setRememberMode } from "@/lib/mapMemory";
import { leaveFocus, nextDensity, setDensity, useDensity, type Density } from "@/lib/density";
import { saveSettings, useSettings } from "@/lib/settings";
import { hasMonthLayer, setMapMonth } from "@/lib/mapMonth";
import { setMapYear } from "@/lib/longYear";
import { colIndicators } from "@/lib/tablecols";
import { isSector } from "@/lib/sectorMap";
import {
  LAYOUTS, MAP_LAYERS, MAX_PANELS, MAX_PINS, MAX_SELECTION, NO_INDICATOR, fromQuery, reducer, selectionOf, toQuery,
  type Action, type Group, type Layout, type Panel as PanelState, type Pin, type Workspace,
} from "@/lib/workspace";
import { dayText } from "@/lib/format";

// Grid areas per layout; the panels fill a, b, c ... in order.
const AREAS: Record<Layout, string> = {
  "1": `"a"`,
  "2h": `"a b"`,
  "2v": `"a" "b"`,
  "3": `"a b" "a c"`,
  "3h": `"a b c"`,
  "4": `"a b" "c d"`,
  "5": `"a b c" "a d e"`,
  "6": `"a b c" "d e f"`,
};
// Layouts whose first column divider can be dragged, and whose row divider can.
const HAS_COLS = new Set<Layout>(["2h", "3", "4", "5"]);
const HAS_ROWS = new Set<Layout>(["2v", "3", "4", "5", "6"]);
// Layouts of three columns: the two right of a dragged divider share what is left.
const THREE_COLS = new Set<Layout>(["3h", "5", "6"]);

function ExploreWorkspace() {
  const params = useSearchParams();
  // The first render follows the address only, as the server did (no browser storage there), so
  // the page hydrates cleanly; the remembered map is put back just after (see "Put back" below).
  const [ws, dispatch] = useReducer(reducer, params, fromQuery);
  const [indicators, setIndicators] = useState<Indicator[]>([]);
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [hover, setHover] = useState<{ entity: string; group: Group } | null>(null);
  const [values, setValues] = useState<Record<string, Value[]>>({});
  const cameraBus = useMemo(() => new CameraBus(undefined, rememberCameras), []);
  const settings = useSettings();
  useEffect(() => setRememberMode(settings.map_remember), [settings.map_remember]);
  // The popup open now (one at a time); pinned ones live in the workspace.
  const [open, setOpen] = useState<{ entity: string; panel: string; at: At | null } | null>(null);

  const onValues = useCallback((id: string, v: Value[] | null) => {
    setValues((cur) => {
      if (v === null) {
        if (!(id in cur)) return cur;
        const { [id]: _gone, ...rest } = cur;
        return rest;
      }
      return cur[id] === v ? cur : { ...cur, [id]: v };
    });
  }, []);

  // One colour scale per group and indicator, built from every linked map showing it,
  // so the same colour means the same value across years.
  const scales = useMemo(() => {
    const pools = new Map<string, { ids: string[]; vals: number[]; indicator: string }>();
    for (const p of ws.panels) {
      if (p.view !== "map" || !p.links.scale || !values[p.id]) continue;
      const key = `${p.group}|${p.indicator}`;
      const pool = pools.get(key) ?? { ids: [], vals: [], indicator: p.indicator };
      pool.ids.push(p.id);
      pool.vals.push(...values[p.id].map((v) => v.value));
      pools.set(key, pool);
    }
    const out = new Map<string, Scale>();
    for (const pool of pools.values()) {
      if (pool.ids.length < 2) continue;
      const scale = makeScale(pool.vals, DIVERGING.has(pool.indicator));
      for (const id of pool.ids) out.set(id, scale);
    }
    return out;
  }, [ws.panels, values]);

  useEffect(() => {
    api.indicators()
      .then((list) => setIndicators(list.filter((i) => i.available && !i.breakdowns)))
      .catch((e) => setError(String(e.message || e)));
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(null); };
    window.addEventListener("keydown", esc);
    api.entities().then((list) => setNames(new Map(list.map((e) => [e.entity_id, e.short_name])))).catch(() => {});
    return () => window.removeEventListener("keydown", esc);
  }, []);

  // Panel menus offer the indicators switched on in the Indicators page, plus any a panel already shows.
  const inUse = new Set(ws.panels.flatMap((p) => [p.indicator, ...colIndicators(p.cols)]));
  const menu = useMemo(() => indicators.filter((i) => i.enabled || inUse.has(i.indicator_id)), [indicators, [...inUse].join(",")]);
  const byId = useMemo(() => new Map(indicators.map((i) => [i.indicator_id, i])), [indicators]);
  // Sector figures beyond the one per sector the list carries (another stage, measure or way of
  // showing it, chosen on the sector bar) are described by the API when a panel, column or pin uses them.
  const askedSector = useRef(new Set<string>());
  const sectorIds = [...inUse, ...ws.pins.map((x) => x.indicator ?? ""), ...ws.board.map((b) => b.indicator)]
    .filter((id) => isSector(id) && !byId.has(id) && !askedSector.current.has(id));
  useEffect(() => {
    if (!indicators.length || !sectorIds.length) return;
    sectorIds.forEach((id) => askedSector.current.add(id));
    api.sectorIndicators(sectorIds).then((got) => setIndicators((prev) => {
      const have = new Set(prev.map((i) => i.indicator_id));
      return [...prev, ...got.filter((i) => !have.has(i.indicator_id))];
    })).catch(() => sectorIds.forEach((id) => askedSector.current.delete(id)));
  }, [indicators.length, sectorIds.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  // Click a country: a popup or a selection, as set in Settings.
  const activate = (panel: PanelState): Activate => (entity, how, at) => {
    const popupFirst = settings.click_mode === "popup";
    const wantsPopup = popupFirst ? !how.shift : how.double;
    if (!wantsPopup) return dispatch({ type: "toggleSelect", entity, panel: panel.id });
    setOpen((o) => (o && o.entity === entity && o.panel === panel.id && !how.double ? null : { entity, panel: panel.id, at }));
  };

  // Every indicator the panels show, for the popup tabs.
  const tabs = settings.popup_tabs ? [...new Set(ws.panels.map((p) => p.indicator))].map((id) => byId.get(id)).filter((i): i is Indicator => !!i) : [];
  const popupsFor = (p: PanelState): PanelPopup[] => {
    const panelInd = p.view === "pyramid" ? byId.get("pop_total") : byId.get(p.indicator);
    if (!panelInd) return [];
    const sel = selectionOf(ws, p);
    // A pinned card keeps the dataset it was pinned with (older pins follow the panel).
    const card = (entity: string, pin: Pin | null, at: At | null) => {
      const ind = (pin?.indicator && byId.get(pin.indicator)) || panelInd;
      return (
        <PopupCard entity={entity} indicator={ind} year={effectiveYear(p, ind)} tabs={tabs} pinned={!!pin} selected={sel.includes(entity)}
          onClose={() => (pin ? dispatch({ type: "unpin", entity, panel: p.id, indicator: pin.indicator }) : setOpen(null))}
          onPin={(indicator) => {
            if (pin) return dispatch({ type: "unpin", entity, panel: p.id, indicator: pin.indicator });
            dispatch({ type: "pin", pin: { entity, panel: p.id, indicator, ...(at && "lng" in at ? { lng: at.lng, lat: at.lat } : {}) } });
            setOpen(null);
            logHistory({ kind: "pin", title: `Pinned ${names.get(entity) ?? entity}`, entity, indicator });
          }}
          onSelect={() => dispatch({ type: "toggleSelect", entity, panel: p.id })}
          onBoard={settings.side_panel ? (indicator) => dispatch({ type: "board", item: { entity, indicator }, on: true }) : undefined} />
      );
    };
    const seen = new Map<string, number>();
    const out: PanelPopup[] = ws.pins.filter((x) => x.panel === p.id).map((x) => {
      const at = x.lng !== undefined && x.lat !== undefined ? { lng: x.lng, lat: x.lat } : null;
      // Several pins for one country step down and across, so each card stays in sight.
      const shift = seen.get(x.entity) ?? 0;
      seen.set(x.entity, shift + 1);
      return { key: `pin:${x.entity}:${x.indicator ?? ""}`, entity: x.entity, pinned: true, at, shift, node: card(x.entity, x, at) };
    });
    // The clicked country's popup, unless a pin already shows it with the panel's dataset.
    const shownAlready = (e: string) => ws.pins.some((x) => x.panel === p.id && x.entity === e && (x.indicator ?? panelInd.indicator_id) === panelInd.indicator_id);
    if (open && open.panel === p.id && !shownAlready(open.entity))
      out.push({ key: `open:${open.entity}`, entity: open.entity, pinned: false, at: open.at, shift: seen.get(open.entity) ?? 0, node: card(open.entity, null, open.at) });
    return out;
  };

  // The history log gets each workspace once it has been looked at for a few seconds.
  useEffect(() => {
    if (!indicators.length) return;
    const t = setTimeout(() => {
      const ind = (id: string) => byId.get(id)?.name ?? id;
      const parts = ws.panels.map((p) => `${p.view[0].toUpperCase()}${p.view.slice(1)}: ${p.view === "pyramid" ? "population by age" : ind(p.indicator)}${p.year ? ` ${p.year}` : ""}`);
      const sel = ws.selection.map((id) => names.get(id) ?? id);
      logHistory({ kind: "view", title: parts.join(" · ") + (sel.length ? ` (${sel.join(", ")})` : ""), url: `/?${toQuery(ws)}`,
        indicator: ws.panels[0]?.indicator, entity: ws.selection.length === 1 ? ws.selection[0] : undefined });
    }, 5000);
    return () => clearTimeout(t);
  }, [ws, indicators.length]);

  const density = useMapDensity();
  const compact = density === "compact";
  // Compact on a wide window: the page bar sits in the empty middle of the top menu.
  const wide = useWide(1500);
  const slot = useNavSlot();

  // The opening map (no view in the address) turns on the layers chosen in Settings: CrisisWatch and events by default.
  const [resetKey, setResetKey] = useState(0);
  // Put back: the Map link (no view in the address) opens the map as it was left, if this browser
  // kept it (Settings > Remember the map); a link or bookmark with a view opens that view, with its
  // map positions too when it is the view last seen (browser Back). Runs before the effects below.
  const fresh = useRef(!params.get("p"));
  const putBack = useRef(false);
  useEffect(() => {
    if (putBack.current) return; // once (development runs effects twice; the second would read the address just saved)
    putBack.current = true;
    const kept = rememberedQuery();
    if (!kept) return;
    const restore = !params.get("p");
    if (!restore && kept !== toQuery(fromQuery(params))) return;
    for (const [id, c] of rememberedCameras()) cameraBus.own.set(id, c);
    if (restore) {
      fresh.current = false; // a remembered map keeps its own layers
      dispatch({ type: "load", ws: fromQuery(new URLSearchParams(kept)) });
    }
    setResetKey((k) => k + 1); // new maps, which open where the remembered ones were looking
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!fresh.current || !ws.panels[0]) return;
    dispatch({ type: "panel", id: ws.panels[0].id, patch: { layers: settings.map_open_layers } });
  }, [settings.map_open_layers]); // eslint-disable-line react-hooks/exhaustive-deps
  useStartPage(!params.get("p"));

  // A link from a tour or another page: at=lng,lat,zoom opens the first map there, and show=<layer id>
  // turns that layer on (on a plain map), e.g. /?at=35.35,31.32,14&show=historic_places.
  const atParam = params.get("at");
  const showParam = params.get("show");
  useEffect(() => {
    if (!atParam && !showParam) return;
    const p0 = ws.panels[0];
    if (!p0) return;
    const [lng, lat, zoom] = (atParam ?? "").split(",").map(Number);
    if (Number.isFinite(lng) && Number.isFinite(lat)) {
      const c = { center: [lng, lat] as [number, number], zoom: Number.isFinite(zoom) ? zoom : 10 };
      cameraBus.own.set(p0.id, c);
      cameraBus.last.set(p0.group, c);
    }
    const letter = MAP_LAYERS.find((m) => m.id === showParam)?.letter;
    if (letter) {
      fresh.current = false; // the link's layer, not the opening layers from Settings
      dispatch({ type: "panel", id: p0.id, patch: { view: "map", indicator: NO_INDICATOR, layers: letter } });
    }
    setResetKey((k) => k + 1); // a new map, which opens where the link points
  }, [atParam, showParam]); // eslint-disable-line react-hooks/exhaustive-deps

  // Keep the URL in step without a navigation, so the view can be bookmarked, and remember it
  // for the next time the Map link is used.
  useEffect(() => {
    const q = toQuery(ws);
    if (q !== window.location.search.slice(1)) window.history.replaceState(null, "", `?${q}`);
    rememberQuery(q);
  }, [ws]);

  // Start again: the map as it first opens (the opening layers from Settings, the whole world).
  const startAgain = () => {
    cameraBus.own.clear();
    cameraBus.last.clear();
    rememberCameras(cameraBus.own);
    const ws0 = fromQuery(new URLSearchParams());
    dispatch({ type: "load", ws: { ...ws0, panels: ws0.panels.map((p, i) => (i === 0 ? { ...p, layers: settings.map_open_layers } : p)) } });
    setResetKey((k) => k + 1); // new maps, which open on the whole world
  };

  // A saved layout or map view: the panels, and where the first map looks, the map's month and the
  // alliances shown when the view has them (at=lng,lat,zoom, mo=YYYY-MM, bl=nato,warsaw-pact).
  const loadQuery = (query: string) => {
    const q = new URLSearchParams(query);
    const next = fromQuery(q);
    // at=lng,lat,zoom for the first map, or one per map separated by ";" (an empty one: as linked or as it opens).
    (q.get("at") ?? "").split(";").slice(0, next.panels.length).forEach((part, i) => {
      const [lng, lat, zoom] = part.split(",").map(Number);
      const p = next.panels[i];
      if (!p || !part || !Number.isFinite(lng) || !Number.isFinite(lat)) return;
      const c = { center: [lng, lat] as [number, number], zoom: Number.isFinite(zoom) ? zoom : 2 };
      cameraBus.own.set(p.id, c);
      if (i === 0 || !cameraBus.last.has(p.group)) cameraBus.last.set(p.group, c);
    });
    const mo = q.get("mo");
    if (mo !== null && (mo === "" || /^\d{4}-\d{2}$/.test(mo))) setMapMonth(mo);
    const hy = Number(q.get("hy"));
    if (q.get("hy") && Number.isInteger(hy) && hy >= -3400 && hy <= 2024) setMapYear(hy);
    const bl = q.get("bl");
    if (bl && /^[a-z0-9,_.-]{1,200}$/.test(bl)) saveSettings({ map_blocs: bl }).catch(() => undefined);
    fresh.current = false;
    dispatch({ type: "load", ws: next });
    if (q.get("at")) setResetKey((k) => k + 1); // new maps, which open where the view looks
  };
  // What a saved layout keeps beside the panels: where the first map looks, and the month and alliances
  // when a layer that uses them is on.
  const viewExtras = () => {
    // Where each map looks (the first map's alone when the others follow it).
    const out = new URLSearchParams();
    const at = ws.panels.map((p, i) => {
      const c = cameraBus.own.get(p.id);
      const follows = i > 0 && p.links.camera && ws.panels[0].links.camera && p.group === ws.panels[0].group;
      return c && !follows ? `${c.center[0].toFixed(2)},${c.center[1].toFixed(2)},${c.zoom.toFixed(2)}` : "";
    });
    while (at.length > 1 && !at[at.length - 1]) at.pop();
    if (at.some(Boolean)) out.set("at", at.join(";"));
    if (ws.panels.some((p) => hasMonthLayer(p.layers))) {
      out.set("mo", settings.map_month ?? "");
      out.set("bl", settings.map_blocs ?? "nato");
    }
    return out.toString().replace(/%2C/g, ",").replace(/%3B/g, ";");
  };
  const bar = (
    <>
      {!compact && <h1 className="ws-title">World map</h1>}
      {compact ? (
        <LayoutsMenu ws={ws} onLoad={loadQuery} onStartAgain={startAgain} extras={viewExtras}
          picker={<LayoutPicker layout={ws.layout} onPick={(layout) => dispatch({ type: "layout", layout })} />} />
      ) : (
        <>
          <LayoutPicker layout={ws.layout} onPick={(layout) => dispatch({ type: "layout", layout })} />
          <LayoutsMenu ws={ws} onLoad={loadQuery} onStartAgain={startAgain} extras={viewExtras} />
        </>
      )}
      <SelectionBar ws={ws} names={names} dispatch={dispatch} narrow={compact} />
      {settings.side_panel && (
        <button className={`small side-toggle${ws.side ? " on" : ""}`} aria-pressed={ws.side} onClick={() => dispatch({ type: "side", on: !ws.side })}
          title="Cards kept beside the panels; send one from any popup">
          Pinboard{ws.board.length ? ` (${ws.board.length})` : ""}
        </button>
      )}
    </>
  );

  return (
    <div className="workspace-page">
      {compact && wide && slot ? createPortal(<div className="controls ws-bar in-nav">{bar}</div>, slot) : <div className="controls ws-bar">{bar}</div>}
      {error && <p className="error">{error}</p>}
      {ws.pins.length >= MAX_PINS && open && <p className="caption">Up to {MAX_PINS} popups stay pinned; pinning another unpins the oldest.</p>}
      <div className={`ws-row${settings.side_panel && ws.side ? " with-side" : ""}`}>
      <Grid ws={ws} dispatch={dispatch}>
        {(ws.maximised ? ws.panels.filter((p) => p.id === ws.maximised) : ws.panels).map((p, i) => (
          <CardGuard key={`${p.id}.${resetKey}`} style={{ gridArea: ws.maximised ? "a" : "abcdef"[i] }}>
            <Panel
              panel={p}
              indicators={menu}
              names={names}
              dispatch={dispatch}
              canDuplicate={ws.panels.length < MAX_PANELS}
              canClose={ws.panels.length > 1}
              maximised={ws.maximised === p.id}
              style={{ gridArea: ws.maximised ? "a" : "abcdef"[i] }}
              selection={selectionOf(ws, p)}
              hovered={p.links.hover && hover?.group === p.group ? hover.entity : null}
              onHover={(entity) => {
                if (!p.links.hover) return;
                setHover((h) => (entity === null ? (h?.group === p.group ? null : h) : { entity, group: p.group }));
              }}
              scale={scales.get(p.id)}
              onValues={onValues}
              cameraBus={cameraBus}
              clickMode={settings.click_mode}
              onActivate={activate(p)}
              popups={popupsFor(p)}
              sparkline={settings.hover_sparkline}
              win={ws.win}
              onWin={(win) => dispatch({ type: "win", win })}
            />
          </CardGuard>
        ))}
      </Grid>
      {settings.side_panel && ws.side && <Pinboard ws={ws} byId={byId} dispatch={dispatch} />}
      </div>
    </div>
  );
}

// The side panel: cards sent from popups, kept with the layout (and in the URL).
function Pinboard({ ws, byId, dispatch }: { ws: Workspace; byId: Map<string, Indicator>; dispatch: (a: Action) => void }) {
  return (
    <aside className="pinboard" aria-label="Pinboard">
      <div className="pinboard-head">
        <b>Pinboard</b>
        <span className="spacer" />
        {ws.board.length > 0 && <button className="small link" onClick={() => dispatch({ type: "clearBoard" })}>Clear</button>}
        <button className="x close-x" title="Hide the pinboard" aria-label="Hide the pinboard" onClick={() => dispatch({ type: "side", on: false })}>×</button>
      </div>
      {ws.board.length === 0 && (
        <p className="caption">Open a country&apos;s popup and press &quot;To side panel&quot; to keep its card here. Cards are saved with the layout.</p>
      )}
      {ws.board.map((b) => {
        const ind = byId.get(b.indicator);
        if (!ind) return null;
        return (
          <PopupCard key={`${b.entity}:${b.indicator}`} variant="board" entity={b.entity} indicator={ind} year={null}
            onClose={() => dispatch({ type: "board", item: b, on: false })} />
        );
      })}
    </aside>
  );
}

// In Focus the size switch sits over the panels, where the top menu keeps it: a panel caption it would
// cover stops short of it, starts after it where too little would be left before it, or goes under it on a phone.
function clearOfSwitch(grid: HTMLElement) {
  const at = document.body.classList.contains("map-focus") ? document.querySelector("nav .density")?.getBoundingClientRect() : undefined;
  grid.querySelectorAll<HTMLElement>(".panel-caption").forEach((cap) => {
    const r = cap.getBoundingClientRect();
    const covered = at && r.width > 0 && r.top < at.bottom && r.bottom > at.top && r.left < at.right && r.right > at.left;
    const zoom = r.width / (cap.offsetWidth || 1) || 1; // text size setting
    const before = covered ? (at.left - r.left) / zoom : 0;
    const after = covered ? (r.right - at.right) / zoom : 0;
    const under = covered && Math.max(before, after) < 200; // a phone: the caption goes on the next line
    const later = covered && !under && before < 240 && before < after;
    cap.style.paddingTop = under ? `${(at.bottom - r.top) / zoom + 6}px` : "";
    cap.style.paddingLeft = later ? `${(at.right - r.left) / zoom + 8}px` : "";
    cap.style.paddingRight = covered && !under && !later ? `${(r.right - at.left) / zoom + 8}px` : "";
  });
}

function Grid({ ws, dispatch, children }: { ws: Workspace; dispatch: (a: { type: "split"; split: [number, number] }) => void; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const layout = ws.maximised ? "1" : ws.layout;
  const [c, r] = ws.split;
  const cols = layout === "5" ? `${c}fr ${(1 - c) / 2}fr ${(1 - c) / 2}fr`
    : THREE_COLS.has(layout) ? "repeat(3, minmax(0, 1fr))" : HAS_COLS.has(layout) ? `${c}fr ${1 - c}fr` : "1fr";
  const rows = HAS_ROWS.has(layout) ? `${r}fr ${1 - r}fr` : "1fr";
  // The panels fill the window below whatever is above them (the menu, notices, the page bar),
  // measured again when any of those change size or a notice comes or goes.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => {
      (el.parentElement ?? el).style.setProperty("--ws-top", `${Math.max(0, Math.round(el.getBoundingClientRect().top + window.scrollY))}px`);
      clearOfSwitch(el);
    };
    measure();
    const ro = new ResizeObserver(measure);
    document.querySelectorAll("body > nav, .ws-bar").forEach((n) => ro.observe(n));
    const mo = new MutationObserver(measure);
    mo.observe(document.body, { childList: true, subtree: false, attributes: true, attributeFilter: ["class"] });
    window.addEventListener("resize", measure);
    return () => { ro.disconnect(); mo.disconnect(); window.removeEventListener("resize", measure); };
  }, []);

  useLayoutEffect(() => { if (box.current) clearOfSwitch(box.current); }); // panels added, moved or resized

  // Dragging a divider moves the split; kept between 20% and 80% so no panel vanishes.
  const drag = (axis: 0 | 1) => (e: React.PointerEvent) => {
    e.preventDefault();
    const rect = box.current!.getBoundingClientRect();
    const move = (ev: PointerEvent) => {
      const f = axis === 0 ? (ev.clientX - rect.left) / rect.width : (ev.clientY - rect.top) / rect.height;
      const next: [number, number] = [...ws.split];
      next[axis] = Math.min(0.8, Math.max(0.2, Math.round(f * 100) / 100));
      dispatch({ type: "split", split: next });
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  return (
    <div ref={box} className="ws-grid" style={{ gridTemplateAreas: AREAS[layout], gridTemplateColumns: cols, gridTemplateRows: rows }}>
      {children}
      {HAS_COLS.has(layout) && (
        <div className="divider col" style={{ left: `calc(${c * 100}% - 6px)` }} onPointerDown={drag(0)}
          role="separator" aria-orientation="vertical" aria-label="Resize columns" />
      )}
      {HAS_ROWS.has(layout) && (
        <div className="divider row" onPointerDown={drag(1)} role="separator" aria-orientation="horizontal" aria-label="Resize rows"
          style={{ top: `calc(${r * 100}% - 6px)`, left: layout === "3" || layout === "5" ? `calc(${c * 100}% + 6px)` : 0 }} />
      )}
    </div>
  );
}

function LayoutIcon({ layout }: { layout: Layout }) {
  const cells: Record<Layout, [number, number, number, number][]> = {
    "1": [[0, 0, 16, 12]],
    "2h": [[0, 0, 7.5, 12], [8.5, 0, 7.5, 12]],
    "2v": [[0, 0, 16, 5.5], [0, 6.5, 16, 5.5]],
    "3": [[0, 0, 7.5, 12], [8.5, 0, 7.5, 5.5], [8.5, 6.5, 7.5, 5.5]],
    "3h": [[0, 0, 4.7, 12], [5.65, 0, 4.7, 12], [11.3, 0, 4.7, 12]],
    "4": [[0, 0, 7.5, 5.5], [8.5, 0, 7.5, 5.5], [0, 6.5, 7.5, 5.5], [8.5, 6.5, 7.5, 5.5]],
    "5": [[0, 0, 7, 12], [8, 0, 3.5, 5.5], [12.5, 0, 3.5, 5.5], [8, 6.5, 3.5, 5.5], [12.5, 6.5, 3.5, 5.5]],
    "6": [[0, 0, 4.7, 5.5], [5.65, 0, 4.7, 5.5], [11.3, 0, 4.7, 5.5], [0, 6.5, 4.7, 5.5], [5.65, 6.5, 4.7, 5.5], [11.3, 6.5, 4.7, 5.5]],
  };
  return (
    <svg width="16" height="12" viewBox="0 0 16 12" aria-hidden="true">
      {cells[layout].map(([x, y, w, h], i) => <rect key={i} x={x} y={y} width={w} height={h} rx="1" fill="currentColor" />)}
    </svg>
  );
}

function LayoutPicker({ layout, onPick }: { layout: Layout; onPick: (l: Layout) => void }) {
  return (
    <div className="seg" role="group" aria-label="Layout">
      {LAYOUTS.map((l) => (
        <button key={l.id} className={l.id === layout ? "on" : ""} aria-pressed={l.id === layout} title={l.label} aria-label={l.label}
          onClick={() => onPick(l.id)}>
          <LayoutIcon layout={l.id} />
        </button>
      ))}
    </div>
  );
}

function SelectionBar({ ws, names, dispatch, narrow = false }: { ws: Workspace; names: Map<string, string>; dispatch: (a: import("@/lib/workspace").Action) => void; narrow?: boolean }) {
  const full = ws.selection.length >= MAX_SELECTION;
  const compare = useMemo(() => `/compare?ids=${ws.selection.join(",")}&indicator=${ws.panels.find((p) => p.indicator !== NO_INDICATOR)?.indicator ?? "tfr"}`, [ws]);
  return (
    <div className="selection">
      {ws.selection.map((id, i) => (
        <span className="chip" key={id}>
          <span className="swatch" style={{ background: seriesVar(i) }} />
          <Link href={`/entity/${id}`}><Flag id={id} size={12} />{names.get(id) ?? id}</Link>
          <button aria-label={`Remove ${names.get(id) ?? id}`} onClick={() => dispatch({ type: "toggleSelect", entity: id })}>×</button>
        </span>
      ))}
      <div style={{ width: narrow ? 190 : 220 }}>
        <Search
          placeholder={full ? `Up to ${MAX_SELECTION} selected` : narrow ? "Select a country, region…" : "Select a country, region or bloc"}
          kinds={["entity"]}
          onPick={(h) => !ws.selection.includes(h.id) && dispatch({ type: "toggleSelect", entity: h.id })}
        />
      </div>
      {ws.selection.length > 0 && (
        <>
          <Link href={compare} className="small">Compare these</Link>
          <button className="small" onClick={() => dispatch({ type: "select", selection: [] })}>Clear</button>
        </>
      )}
    </div>
  );
}

export default function ExplorePage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <ExploreWorkspace />
    </Suspense>
  );
}

// Save the whole workspace under a name, and load saved ones or a starter.
// Saved layouts are kept by the API in a user folder beside the data.
function LayoutsMenu({ ws, onLoad, onStartAgain, picker, extras }: { ws: Workspace; onLoad: (query: string) => void; onStartAgain: () => void; picker?: React.ReactNode; extras?: () => string }) {
  const box = useRef<HTMLDetailsElement>(null);
  const [saved, setSaved] = useState<SavedLayout[]>([]);
  const [name, setName] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = () => api.layouts().then(setSaved).catch((e) => setMsg(String(e.message || e)));

  useEffect(() => {
    refresh();
    const close = (e: MouseEvent) => {
      if (box.current?.open && !box.current.contains(e.target as Node)) box.current.open = false;
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const n = name.trim();
    if (!n) return;
    if (saved.some((l) => l.name === n) && !window.confirm(`Replace the saved layout "${n}"?`)) return;
    try {
      const more = extras?.() ?? "";
      await api.saveLayout(n, more ? `${toQuery(ws)}&${more}` : toQuery(ws));
      setName("");
      setMsg(`Saved "${n}".`);
      refresh();
    } catch (err) {
      setMsg(String((err as Error).message || err));
    }
  };
  const remove = async (n: string) => {
    if (!window.confirm(`Delete the saved layout "${n}"?`)) return;
    await api.deleteLayout(n).catch((err) => setMsg(String(err.message || err)));
    refresh();
  };
  const load = (query: string) => {
    onLoad(query);
    if (box.current) box.current.open = false;
  };

  return (
    <details className="links layouts" ref={box}>
      {picker ? (
        <summary title="The panels' shape, and your saved layouts"><LayoutIcon layout={ws.layout} /> Layout</summary>
      ) : <summary>Layouts</summary>}
      <div className="links-menu">
        {picker && (<><div className="menu-head">Shape</div><div className="layout-shapes">{picker}</div></>)}
        <form onSubmit={save} className="row">
          <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="Name this layout" maxLength={60}
            aria-label="Layout name" />
          <button type="submit" disabled={!name.trim()}>Save</button>
        </form>
        {msg && <p className="caption">{msg}</p>}
        <div className="menu-head">Saved</div>
        {saved.length === 0 && <p className="caption">Nothing saved yet.</p>}
        {saved.map((l) => (
          <div className="row layout-row" key={l.name}>
            <button className="link" onClick={() => load(l.query)} title={`Saved ${dayText(l.saved_at)}`}>{l.name}</button>
            <button className="x" aria-label={`Delete ${l.name}`} onClick={() => remove(l.name)}>×</button>
          </div>
        ))}
        <p className="caption">Saving keeps where each map looks, its background and hexagons, and the month and alliances when those layers are on.</p>
        <div className="menu-head">Starters</div>
        <button className="link" onClick={() => { onStartAgain(); if (box.current) box.current.open = false; }}
          title="The map as it first opens: the opening layers from Settings, the whole world in view">Start again (fresh map)</button>
        <StarterLayouts onLoad={load} />
      </div>
    </details>
  );
}

// The app opens on the Briefing (Settings > Briefing): every time, or once after each refresh
// (a warehouse the Briefing has not shown yet). Only the first page of a visit is sent there,
// so the Map link always opens the map.
const STARTED = "wm.started";
function useStartPage(fresh: boolean) {
  const router = useRouter();
  useEffect(() => {
    if (!fresh) return;
    try {
      if (window.sessionStorage.getItem(STARTED)) return;
      window.sessionStorage.setItem(STARTED, "1");
    } catch { return; }
    let live = true;
    api.settings().then(async ({ settings: s }) => {
      if (!live || s.start_page === "map") return;
      if (s.start_page === "briefing") return router.replace("/briefing");
      if (s.start_page === "board") return router.replace(s.start_board ? `/boards?b=${s.start_board}` : "/boards");
      const m = await api.meta();
      const build = String(m.warehouse ?? "").replace(/\.duckdb$/, "");
      let seen: string | null = null;
      try { seen = window.localStorage.getItem(BRIEFING_SEEN); } catch { /* storage blocked */ }
      if (live && build && build !== seen) router.replace("/briefing");
    }).catch(() => undefined);
    return () => { live = false; };
  }, [fresh, router]);
}

// The toolbars' size (Full, Compact, Focus), remembered in this browser (lib/density). F steps
// through the three (not while typing in a box), Esc leaves Focus. The classes live on <body>
// only while the map page is open, so other pages keep their menu.
function useMapDensity(): Density {
  const density = useDensity();
  useEffect(() => {
    document.body.classList.toggle("map-focus", density === "focus");
    document.body.classList.toggle("map-compact", density === "compact");
    return () => document.body.classList.remove("map-focus", "map-compact");
  }, [density]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) return;
      const now = document.body.classList.contains("map-focus") ? "focus" : document.body.classList.contains("map-compact") ? "compact" : "full";
      if (e.key === "f" || e.key === "F") { e.preventDefault(); setDensity(nextDensity(now)); }
      else if (e.key === "Escape" && now === "focus") leaveFocus();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  return density;
}

// True while the window is at least this wide.
function useWide(px: number): boolean {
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

// The place in the top menu (components/Nav) the map page can put its bar into.
function useNavSlot(): HTMLElement | null {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useEffect(() => { setSlot(document.getElementById("nav-page-slot")); }, []);
  return slot;
}
