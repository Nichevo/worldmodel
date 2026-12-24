// How wide a page may spread on a big screen: Settings > Look and feel > Page width, and the
// width button in the top bar that keeps a choice for one page. The width is set as
// data-width on <html>; globals.css lifts main's 1,280 px cap and turns on the wide layouts.
// Below about 1,300 px all three look the same, so small windows are never changed.
import type { Settings } from "@/lib/api";

export type PageWidth = "narrow" | "wide" | "whole";

export const WIDTHS: { id: PageWidth; label: string; hint: string }[] = [
  { id: "narrow", label: "Narrow", hint: "Up to 1,280 px, the look before wide pages" },
  { id: "wide", label: "Wide", hint: "Up to 1,800 px: fills a 1080p screen and most of a 1440p one" },
  { id: "whole", label: "Whole window", hint: "Edge to edge, with small margins" },
];

// Pages read like text: they stay narrow unless you pick a width for them with the button.
export const READING = new Set(["glossary", "guide", "guide-item", "notes", "research", "learn", "stories-item", "episodes-item"]);

// Addresses that read as one page keep one width: the forecast pages, and the three of Shocks and crises.
const SAME_PAGE: Record<string, string> = { outlook: "predictions", crowd: "predictions", forecasts: "predictions", episodes: "shocks", crises: "shocks" };

// One key per page: its first path part, with "-item" for pages about one thing, so one choice
// covers every country page (entity-item), every sector page (sectors-item) and so on.
export function pageKey(path: string): string {
  const parts = path.split("/").filter(Boolean);
  if (!parts.length) return "home";
  const key = (parts[0] + (parts.length > 1 ? "-item" : "")).toLowerCase().replace(/[^a-z0-9-]/g, "").slice(0, 40) || "home";
  return SAME_PAGE[key] ?? key;
}

export function widthFor(s: Pick<Settings, "page_width" | "page_widths">, key: string): PageWidth {
  const own = s.page_widths?.[key];
  if (own) return own;
  return READING.has(key) ? "narrow" : (s.page_width ?? "wide");
}

export const nextWidth = (w: PageWidth): PageWidth => (w === "narrow" ? "wide" : w === "wide" ? "whole" : "narrow");

// Kept in the browser too, so the first paint of the next page is already the right width.
export const WIDTH_STORE = "worldmodel-width";
// Runs before the page draws (app/layout.tsx): the same rules as widthFor, from the last copy kept.
export const WIDTH_SCRIPT = `try{var w=JSON.parse(localStorage.getItem("${WIDTH_STORE}")||"{}");var p=location.pathname.split("/").filter(Boolean);var k=p.length?(p[0]+(p.length>1?"-item":"")).toLowerCase():"home";k=${JSON.stringify(SAME_PAGE)}[k]||k;var r=${JSON.stringify([...READING])};document.documentElement.dataset.width=(w.p&&w.p[k])||(r.indexOf(k)>=0?"narrow":(w.d||"wide"));}catch(e){}`;
