// Smoke test of the running app in a real browser: every page and every tab of it, and the map with every layer on
// (a few at a time), failing on any page error, React hydration warning or MapLibre style error.
// Catches what the type check and unit tests can't: a layer whose paint is not valid MapLibre,
// a layer style removed by mistake, a page that throws once its data arrives.
//
//   node scripts/smoke.mjs [http://localhost:3030]       (the API and web app must be running)
//   SMOKE_PARALLEL=1 node scripts/smoke.mjs              (one page at a time, as before)
//
// Network failures of outside services (map tiles, live feeds) are not counted: only errors
// the app's own code makes.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const BASE = (process.argv[2] || process.env.SMOKE_BASE || "http://localhost:3030").replace(/\/$/, "");
const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const WAIT = +(process.env.SMOKE_WAIT_MS || 6000);
const TAB_WAIT = +(process.env.SMOKE_TAB_WAIT_MS || 3000);

// Every map layer letter, from the list the app itself uses.
const workspace = readFileSync(join(WEB, "lib", "workspace.ts"), "utf8");
const letters = [...workspace.matchAll(/\{ letter: "([^"]+)", id: "([^"]+)"/g)].map((m) => ({ letter: m[1], id: m[2] }));
const GROUP = 8;
const mapUrls = [];
for (let i = 0; i < letters.length; i += GROUP) {
  const part = letters.slice(i, i + GROUP);
  mapUrls.push({ url: `/?l=1&p=map.none.........${encodeURIComponent(part.map((l) => l.letter).join(""))}`, what: `map layers ${part.map((l) => l.id).join(", ")}` });
}

// Every page without a [parameter] in its path, plus a country page.
const pages = readdirSync(join(WEB, "app")).filter((d) => !d.startsWith("[") && !d.startsWith("_") && d !== "api"
  && statSync(join(WEB, "app", d)).isDirectory() && readdirSync(join(WEB, "app", d)).some((f) => /^page\.(t|j)sx?$/.test(f)));
const pageUrls = [...pages.map((p) => ({ url: `/${p}`, what: `page /${p}` })), { url: "/entity/NZL", what: "page /entity/NZL" },
  { url: "/economy/NZL", what: "page /economy/NZL" }, { url: "/economy/indicator/cpi", what: "page /economy/indicator/cpi" }];
// Every view of those pages too: the ones listed in lib/views.ts (what the menus and tabs are made from), then any tab a page
// keeps to itself (keys found as `tab === "<key>"` in its code): most of a page's parts only draw on their own tab.
const ts = require("typescript");
const viewsCode = ts.transpileModule(readFileSync(join(WEB, "lib", "views.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { VIEW_ITEMS } = await import(`data:text/javascript;base64,${Buffer.from(viewsCode).toString("base64")}`);
const tabUrls = [...new Set(VIEW_ITEMS.map((v) => v.href))].filter((href) => !pageUrls.some((p) => p.url === href))
  .map((url) => ({ url, what: `page ${url}`, wait: TAB_WAIT }));
for (const p of pages) {
  const code = readFileSync(join(WEB, "app", p, readdirSync(join(WEB, "app", p)).find((f) => /^page\.(t|j)sx?$/.test(f))), "utf8");
  if (!/get\("tab"\)|\buseTab\b/.test(code)) continue;
  for (const key of new Set([...code.matchAll(/tab === "([a-z0-9_-]+)"/g)].map((m) => m[1]))) {
    const url = `/${p}?tab=${key}`;
    if (!tabUrls.some((t) => t.url === url)) tabUrls.push({ url, what: `page ${url}`, wait: TAB_WAIT });
  }
}

const IGNORE = [
  /Failed to load resource/i, // outside services and 404s the page handles
  /net::ERR_/i,
  /has been blocked by CORS policy/i, // an outside tile server that briefly stopped sending its CORS header (Global Forest Watch, Dec 2026)
  /Download the React DevTools/i,
  /\[HMR\]/,
];
const BAD = (text) => !IGNORE.some((re) => re.test(text));

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } });
const failures = [];
const times = [];
const layerTimes = [];
// Several pages at once (SMOKE_PARALLEL, default 4): each page mostly waits (for data, and in
// development mode for the page to be compiled), so a few side by side take a quarter of the time.
const PARALLEL = Math.max(1, +(process.env.SMOKE_PARALLEL || 4));
const queue = [...mapUrls, ...pageUrls, ...tabUrls];
async function visit({ url, what, wait }) {
  const page = await ctx.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(`page error: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && BAD(m.text())) errs.push(m.text().split("\n")[0].slice(0, 300)); });
  try {
    const r = await page.goto(BASE + url, { waitUntil: "domcontentloaded", timeout: 60_000 });
    if (!r || r.status() >= 500) errs.push(`HTTP ${r ? r.status() : "no answer"}`);
    await page.waitForTimeout(wait ?? WAIT);
    for (const t of await page.locator(".card-broke .error").allTextContents()) errs.push(`a card broke: ${t}`);
    // How long it took, as the app's own timing (lib/speed.ts) saw it: printed as the slowest list below.
    const t = await page.evaluate(() => {
      const w = window.__wmSpeed;
      const v = w?.visit;
      if (!w) return null;
      const layers = Object.values(w.layers ?? {});
      return { page: v && w.calls ? w.lastEnd - v.started : null, pending: w.pending, layers };
    }).catch(() => null);
    if (t?.page != null) times.push({ what, ms: t.page, pending: t.pending });
    for (const l of t?.layers ?? []) layerTimes.push({ what: `map layer ${l.id}`, ms: l.ms });
  } catch (e) {
    errs.push(`could not open: ${e.message.split("\n")[0]}`);
  }
  // one block per page, so the lines of pages opened side by side don't mix
  console.log([`${errs.length ? "FAIL" : "ok  "} ${what}`, ...errs.map((e) => `       ${e}`)].join("\n"));
  if (errs.length) failures.push(what);
  await page.close();
}
await Promise.all(Array.from({ length: PARALLEL }, async () => {
  for (let next; (next = queue.shift()); ) await visit(next);
}));
// The Self check page: map layer styles against MapLibre's rules, every API call, every page.
// Collectors and sources are left out here (a test machine has no live data or downloads).
{
  const page = await ctx.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(`page error: ${e.message}`));
  try {
    await page.goto(`${BASE}/selfcheck`, { waitUntil: "domcontentloaded", timeout: 60_000 });
    // In dev mode the page can show before React has hooked up the button, and a click then does
    // nothing (the run waited 15 minutes for a check that never started): click until it starts.
    for (let i = 0; ; i++) {
      await page.getByRole("button", { name: /Run the self check/ }).click();
      try {
        await page.getByRole("button", { name: /Checking/ }).or(page.locator("[data-selfcheck]")).first().waitFor({ timeout: 10_000 });
        break;
      } catch (e) {
        if (i >= 5) throw e;
      }
    }
    await page.locator("[data-selfcheck]").waitFor({ timeout: 15 * 60_000 });
    const bad = await page.$$eval("table tbody tr", (trs) => trs.map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent ?? ""))
      .filter(([status, part]) => status === "Problem" && ["Map layers", "API", "Pages"].includes(part)));
    for (const [, part, what, detail] of bad) errs.push(`${part}: ${what}: ${detail}`);
  } catch (e) {
    errs.push(`self check did not finish: ${e.message.split("\n")[0]}`);
  }
  console.log(`${errs.length ? "FAIL" : "ok  "} self check (map layer styles, API, pages)`);
  for (const e of errs) console.log(`       ${e}`);
  if (errs.length) failures.push("self check");
  await page.close();
}
await browser.close();
// The slowest pages and map layers (a warning only: GitHub's machines and the sample data are not the real PC).
const slowest = (list) => list.sort((a, b) => b.ms - a.ms).slice(0, 10)
  .map((t) => `  ${(t.ms / 1000).toFixed(1).padStart(6)} s  ${t.what}${t.pending ? " (still asking when the wait ended)" : ""}`).join("\n");
if (times.length) console.log(`\nSlowest pages (opening to the last data arriving):\n${slowest(times)}`);
if (layerTimes.length) console.log(`\nSlowest map layers (ticked to drawn):\n${slowest(layerTimes)}`);
console.log(failures.length ? `\n${failures.length} failed.` : "\nAll pages and map layers opened without errors.");
process.exit(failures.length ? 1 : 0);
