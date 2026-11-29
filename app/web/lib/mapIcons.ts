// Small shapes for the map's ship, plane and train layers, drawn once per map on a canvas and added as
// SDF images so each layer can colour them (by kind) and turn them (by heading). They point
// north; icon-rotate turns them to the heading.
import type { ExpressionSpecification, Map as MlMap } from "maplibre-gl";

const SIZE = 48;
// SVG path data on a 48 x 48 grid, nose or bow at the top.
const SHAPES: Record<string, string> = {
  // a hull: pointed bow, square stern, with a bridge block
  "wm-ship": "M24 2 L33 16 L33 45 L15 45 L15 16 Z",
  // an airliner: fuselage, swept wings, tailplane
  "wm-plane": "M24 2 C26 2 27 5 27 8 L27 18 L45 28 L45 32 L27 26 L27 37 L33 42 L33 45 L24 43 L15 45 L15 42 L21 37 L21 26 L3 32 L3 28 L21 18 L21 8 C21 5 22 2 24 2 Z",
  // a light aircraft: straight wings, short body
  "wm-plane-light": "M24 4 C26 4 26.5 7 26.5 10 L26.5 16 L44 17 L44 22 L26.5 22 L26 34 L32 36 L32 40 L24 39 L16 40 L16 36 L22 34 L21.5 22 L4 22 L4 17 L21.5 16 L21.5 10 C21.5 7 22 4 24 4 Z",
  // a helicopter: round body, two rotor blades, tail boom
  "wm-heli": "M22.5 2 L25.5 2 L25.5 15 L44 15 L44 18 L28.5 18 A7 7 0 0 1 27 30 L25.5 30 L25.5 41 L31 43 L31 46 L17 46 L17 43 L22.5 41 L22.5 30 L21 30 A7 7 0 0 1 19.5 18 L4 18 L4 15 L22.5 15 Z",
  // a train from above: rounded cab at the front, a long car behind with two couplings
  "wm-train": "M24 1 C29.5 1 32 4 32 9 L32 20 L30 21 L30 23 L32 24 L32 34 L30 35 L30 37 L32 38 L32 47 L16 47 L16 38 L18 37 L18 35 L16 34 L16 24 L18 23 L18 21 L16 20 L16 9 C16 4 18.5 1 24 1 Z",
  // a glider: long thin wings
  "wm-glider": "M24 6 C25.5 6 26 8 26 10 L26 18 L47 20 L47 23 L26 23 L25.5 38 L30 39 L30 42 L18 42 L18 39 L22.5 38 L22 23 L1 23 L1 20 L22 18 L22 10 C22 8 22.5 6 24 6 Z",
};

export function ensureMapIcons(m: MlMap) {
  for (const [id, d] of Object.entries(SHAPES)) {
    if (m.hasImage(id)) continue;
    const c = document.createElement("canvas");
    c.width = SIZE;
    c.height = SIZE;
    const g = c.getContext("2d");
    if (!g) continue;
    g.fillStyle = "#fff";
    g.fill(new Path2D(d));
    const img = g.getImageData(0, 0, SIZE, SIZE);
    m.addImage(id, { width: SIZE, height: SIZE, data: new Uint8Array(img.data.buffer) }, { sdf: true, pixelRatio: 2 });
  }
}

