import type { GuideHow } from "@/lib/api";
import { utc } from "@/lib/format";

// Shared by the Source guide's list and source pages.
export const HOW_CLASS: Record<GuideHow, string> = { download: "ok", key: "warn", pages: "critical", file: "off", computed: "off", live: "ok" };

export const ago = (iso: string | null | undefined) => {
  if (!iso) return "–";
  const days = Math.floor((Date.now() - new Date(utc(iso)).getTime()) / 86_400_000);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : days < 60 ? `${days} days ago` : `${Math.round(days / 30)} months ago`;
};

export const bytes = (n: number | undefined) => {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return `${v >= 10 || i === 0 ? Math.round(v) : v.toFixed(1)} ${u[i]}`;
};

export const seconds = (s: number) => (s >= 60 ? `${Math.round(s / 60)} min` : `${s % 1 ? s.toFixed(1) : s} s`);
