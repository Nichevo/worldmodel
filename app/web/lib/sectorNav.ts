// Sectors viewed lately and sectors pinned to compare, kept in this browser.
const RECENT = "wm.sectorsRecent";
const PINNED = "wm.sectorsPinned";
export type SectorRef = { id: string; name: string };

const read = (k: string): SectorRef[] => {
  try { return JSON.parse(localStorage.getItem(k) ?? "[]"); } catch { return []; }
};
const write = (k: string, v: SectorRef[]) => {
  try { localStorage.setItem(k, JSON.stringify(v)); window.dispatchEvent(new Event("wm-sectors")); } catch { /* storage full or off */ }
};

export const recentSectors = () => read(RECENT);
export function noteSector(s: SectorRef) {
  write(RECENT, [s, ...read(RECENT).filter((x) => x.id !== s.id)].slice(0, 8));
}
export const pinnedSectors = () => read(PINNED);
export const MAX_PINNED = 4;
export function togglePin(s: SectorRef) {
  const now = read(PINNED);
  write(PINNED, now.some((x) => x.id === s.id) ? now.filter((x) => x.id !== s.id) : [...now, s].slice(-MAX_PINNED));
}
