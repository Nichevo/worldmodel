// The last live answer of the ships and planes layers, kept in this browser (IndexedDB), so the map
// can draw them at once, faded as "last known", while the server asks aisstream.io / OpenSky /
// adsb.lol for new positions. Everything here may fail (private window, storage cleared or
// blocked): then the map simply starts empty as before.

// How old a kept copy may be and still be drawn (ships move slowly, planes do not).
export const LIVE_CACHE_MAX_AGE_MS: Record<string, number> = {
  live_ships: 6 * 3600_000,
  live_planes: 20 * 60_000,
  live_military: 20 * 60_000,
};
const MAX_FEATURES = 8000; // what is kept per layer (a whole-world view of planes can be more)
const SAVE_EVERY_MS = 60_000;

type Kept = { at: number; features: GeoJSON.Feature[] };
const DB = "worldmodel-live";
const STORE = "last";
let dbp: Promise<IDBDatabase> | null = null;
const savedAt: Record<string, number> = {};

function open(): Promise<IDBDatabase> {
  if (!dbp) {
    dbp = new Promise<IDBDatabase>((resolve, reject) => {
      try {
        const req = indexedDB.open(DB, 1);
        req.onupgradeneeded = () => { req.result.createObjectStore(STORE); };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
        req.onblocked = () => reject(new Error("blocked"));
      } catch (e) { reject(e); }
    });
    dbp.catch(() => { dbp = null; });
  }
  return dbp;
}

/** The kept features of a live layer, if young enough, each marked stale (with when it was kept). */
export async function readLast(id: string): Promise<{ at: number; features: GeoJSON.Feature[] } | null> {
  const most = LIVE_CACHE_MAX_AGE_MS[id];
  if (!most) return null;
  try {
    const db = await open();
    const got = await new Promise<Kept | undefined>((resolve, reject) => {
      const req = db.transaction(STORE, "readonly").objectStore(STORE).get(id);
      req.onsuccess = () => resolve(req.result as Kept | undefined);
      req.onerror = () => reject(req.error);
    });
    if (!got || !Array.isArray(got.features) || Date.now() - got.at > most) return null;
    return { at: got.at, features: got.features.map((f) => ({ ...f, properties: { ...f.properties, stale: true, stale_at: got.at } })) };
  } catch {
    return null;
  }
}

/** Keep a fresh live answer (at most once a minute per layer; stale and saved-only answers are not kept). */
export function saveLast(id: string, fc: GeoJSON.FeatureCollection): void {
  if (!LIVE_CACHE_MAX_AGE_MS[id] || Date.now() - (savedAt[id] ?? 0) < SAVE_EVERY_MS) return;
  const features = fc.features.filter((f) => !(f.properties as { stale?: boolean } | null)?.stale).slice(0, MAX_FEATURES);
  if (!features.length) return;
  savedAt[id] = Date.now();
  open().then((db) => {
    db.transaction(STORE, "readwrite").objectStore(STORE).put({ at: Date.now(), features } satisfies Kept, id);
  }).catch(() => {});
}

/** A live answer still on its way in (`updating`): the kept positions of things it does not have yet, added faded. */
export function withLast(fc: GeoJSON.FeatureCollection, last: GeoJSON.Feature[] | null): GeoJSON.FeatureCollection {
  if (!last?.length) return fc;
  const have = new Set(fc.features.map((f) => (f.properties as { id?: unknown } | null)?.id));
  const extra = last.filter((f) => !have.has((f.properties as { id?: unknown } | null)?.id));
  return extra.length ? { ...fc, features: [...fc.features, ...extra] } : fc;
}
