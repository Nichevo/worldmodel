// Speed: how long pages and map layers take in this browser, sent to the API for the Speed page
// (Data > Speed; the API side is worldmodel_api/speed.py).
//
// A page "visit" starts when the address (path and tab) changes and ends once no API call has been
// waiting for a moment: its time runs from the start to the last of its data arriving. A map layer
// is timed from being ticked to the map having drawn it. Each is sent in small batches every half
// minute, and what is left as the page closes. Nothing leaves this PC.
//
// The Speed page's sweep opens pages in a hidden frame and reads window.__wmSpeed from it rather
// than having the frame send anything (?speedsweep=1 keeps the frame quiet).

type Visit = { key: string; started: number; lastEnd: number; calls: number; bytes: number; errors: number;
  slowest: { url: string; ms: number } | null; done: boolean };
type LayerTime = { id: string; ms: number; data_ms: number; features: number; ok: boolean };

export type SpeedWindow = {
  pending: number; // API calls waiting for an answer
  lastEnd: number; // when the last one answered (Date.now())
  calls: number;
  layers: Record<string, LayerTime>; // map layers drawn since the page opened
  visit: { key: string; started: number } | null;
};

const IDLE_MS = 1500; // no call waiting for this long: the page is done
const MAX_MS = 180_000; // a page still asking after this long is counted as done
const FLUSH_MS = 30_000;

let visit: Visit | null = null;
let pending = 0;
let off = false; // the API said Settings > Speed > Time calls, pages and layers is off
let quiet = false; // inside a sweep's frame
const outPages: { path: string; ms: number; calls: number; bytes: number; errors: number; slowest: Visit["slowest"] }[] = [];
const outLayers: LayerTime[] = [];
let idleTimer: ReturnType<typeof setTimeout> | null = null;
let flushTimer: ReturnType<typeof setInterval> | null = null;

function win(): SpeedWindow | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { __wmSpeed?: SpeedWindow };
  if (!w.__wmSpeed) w.__wmSpeed = { pending: 0, lastEnd: 0, calls: 0, layers: {}, visit: null };
  return w.__wmSpeed;
}

/** The page as the Speed page names it: its path, plus ?tab= when it has one. */
export function pageKey(): string {
  if (typeof window === "undefined") return "";
  const tab = new URLSearchParams(window.location.search).get("tab");
  return window.location.pathname + (tab ? `?tab=${tab}` : "");
}

function endVisit() {
  if (!visit || visit.done) return;
  visit.done = true;
  const ms = Math.max(0, (visit.calls ? visit.lastEnd : Date.now()) - visit.started);
  if (visit.calls && !quiet && !off) {
    outPages.push({ path: visit.key, ms: Math.round(ms), calls: visit.calls, bytes: visit.bytes, errors: visit.errors, slowest: visit.slowest });
  }
}

/** A new page or tab: the visit before it ends. Called by SpeedWatch on every address change. */
export function startVisit() {
  const key = pageKey();
  if (visit && visit.key === key && !visit.done) return;
  endVisit();
  // The first page: from when the browser began opening it, not from its first call.
  const first = !visit && typeof performance !== "undefined" ? Math.round(performance.timeOrigin) : 0;
  visit = { key, started: first || Date.now(), lastEnd: Date.now(), calls: 0, bytes: 0, errors: 0, slowest: null, done: false };
  const w = win();
  if (w) w.visit = { key, started: visit.started };
  if (!flushTimer && typeof window !== "undefined") {
    quiet = new URLSearchParams(window.location.search).has("speedsweep");
    flushTimer = setInterval(flush, FLUSH_MS);
    window.addEventListener("pagehide", () => { endVisit(); flush(true); });
  }
}

function settle() {
  if (idleTimer) clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (pending === 0 || (visit && Date.now() - visit.started > MAX_MS)) endVisit();
  }, IDLE_MS);
}

/** Wraps one API fetch: counts it toward the page being opened, and keeps the slowest. */
export async function timedFetch(url: string, run: () => Promise<Response>): Promise<Response> {
  if (typeof window === "undefined" || url.includes("/speed/report")) return run();
  // A new address (a tab clicked) starts a new visit; a call after the page settled on the same
  // address (a click, a filter, a new map view) is not part of opening it.
  if (!visit || visit.key !== pageKey()) startVisit();
  const v = visit;
  const t = Date.now();
  pending += 1;
  const w = win();
  if (w) { w.pending = pending; w.calls += 1; }
  let res: Response | null = null;
  try {
    res = await run();
    return res;
  } finally {
    pending = Math.max(0, pending - 1);
    const now = Date.now();
    if (w) { w.pending = pending; w.lastEnd = now; }
    if (v && !v.done) {
      v.calls += 1;
      v.lastEnd = now;
      v.bytes += Number(res?.headers.get("content-length") ?? 0) || 0;
      if (!res || res.status >= 500) v.errors += 1;
      const ms = now - t;
      if (!v.slowest || ms > v.slowest.ms) v.slowest = { url: url.split("?")[0], ms };
    }
    settle();
  }
}

// ------------------------------------------------------------------ map layers
const layerStarts = new Map<string, { t: number; data?: number; features?: number }>();

/** A layer was ticked (or the map opened with it on). */
export function layerStart(id: string) {
  if (!layerStarts.has(id)) layerStarts.set(id, { t: Date.now() });
}

/** Its data arrived (before drawing). */
export function layerData(id: string, features: number) {
  const s = layerStarts.get(id);
  if (s && s.data === undefined) { s.data = Date.now() - s.t; s.features = features; }
}

/** The map has drawn it (or it failed): the time is kept once per ticking. */
export function layerDone(id: string, ok = true) {
  const s = layerStarts.get(id);
  if (!s) return;
  layerStarts.delete(id);
  const row = { id, ms: Date.now() - s.t, data_ms: s.data ?? 0, features: s.features ?? 0, ok };
  const w = win();
  if (w) w.layers[id] = row;
  if (!quiet && !off) outLayers.push(row);
}

/** The layer was turned off before it drew: not counted. */
export function layerDropped(id: string) {
  layerStarts.delete(id);
}

// ------------------------------------------------------------------ sending
function flush(closing = false) {
  if (off || quiet || (!outPages.length && !outLayers.length)) return;
  const body = JSON.stringify({ pages: outPages.splice(0), layers: outLayers.splice(0) });
  if (closing && navigator.sendBeacon) {
    navigator.sendBeacon("/api/v1/speed/report", body);
    return;
  }
  fetch("/api/v1/speed/report", { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true })
    .then((r) => r.json())
    .then((d: { on?: boolean }) => { if (d && d.on === false) off = true; })
    .catch(() => {});
}