// Ship kinds (from the AIS type code, worked out on the server) and their colours.
export const SHIP_GROUPS: { id: string; label: string; color: string }[] = [
  { id: "cargo", label: "Cargo", color: "#2b8a3e" },
  { id: "tanker", label: "Tanker", color: "#c92a2a" },
  { id: "passenger", label: "Passenger and ferries", color: "#1c7ed6" },
  { id: "fishing", label: "Fishing", color: "#e8590c" },
  { id: "tug", label: "Tugs, pilots and tenders", color: "#5f3dc4" },
  { id: "leisure", label: "Yachts and pleasure craft", color: "#d6336c" },
  { id: "fast", label: "High-speed craft", color: "#0c8599" },
  { id: "official", label: "Navy, coastguard, rescue", color: "#212529" },
  { id: "other", label: "Other", color: "#868e96" },
  { id: "unknown", label: "Not said yet", color: "#6b7785" },
];
export const PLANE_GROUPS: { id: string; label: string; color: string; icon: string }[] = [
  { id: "airliner", label: "Airliners and big jets", color: "#1864ab", icon: "wm-plane" },
  { id: "light", label: "Light and small planes", color: "#2f9e44", icon: "wm-plane-light" },
  { id: "helicopter", label: "Helicopters", color: "#e67700", icon: "wm-heli" },
  { id: "glider", label: "Gliders and balloons", color: "#9c36b5", icon: "wm-glider" },
  { id: "fast", label: "High performance", color: "#c92a2a", icon: "wm-plane" },
  { id: "drone", label: "Drones", color: "#495057", icon: "wm-plane-light" },
  { id: "unknown", label: "Type not sent", color: "#5c7cfa", icon: "wm-plane" },
];

// Planes coloured by height (metres; like flight trackers: orange low, green, blue, purple high), speed or climb.
export const HEIGHT_STOPS: [number, string][] = [[0, "#ff6a00"], [300, "#ff9500"], [1200, "#f2c200"], [2400, "#94d600"],
  [3000, "#2fbf2f"], [6000, "#12b8b0"], [9000, "#3b5bff"], [12000, "#c000ff"]];
export const SPEED_STOPS: [number, string][] = [[0, "#868e96"], [200, "#2fbf2f"], [500, "#12b8b0"], [800, "#3b5bff"], [1000, "#c000ff"]];
export const CLIMB_COLOURS = { up: "#2f9e44", level: "#1c7ed6", down: "#e8590c", unknown: "#868e96" };
const ramp = (prop: string, stops: [number, string][], none: string) =>
  ["case", ["!=", ["typeof", ["get", prop]], "number"], none,
    ["interpolate", ["linear"], ["get", prop], ...stops.flat()]] as unknown as ExpressionSpecification;
export function planeColour(by: string | undefined, fallback: string): ExpressionSpecification {
  if (by === "height") return ramp("altitude_m", HEIGHT_STOPS, "#868e96");
  if (by === "speed") return ramp("speed_kmh", SPEED_STOPS, "#868e96");
  if (by === "climb") return ["case", ["!=", ["typeof", ["get", "climb_ms"]], "number"], CLIMB_COLOURS.unknown,
    [">", ["get", "climb_ms"], 1], CLIMB_COLOURS.up, ["<", ["get", "climb_ms"], -1], CLIMB_COLOURS.down, CLIMB_COLOURS.level] as unknown as ExpressionSpecification;
  return fallback === "groups" ? groupColor(PLANE_GROUPS, "#1864ab") : (fallback as unknown as ExpressionSpecification);
}
export const heightColour = ramp("height_m", HEIGHT_STOPS, "#f08c00");

export const groupColor = (groups: { id: string; color: string }[], fallback: string) =>
  ["match", ["get", "group"], ...groups.flatMap((g) => [g.id, g.color]), fallback] as unknown as ExpressionSpecification;

// Flags and airline logos beside planes once the map is zoomed in: images named
// wm-b-<flag>-<airline> are drawn when the map first asks for one (a flag 20 x 15 and the logo
// 18 x 18, side by side), then the planes are laid out again so they appear.
export const BADGE_MIN_ZOOM = 4.5;

// flags: each plane's flag; logos: airliners' airline logo. Images are named wm-b-<flag>-<airline>.
export function planeBadgeLayout(flags: boolean, logos: boolean): Record<string, unknown> {
  return {
    "icon-image": ["concat", "wm-b-", flags ? ["coalesce", ["get", "flag"], ""] : "", "-",
      logos ? ["case", ["all", ["==", ["get", "group"], "airliner"], ["to-boolean", ["get", "airline"]]], ["coalesce", ["get", "airline_code"], ""], ""] : ""],
    "icon-anchor": "left", "icon-offset": [11, 0], "icon-allow-overlap": false, "icon-padding": 1,
  };
}
export const planeBadgeFilter = (flags: boolean, logos: boolean) => ["any",
  flags ? ["to-boolean", ["get", "flag"]] : false,
  logos ? ["all", ["==", ["get", "group"], "airliner"], ["to-boolean", ["get", "airline"]]] : false];

