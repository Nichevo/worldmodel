"use client";

// Research notes (contract catalogues/research.yaml): the API calls, the research library's list, and a
// list of the notes shown on the page now, so Ask AI can send what the studies say with a question.
import { get } from "@/lib/api";
import { pressuresApi, type Ours, type ResearchNoteData, type StudyLine } from "@/lib/pressures";

export type { Ours, ResearchNoteData, StudyLine };

export type Place = { key: string; label: string; href: string | null };
export type LibraryStudy = Omit<StudyLine, "says" | "note"> & {
  numbers?: string | null; area: string;
  used: { key: string; claim: string; says: string; places: Place[] }[];
  check?: { cited_by?: number | null; oa_url?: string | null; checked?: string | null; broken?: boolean } | null;
};
export type Library = { studies: LibraryStudy[]; areas: string[]; claims: number; places: number; checked: string | null; note?: string | null; off: boolean };

export const researchApi = {
  notes: (at: string[], ours = true) => pressuresApi.research(at, ours),
  library: () => get<Library>("/research/library"),
};

// Keys of the notes on the page now (a key can be shown more than once).
const onPage = new Map<string, number>();
export function noteShown(key: string): () => void {
  onPage.set(key, (onPage.get(key) ?? 0) + 1);
  return () => {
    const n = (onPage.get(key) ?? 1) - 1;
    if (n <= 0) onPage.delete(key); else onPage.set(key, n);
  };
}
export function notesOnPage(): string[] {
  return [...onPage.keys()];
}

const SAYS: Record<string, string> = { supports: "agrees", mixed: "mixed", against: "disagrees" };

/** A note as plain text, for Ask AI. */
export function noteText(n: ResearchNoteData): string {
  const lines = [`Claim: ${n.claim}`, ...n.facts.map((f) => `- ${f}`)];
  for (const s of n.studies) {
    lines.push(`* ${s.who} (${s.year}), "${s.title}"${s.where ? `, ${s.where}` : ""} [${s.kind ?? "paper"}; ${SAYS[s.says] ?? s.says}]: ${s.note || s.finding}${s.caveat ? ` Caveat: ${s.caveat}` : ""}`);
  }
  if (n.ours?.text) lines.push(`In this app's own data: ${n.ours.text}`);
  return lines.join("\n");
}

/** What the studies behind the notes on this page say, as one Ask AI part (null when there are none). */
export async function researchPart(keys = notesOnPage()): Promise<{ key: string; kind: "notes"; label: string; text: string } | null> {
  if (!keys.length) return null;
  try {
    const r = await pressuresApi.research(keys.slice(0, 12), false);
    const seen = new Set<string>();
    const notes = Object.values(r.notes).filter((n) => !seen.has(n.main) && seen.add(n.main));
    if (!notes.length) return null;
    return { key: "research", kind: "notes", label: "Research behind this page", text: notes.map(noteText).join("\n\n") };
  } catch {
    return null;
  }
}

export const KIND_TAG: Record<string, string> = {
  book: "book", report: "report", "working paper": "working paper", dataset: "dataset", "meta-analysis": "pooled studies",
  "expert assessment": "expert panel",
};
