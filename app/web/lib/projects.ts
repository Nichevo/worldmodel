// Projects being built (Satellite > Things I watch > Projects being built): big projects under
// construction, picked a few at a time from the project lists and checked from satellite pictures.

import { get, send } from "@/lib/api";
import type { QuietRound } from "@/lib/watches";

export type Life = "building" | "review" | "history";
export type StageId = "listed" | "ground" | "spreading" | "structures" | "settling" | "working";
export type KindInfo = { label: string; one: string; unit: string; colour: string };
export type ProjectRow = {
  id: string; name: string; kind: string; size?: number; unit?: string; country?: string; lon: number; lat: number; sources?: string[];
  added: string; by: "auto" | "you"; life: Life; stage: StageId; moved?: string; checks?: number; last_check?: string; begun?: number | string;
  expected?: number | string; end?: string; ended?: string; url?: string; error?: string; next: string | null; start_sharp: boolean; end_sharp: boolean;
  question: boolean; worked?: number | null; owner?: string; what?: string; approx?: boolean;
};
export type ProjectList = { projects: ProjectRow[]; working: string | null; folder: string; started: string | null; waiting: number | null;
  kinds: Record<string, KindInfo>; stages: { id: StageId; label: string; what: string }[]; lives: Record<Life, string>; ends: Record<string, string>; attribution: string };
export type Pic = { src: string; date: string; label: string; metres?: number | null; release?: number };
export type SeriesRow = { day: string; picture_day: string | null; cloudy: boolean; worked?: number | null; built?: number | null; sections?: (number | null)[]; radar?: boolean;
  snow?: boolean; base?: number; base_built?: number | null; base_day?: string }; // base: the same weeks of the year before the work
export type Project = Omit<ProjectRow, "question"> & {
  src: string; owner?: string; sub?: string; opened?: number; stages: { stage: StageId; day: string; why: string }[]; undone?: { stage: StageId; day: string; undone: string }[];
  geometry: { type: string; coordinates: unknown }; box: number[]; sections?: { n: number; lon: number; lat: number; km: number; box: number[] }[];
  shape?: { type: string; coordinates: unknown };
  start_pic?: Pic; end_pic?: Pic; start_s2?: string | null; end_s2?: string; end_note?: string; review_left?: number; answers?: { day: string; stage: string; said: string }[];
  question?: { stage: StageId; ask: string; day?: string } | boolean; series: SeriesRow[]; esri: { years?: Record<string, { bare: number; built: number }>; error?: string } | null;
  files: Record<string, string>; checks_kept: { day: string; picture_day: string | null; summary: string | null; cloudy: boolean }[]; folder: string; list_status?: string;
};
export type LogRow = { t: string; what: string; id?: string; name?: string; note?: string };
export type CollectionLog = { days: { day: string; clear: number; cloudy: number; failed: number; added: number }[]; recent: LogRow[]; due_now: number; next: string | null;
  working: string | null; started: string | null; ramp_end: string | null; may_add_now: number; next_add?: string | null; waiting_to_add: number | null; paused: boolean; on: boolean;
  disk_full: boolean; bytes: number; warn_gb: number; round?: QuietRound };
export type Growth = { months: { month: string; added: number; finished: number; total: number }[]; lives: Record<Life, number>; bytes: number; removed: number;
  last_added: { id: string; name: string; kind: string; country?: string; added: string; by: string; size?: number; unit?: string }[] };

export const projectList = () => get<ProjectList>("/watch/projects");
export const projectDetail = (id: string) => get<Project>(`/watch/projects/${id}`);
export const projectLog = (days = 30) => get<CollectionLog>("/watch/projects/log", { days });
export const projectGrowth = () => get<Growth>("/watch/projects/growth");
export const projectNext = (most = 20) => get<{ listed: number; would_add: number; next: { id: string; name: string; kind: string; size?: number; unit?: string; country?: string; sources?: string[] }[] }>("/watch/projects/candidates", { most });
export const answerProject = (id: string, said: "yes" | "no" | "unsure") => send<Project>("POST", `/watch/projects/${id}/answer`, { said });
export const projectAction = (id: string, what: "stop" | "again" | "check" | "remove") => send<{ project: Project | null; started: boolean }>("POST", `/watch/projects/${id}/action`, { what });
export const addProject = (body: { name: string; kind: string; lon: number; lat: number; size?: number; geometry?: unknown }) => send<Project>("POST", "/watch/projects/add", body);
export const addProjectsNow = (n: number) => send<{ added: { id: string; name: string; kind: string; country?: string }[]; waiting: number; checking: boolean; note: string | null }>("POST", "/watch/projects/add-now", { n });
export const projectFile = (id: string, name: string) => `/api/v1/watch/projects/${id}/files/${name}`;
export const projectCheckFile = (id: string, day: string, name: string) => `/api/v1/watch/projects/${id}/checks/${day}/${name}`;

export const STAGE_COLOUR: Record<StageId, string> = { listed: "#adb5bd", ground: "#f59f00", spreading: "#e8590c", structures: "#c2255c", settling: "#7048e8", working: "#2b8a3e" };
export const LIFE_LABEL: Record<Life, string> = { building: "Building", review: "In review", history: "Finished (history)" };
export const KEY = ["AUS", "GBR", "USA"];
export const gb = (bytes: number) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`);

// Then and now opened on a project's start and end pictures.
export function thenNowHref(p: { lon: number; lat: number; box?: number[] }, before?: string | null, after?: string | null): string {
  const q = new URLSearchParams({ tab: "thennow", lon: p.lon.toFixed(5), lat: p.lat.toFixed(5), z: "15" });
  if (after) q.set("pick", after);
  if (before) q.set("before", before);
  return `/spotting?${q.toString()}`;
}
