// Big oil and gas fields and GEM steel and cement plants: kinds, colours and words (as contract
// fields.py gives them; keep in step, app/api/tests check), for the map layers, their key, the
// Sectors > Fields tab and the site cards.
import type { ExpressionSpecification } from "maplibre-gl";

export const FIELD_KINDS: [key: string, name: string, colour: string][] = [
  ["oil", "Mainly oil", "#5c3d1e"], ["gas", "Mainly gas", "#2f7fc1"], ["both", "Oil and gas", "#7a4fa3"],
];
export const STEEL_ROUTES: [key: string, name: string, colour: string][] = [
  ["bf", "Blast furnace (iron ore and coal)", "#495057"], ["dri", "Direct reduction (gas or hydrogen)", "#2b8a3e"],
  ["eaf", "Electric arc (mostly scrap)", "#1c7ed6"], ["other", "Other or not given", "#868e96"],
];
export const PLANT_COLOURS = { steel: "#5a6b7b", cement: "#9c8f7a" };
export const CEMENT_KINDS: [key: string, name: string, colour: string][] = [
  ["integrated", "Makes its own clinker", "#9c8f7a"], ["grinding", "Grinding only (buys clinker)", "#c9bfae"],
];
export const INDUSTRY_COLOURS: [key: string, colour: string][] = [["steel", "#5a6b7b"], ["cement", "#9c8f7a"], ["oil and gas", "#7a4fa3"]];

const KIND_BY = new Map(FIELD_KINDS.map((k) => [k[0], k]));
export const fieldKindName = (k?: string | null) => KIND_BY.get(k ?? "")?.[1] ?? "Oil or gas";
export const fieldKindColour = (k?: string | null) => KIND_BY.get(k ?? "")?.[2] ?? "#7a4fa3";
const ROUTE_BY = new Map(STEEL_ROUTES.map((k) => [k[0], k]));
export const steelRouteName = (k?: string | null) => ROUTE_BY.get(k ?? "")?.[1] ?? "Other or not given";
export const steelRouteColour = (k?: string | null) => ROUTE_BY.get(k ?? "")?.[2] ?? "#868e96";

export const fieldKindExpr = (): ExpressionSpecification =>
  ["match", ["get", "kind"], ...FIELD_KINDS.flatMap(([k, , c]) => [k, c]), "#7a4fa3"] as unknown as ExpressionSpecification;
export const steelRouteExpr = (): ExpressionSpecification =>
  ["match", ["get", "route"], ...STEEL_ROUTES.flatMap(([k, , c]) => [k, c]), "#868e96"] as unknown as ExpressionSpecification;
export const industryKindExpr = (): ExpressionSpecification =>
  ["match", ["get", "kind"], ...INDUSTRY_COLOURS.flatMap(([k, c]) => [k, c]), "#7a4fa3"] as unknown as ExpressionSpecification;

// The Big oil and gas fields layer showing only the kinds picked in the key.
export function fieldKindFilter(picked: string[]): unknown[] | null {
  return picked.length ? ["in", ["get", "kind"], ["literal", picked]] : null;
}

export const FIELD_STATUS_WORDS: Record<string, string> = {
  producing: "Producing", "being built": "Being built", found: "Found, not yet producing", shut: "Shut",
};

/** Thousand barrels of oil equivalent a day in words: 1,250 -> "1.25 million boe/d", 35 -> "35,000 boe/d". */
export function boe(v: number | null | undefined, unit = "boe/d"): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  if (v >= 1000) return `${(v / 1000).toFixed(v >= 10000 ? 0 : 2)} million ${unit}`;
  if (v >= 10) return `${Math.round(v).toLocaleString()} thousand ${unit}`;
  return `${Math.round(v * 1000).toLocaleString()} ${unit}`;
}

/** Million barrels of oil equivalent in words. */
export function mboe(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  if (v >= 1000) return `${(v / 1000).toFixed(v >= 10000 ? 0 : 1)} billion boe`;
  return `${v >= 10 ? Math.round(v).toLocaleString() : v.toFixed(1)} million boe`;
}

/** A field's output in words: oil and gas parts where it has them. */
export function fieldOutput(p: { oil_kbd?: unknown; gas_mcmd?: unknown; boe_kbd?: unknown }): string {
  const parts: string[] = [];
  if (typeof p.oil_kbd === "number" && p.oil_kbd > 0) parts.push(`${boe(p.oil_kbd, "barrels a day")} of oil`);
  if (typeof p.gas_mcmd === "number" && p.gas_mcmd > 0) parts.push(`${p.gas_mcmd >= 10 ? Math.round(p.gas_mcmd) : p.gas_mcmd.toFixed(1)} million m³ of gas a day`);
  if (!parts.length && typeof p.boe_kbd === "number") parts.push(boe(p.boe_kbd));
  return parts.join(" and ");
}

export function capacity(v: number | null | undefined, kind: "steel" | "cement"): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  return kind === "steel" ? `${v >= 1000 ? (v / 1000).toFixed(1) + " million" : Math.round(v).toLocaleString() + " thousand"} t of steel a year`
    : `${v.toFixed(v >= 10 ? 0 : 1)} million t of cement a year`;
}
