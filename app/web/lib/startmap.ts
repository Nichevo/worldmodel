// Starting a map. A browser without WebGL2 (an old graphics driver, or graphics acceleration switched off) can't draw one,
// and MapLibre then throws, which would take the whole page down. Here the map's own box says so and the rest of the page works.

import * as maplibregl from "maplibre-gl";

export const NO_MAP = "This browser can't draw maps right now (it has no WebGL2). Turning on graphics acceleration in the browser's settings, "
  + "or restarting it, usually brings them back. The figures and lists on this page still work.";

export function startMap(options: maplibregl.MapOptions): maplibregl.Map | null {
  try {
    return new maplibregl.Map(options);
  } catch (e) {
    console.warn("The map could not start:", e);
    const box = typeof options.container === "string" ? document.getElementById(options.container) : options.container;
    if (box) {
      const note = document.createElement("p");
      note.className = "no-map small";
      note.textContent = NO_MAP;
      box.replaceChildren(note);
    }
    return null;
  }
}
