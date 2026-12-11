// Big mines: each metal's name, colour and unit (as contract mines.METALS gives them; keep in step,
// app/api/tests check), for the map layer, its key and the Sectors > Mines tab.
import type { ExpressionSpecification } from "maplibre-gl";

export const MINE_METALS: [key: string, name: string, colour: string, unit: string][] = [
  ["copper", "Copper", "#b5622d", "t copper"], ["gold", "Gold", "#d4a106", "t gold"], ["iron", "Iron ore", "#8b3a2b", "t iron ore"],
  ["coal", "Coal", "#343a40", "t coal"], ["lithium", "Lithium", "#7b8fa1", "t lithium carbonate equivalent"],
  ["nickel", "Nickel", "#5c6f68", "t nickel"], ["zinc", "Zinc", "#5f8aa0", "t zinc"], ["silver", "Silver", "#a8b3bc", "t silver"],
  ["lead", "Lead", "#6c6f86", "t lead"], ["pgm", "Platinum metals", "#9c7fb8", "t platinum metals"], ["cobalt", "Cobalt", "#2f5fb3", "t cobalt"],
  ["molybdenum", "Molybdenum", "#4d7a5a", "t molybdenum"], ["uranium", "Uranium", "#8fb339", "t uranium oxide (U3O8)"],
  ["bauxite", "Bauxite", "#c2703d", "t bauxite"], ["tin", "Tin", "#8a9a5b", "t tin"], ["manganese", "Manganese", "#a14d6e", "t manganese"],
  ["diamonds", "Diamonds", "#4fb3bf", "t diamonds"], ["rare_earths", "Rare earths", "#c06c84", "t rare earth oxides"],
  ["phosphate", "Phosphate", "#6a994e", "t phosphate rock"], ["potash", "Potash", "#bc4749", "t potash"], ["other", "Other", "#868e96", "t"],
];
const BY = new Map(MINE_METALS.map((m) => [m[0], m]));
export const metalName = (k?: string | null) => BY.get(k ?? "")?.[1] ?? (k ? k.replace(/_/g, " ") : "Other");
export const metalColour = (k?: string | null) => BY.get(k ?? "")?.[2] ?? "#868e96";
export const metalUnit = (k?: string | null) => BY.get(k ?? "")?.[3] ?? "t";

// A MapLibre expression colouring a mine by its "metal" property.
export const metalColourExpr = (): ExpressionSpecification =>
  ["match", ["get", "metal"], ...MINE_METALS.flatMap(([k, , c]) => [k, c]), "#868e96"] as unknown as ExpressionSpecification;

// The Big mines layer showing only the metals picked in the key.
export function metalFilter(picked: string[]): unknown[] | null {
  return picked.length ? ["in", ["get", "metal"], ["literal", picked]] : null;
}

/** Tonnes in words: 1,250,000 t -> "1.25 million t", 3.2 t -> "3.2 t". */
export function tonnes(v: number | null | undefined, unit = "t"): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  const u = unit.replace(/^t\b/, "").trim();
  const tail = u ? ` t ${u}` : " t";
  if (v >= 1e9) return `${(v / 1e9).toFixed(v >= 1e10 ? 0 : 1)} billion${tail}`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)} million${tail}`;
  if (v >= 1e4) return `${Math.round(v / 1000).toLocaleString()} thousand${tail}`;
  return `${v >= 100 ? Math.round(v).toLocaleString() : v >= 10 ? v.toFixed(0) : v.toFixed(1)}${tail}`;
}

export const STATUS_WORDS: Record<string, string> = {
  operating: "Operating", closed: "Closed", "care and maintenance": "Paused (care and maintenance)", "being built": "Being built", project: "Project",
};
