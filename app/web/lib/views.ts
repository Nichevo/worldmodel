// The views of the pages that list them down the left side (components/SideTabs.tsx), in groups.
// One place for them so the page, the menus and the search boxes all use the same names.
// A group with an empty label shows its views without a heading. Each view opens at <href>?tab=<id>.

export type View = { id: string; label: string };
export type ViewGroup = { label: string; views: View[] };
export type PageViews = { key: string; href: string; title: string; groups: ViewGroup[] };

const g = (label: string, ...views: [string, string][]): ViewGroup => ({ label, views: views.map(([id, l]) => ({ id, label: l })) });

export const SATELLITE_VIEWS: PageViews = { key: "satellite", href: "/spotting", title: "Satellite", groups: [
  g("Start here", ["home", "What changed?"]),
  g("Compare pictures", ["thennow", "Then and now"], ["timelapse", "Timelapse"]),
  g("Change maps", ["change", "Land cover changes"], ["water", "Water gained and lost"], ["land", "New buildings and bare ground"]),
  g("Ships and disasters", ["events", "Disasters and events"], ["darkships", "Dark ships"], ["meetings", "Meetings and fishing"]),
  g("My places", ["zones", "My zones"], ["fields", "My fields"], ["lidar", "Laser surveys (NZ)"]),
  g("Industry and farming", ["projects", "Projects being built"], ["shipyards", "Shipyards"], ["extract", "Flares and mines"], ["lights", "Night lights"], ["regions", "Farming regions and checks"]),
  g("Your local AI", ["ask", "Ask the picture"], ["scans", "Area scans"]),
] };

export const CLIMATE_VIEWS: PageViews = { key: "climate", href: "/climate", title: "Climate", groups: [
  g("", ["overview", "Overview"]),
  g("Warming", ["world", "Vital signs"], ["map", "Map and rankings"]),
  g("Weather and zones", ["weather", "Weather by month"], ["skill", "Forecast accuracy"], ["zones", "Climate zones"]),
  g("Ice and oceans", ["ice", "Sea ice"], ["oceans", "Sea level, ocean heat, ice sheets"]),
  g("Storms and El Niño", ["storms", "Storms and alerts"], ["enso", "El Niño"]),
  g("Nature and pledges", ["nature", "Nature"], ["policy", "Net zero, pledges and carbon prices"]),
  g("By country", ["country", "One country"]),
] };

export const TRANSPORT_VIEWS: PageViews = { key: "transport", href: "/transport", title: "Transport", groups: [
  g("Sea and ports", ["sea", "Sea"], ["pressure", "Port pressure"], ["strikes", "Strike watch"], ["goods", "Goods by port"]),
  g("Air", ["air", "Air"], ["routes", "Routes flown"], ["far", "How far by air"]),
  g("Roads, rail and rivers", ["congestion", "Congestion"], ["rail", "Rail"], ["rivers", "Rivers and canals"], ["accidents", "Accidents"]),
  g("Cables and pipelines", ["networks", "Cables and pipelines"], ["whatif", "What if it's cut"]),
  g("By country", ["country", "One country"]),
] };

export const SECTORS_VIEWS: PageViews = { key: "sectors", href: "/sectors", title: "Sectors", groups: [
  g("", ["overview", "Overview"], ["sectors", "Every sector"]),
  g("Who makes it", ["leaders", "Who leads"], ["mines", "Mines"], ["fields", "Oil and gas fields"], ["shipyards", "Shipyards"], ["supplier", "If a supplier stops"]),
  g("Prices and markets", ["prices", "Commodity prices"], ["markets", "Markets"]),
  g("By country", ["country", "By country"], ["compare", "Compare"]),
] };

export const SIDE_PAGES: PageViews[] = [SATELLITE_VIEWS, CLIMATE_VIEWS, TRANSPORT_VIEWS, SECTORS_VIEWS];

export const viewHref = (p: PageViews, id: string) => `${p.href}?tab=${id}`;
export const viewLabel = (p: PageViews, id: string) => p.groups.flatMap((x) => x.views).find((v) => v.id === id)?.label ?? id;
export const viewIds = (p: PageViews) => p.groups.flatMap((x) => x.views.map((v) => v.id));

// Every view on these pages as a search item: "Night lights", "Satellite › Industry and farming".
export const SIDE_VIEW_ITEMS = SIDE_PAGES.flatMap((p) => p.groups.flatMap((x) => x.views.map((v) => ({
  label: v.label, detail: [p.title, x.label].filter(Boolean).join(" › "), href: viewHref(p, v.id),
}))));