const loadImg = (src: string) => new Promise<HTMLImageElement | null>((ok) => {
  const img = new Image();
  img.onload = () => ok(img);
  img.onerror = () => ok(null);
  img.src = src;
});

// MapLibre asks for each wm-b-<flag>-<airline> image the first time a plane needs it and waits for
// this resolver: it always adds an image (an empty one when neither flag nor logo loads), so the
// map never warns about a missing image. The map waits for it before drawing those planes, so after
// WAIT_MS (a logo the server is still fetching) an empty image stands in and the real one replaces
// it when it comes. Other missing images are left to MapLibre.
const WAIT_MS = 1200;
// A map has one missing-image resolver: images are handed to whichever maker claims their name's start
// (plane badges "wm-b-", spikes "spike:").
type Maker = (id: string) => void | Promise<void>;
export function resolveImages(m: MlMap, prefix: string, make: Maker) {
  const held = m as MlMap & { _imageMakers?: Map<string, Maker> };
  if (!held._imageMakers) {
    const makers = new Map<string, Maker>();
    held._imageMakers = makers;
    m.setMissingStyleImageResolver((id: string) => {
      for (const [p, f] of makers) if (id.startsWith(p)) return f(id);
    });
  }
  held._imageMakers.set(prefix, make);
}
export function watchPlaneBadges(m: MlMap) {
  const empty = { width: 1, height: 1, data: new Uint8Array(4) };
  const pending = new Map<string, Promise<void>>();
  resolveImages(m, "wm-b-", (id: string) => {
    if (m.hasImage(id)) return;
    const was = pending.get(id);
    if (was) return was;
    const put = (img: Parameters<MlMap["addImage"]>[1], opts?: Parameters<MlMap["addImage"]>[2]) => {
      if (!m.style) return;
      if (m.hasImage(id)) m.removeImage(id);
      m.addImage(id, img, opts);
    };
    const build = (async () => {
      const [flag, code] = id.slice(5).split("-");
      const [f, l] = await Promise.all([flag ? loadImg(`/flags/${flag.toLowerCase()}.svg`) : null,
        code ? loadImg(`/api/v1/live/planes/logo/${code}`) : null]);
      if (!m.style) return;
      if (!f && !l) { if (!m.hasImage(id)) put(empty); return; }
      const R = 2, fw = f ? 20 : 0, lw = l ? 18 : 0, gap = f && l ? 3 : 0;
      const w = fw + gap + lw, h = l ? 18 : 15;
      const c = document.createElement("canvas");
      c.width = w * R;
      c.height = h * R;
      const g = c.getContext("2d");
      if (!g) { if (!m.hasImage(id)) put(empty); return; }
      if (f) {
        const y = (h - 15) / 2;
        g.drawImage(f, 0, y * R, 20 * R, 15 * R);
        g.strokeStyle = "rgba(0,0,0,0.35)";
        g.lineWidth = R;
        g.strokeRect(0, y * R, 20 * R, 15 * R);
      }
      if (l) {
        g.fillStyle = "#fff";
        g.fillRect((fw + gap) * R, 0, 18 * R, 18 * R);
        g.drawImage(l, (fw + gap) * R, 0, 18 * R, 18 * R);
      }
      const img = g.getImageData(0, 0, c.width, c.height);
      put({ width: c.width, height: c.height, data: new Uint8Array(img.data.buffer) }, { pixelRatio: R });
    })().catch(() => { if (m.style && !m.hasImage(id)) put(empty); });
    const job = Promise.race([build, new Promise<void>((ok) => setTimeout(ok, WAIT_MS))])
      .then(() => { if (m.style && !m.hasImage(id)) put(empty); })
      .finally(() => pending.delete(id));
    pending.set(id, job);
    return job;
  });
}
