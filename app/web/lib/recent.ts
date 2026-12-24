// The last pages opened, kept in this browser: Mine > Recent, and the search box before you type.
const KEY = "worldmodel-recent-pages";
export type Recent = { href: string; label: string; at: number };

export function readRecent(): Recent[] {
  try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch { return []; }
}

export function noteRecent(href: string, label: string) {
  const list = [{ href, label, at: Date.now() }, ...readRecent().filter((r) => r.href !== href)].slice(0, 8);
  try { localStorage.setItem(KEY, JSON.stringify(list)); } catch { /* private window */ }
}

export const ago = (t: number) => {
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 24 * 60 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};
