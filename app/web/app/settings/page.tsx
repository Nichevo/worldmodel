"use client";

import City3dPick from "@/components/cities/City3dPick";
import { WIDTHS } from "@/lib/pagewidth";
import Link from "next/link";
import { KINDS, kindVar } from "@/lib/events";
import { Fragment, useEffect, useState } from "react";
import { api, TYPE_TEXT, type AIStatus, type Expiring, type MeasureType, type Settings, type Storage, type Upkeep } from "@/lib/api";
import { useJob } from "@/components/Upkeep";
import Timetables from "@/components/TimetablesCard";
import ProjectsBoard from "@/components/ProjectsBoard";
import { DEFAULT_SETTINGS, saveSettings, useSettings, useViewOnly } from "@/lib/settings";
import { visionModels, type VisionModels } from "@/lib/spotting";
import PlacePicker, { type Place } from "@/components/PlacePicker";
import IndicatorSelect from "@/components/IndicatorSelect";
import type { Indicator } from "@/lib/api";
import SettingsLayout, { Sec, SettingRow } from "@/components/SettingsLayout";
import { baseMapStatus, type BaseMapEstimate, type BaseMapStatus } from "@/lib/basemap";
import { resetCountryShapes } from "@/lib/geo";
import { dayText } from "@/lib/format";

// Switches for how the app behaves, and the limits the data side keeps to.
// Saved in the user folder beside the data, so they survive updates.
export default function SettingsPage() {
  const s = useSettings();
  const [msg, setMsg] = useState<string | null>(null);
  const [storage, setStorage] = useState<Storage | null>(null);
  const [kept, setKept] = useState<Expiring[] | null>(null);
  useEffect(() => { api.storage().then(setStorage).catch(() => {}); },
    [s.disk_limit_gb, s.pictures_limit_gb, s.basemap_limit_gb, s.storage_warn_pct, s.storage_critical_pct, s.drive_free_warn_gb]);
  useEffect(() => { api.expiring(true).then((r) => setKept(r.items)).catch(() => {}); },
    [s.expiry_warn_days, s.planes_keep_days, s.ships_keep_days, s.trains_keep_days, s.schedules_keep_days, s.news_keep_days, s.history_retention_days, s.backup_keep]);

  const save = async (patch: Partial<Settings>) => {
    try {
      await saveSettings(patch);
      setMsg("Saved.");
    } catch (e) {
      setMsg(`Not saved: ${(e as Error).message || e}`);
    }
  };
  const viewOnly = useViewOnly();
  const gb = (b: number) => `${(b / 1024 ** 3).toFixed(b < 1024 ** 3 ? 2 : 1)} GB`;
  if (viewOnly) {
    return (
      <div className="grid"><section className="card"><h1>Settings</h1>
        <p>This app is shared view only with other computers on the network, so settings can only be changed on the computer it runs on.</p>
      </section></div>
    );
  }
  const used = (key: string) => storage?.limits.find((l) => l.key === key);

  return (
    <SettingsLayout msg={msg} onResetGroup={(p) => save(p)}>

      <Sec id="map-page" title="Map page">
        <Field k="click_mode" label="Clicking a country" hint="On maps, tables, charts and scatter plots.">
          <div className="seg" role="group" aria-label="Clicking a country">
            <button className={s.click_mode === "popup" ? "on" : ""} aria-pressed={s.click_mode === "popup"} onClick={() => save({ click_mode: "popup" })}>
              Opens a popup (shift-click selects)
            </button>
            <button className={s.click_mode === "select" ? "on" : ""} aria-pressed={s.click_mode === "select"} onClick={() => save({ click_mode: "select" })}>
              Selects (double-click opens a popup)
            </button>
          </div>
        </Field>
        <Toggle k="hover_sparkline" label="Trend line in the map tooltip" hint="A small line of the last 30 years when you hover a country."
          on={s.hover_sparkline} set={(v) => save({ hover_sparkline: v })} />
        <Toggle k="popup_tabs" label="Indicator tabs in popups" hint="A tab for each indicator the panels show, to flip between them."
          on={s.popup_tabs} set={(v) => save({ popup_tabs: v })} />
        <NumberField k="ranks_top_n" label="Ranks panels show the top" unit="countries (0 = all)" value={s.ranks_top_n} min={0} max={300} step={1}
          save={(v) => save({ ranks_top_n: v })} />
        <Toggle k="side_panel" label="Side panel (pinboard)" hint="A column beside the panels for cards sent from popups; saved with each layout."
          on={s.side_panel} set={(v) => save({ side_panel: v })} />
        <Toggle k="map_toolbar_float" label="Map toolbar floats over the map" hint="With the map page's Compact toolbars, a map panel's toolbar sits over the top of the map instead of above it, so the map gets that row too; when the pointer leaves the panel it shrinks to one line saying what the map shows. Gives up: while you use the toolbar it covers the top strip of the map (the planes and ships counts move down under it), and you have to point at the panel to reach the view tabs. Off with the Layers panel open, and in the Full look."
          on={s.map_toolbar_float} set={(v) => save({ map_toolbar_float: v })} />
        <Toggle k="map_key" label="Map key on the map" hint="With the map page's Compact or Focus toolbars, each map's key (the colour scale, the layers on, power plant fuels) is a card in the map's corner: – or K folds it to a small chip and a click opens it again. Click a colour band to show only those countries (shift-click for more, then Select these), No data to see the gaps, a layer to hide it for now (⋯ for Only this layer, its settings, Details), a fuel to show only those plants, and a live count to open its table. The source line moves behind the card's i. Off: the key stays in rows under the map, as in the Full look, and nothing in it can be clicked. Gives up (when on): the open card covers a corner of the map."
          on={s.map_key !== "below"} set={(v) => save({ map_key: v ? "card" : "below" })} />
        <Toggle k="map_key_folded" label="Map key starts folded" hint="New maps open with their key folded to the small chip (each map remembers its own once you open or fold it, in the layout and its link). Focus always starts folded."
          on={s.map_key_folded} set={(v) => save({ map_key_folded: v })} />
        <Toggle k="map_city_card" label="City dots open a short card" hint="A click on a city dot (Major cities, City stress, Towns) opens a short card over the map: people, weather now, city stress and its parts, cost of living and distances, with an Open city page button. Off: the click goes straight to the city page, as before."
          on={s.map_city_card} set={(v) => save({ map_city_card: v })} />
        <Toggle k="map_place_icons" label="Symbols on places" hint="Ports, airports, hospitals, universities, military bases and power plants get a symbol in their dot (an anchor, a plane, a cross, a cap, a star, a bolt) once the map is zoomed in a little, and the dot is made big enough to hold it; dots stay sized by how busy each place is. Also a tickbox in the map's Layers panel. Off: plain dots, as small as their size says."
          on={s.map_place_icons} set={(v) => save({ map_place_icons: v })} />
        <Toggle k="map_real_size" label="Places at their real size close in" hint="Zoomed in to about a city (and closer), ports, airports, hospitals and universities grow with the map to about their real size over the site, as a pale area with a solid edge. The size is an estimate: airports from their longest runway, hospitals from their beds, ports from their ship calls or harbour size, universities from their students. Military bases and power plants keep their dot. Also a tickbox in the map's Layers panel. Gives up: close in, a big site covers the street names under it and hovering anywhere over it shows the place, not the country."
          on={s.map_real_size} set={(v) => save({ map_real_size: v })} />
        <Toggle k="map_site_outlines" label="Site outlines from the map" hint="Zoomed in to about a region, the grounds of airports, hospitals, universities and military bases are tinted and edged in the layer's colour, following their boundaries as the map detail draws them (OpenStreetMap). Ports have no port area in the map, so the industrial land within about a kilometre of a port dot is tinted instead (from about city zoom). With Power plants on, each plant's grounds as OpenStreetMap maps them are filled in the colour of its kind (coal, gas, nuclear, hydro, solar, wind...), big solar and wind farms from about region zoom (read by a refresh: see Power plant grounds below). Every such site the map holds is tinted, also ones not in the layer's list. Works with either map detail (online or local files); with Countries only there is nothing to read. Also a tickbox in the map's Layers panel. Off: no tint."
          on={s.map_site_outlines} set={(v) => save({ map_site_outlines: v })} />
        <Toggle k="flags_on" label="Flags beside country names" hint="In pickers, headings, tables and cards; groups without a flag get a lettered badge. Off: names only, nothing else changes."
          on={s.flags_on} set={(v) => save({ flags_on: v })} />
      </Sec>

      <BriefingSettings s={s} save={save} />

      <Sec id="quality" title="Indicator quality">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Every indicator gets a grade at each refresh: A core, B good, C usable, D exploratory (see the{" "}
          <Link href="/indicators">Indicators</Link> page and Data status, Quality). The drop-downs list only the grades below;
          starred indicators always show, and typing a name finds every indicator.
        </p>
        <Field k="quality_show" label="Drop-downs show" hint="Also changeable at the top of any indicator list.">
          <div className="seg" role="group" aria-label="Drop-downs show">
            {([["A", "A only"], ["B", "A and B"], ["C", "Up to C"], ["all", "Everything"], ["starred", "Starred only"]] as const).map(([v, t]) => (
              <button key={v} className={s.quality_show === v ? "on" : ""} aria-pressed={s.quality_show === v} onClick={() => save({ quality_show: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Field k="quality_type" label="Of the type">
          <select value={s.quality_type} onChange={(e) => save({ quality_type: e.target.value as typeof s.quality_type })} aria-label="Measure type">
            <option value="">All types</option>
            {(Object.keys(TYPE_TEXT) as MeasureType[]).map((k) => <option key={k} value={k}>{TYPE_TEXT[k]}</option>)}
          </select>
        </Field>
        <Toggle k="quality_on_titles" label="Grade beside chart titles" hint="A small A, B, C or D after each chart's name."
          on={s.quality_on_titles} set={(v) => save({ quality_on_titles: v })} />
      </Sec>

      <Sec id="markets" title="Markets and storage">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Exchange rates (ECB and the US Federal Reserve) and Europe&apos;s gas storage (GIE, needs GIE_API_KEY) come day by day; US stocks
          (EIA, needs EIA_API_KEY) week by week; JODI oil and gas stocks month by month. See <Link href="/storage">Oil and gas stocks</Link> and
          each country&apos;s Currency card.
        </p>
        <Toggle k="markets_daily" label="Fetch daily data" hint="Exchange rates and European gas storage at each refresh (a few MB; the first GIE fetch takes about 10 minutes)."
          on={s.markets_daily} set={(v) => save({ markets_daily: v })} />
        <Field k="storage_chart" label="Storage charts" hint="A year drawn round like a clock (January at the top), or one line per year.">
          <div className="seg" role="group" aria-label="Storage charts">
            {([["clock", "Clock"], ["lines", "Lines"]] as const).map(([v, t]) => (
              <button key={v} className={s.storage_chart === v ? "on" : ""} aria-pressed={s.storage_chart === v} onClick={() => save({ storage_chart: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <NumberField k="storage_years" label="Years this year is set against" unit="years" value={s.storage_years} min={2} max={15} step={1}
          save={(v) => save({ storage_years: v })} />
        <p className="small muted">Currency card partners: {Object.keys(s.fx_partners ?? {}).length
          ? <>chosen for {Object.keys(s.fx_partners).join(", ")}. <button className="link" onClick={() => save({ fx_partners: {} })}>Back to top trading partners everywhere</button></>
          : "each country's top trading partners (change them on its Currency card)."}</p>
      </Sec>

      <DiscoverSettings s={s} save={save} />

      <Sec id="forecasts" title="Forecasts">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The Forecast button on charts extends each line with a statistical forecast: the simple model that would have
          missed least over the past years, with ranges from how far it missed.
        </p>
        <NumberField k="forecast_horizon" label="Look ahead" unit="years" value={s.forecast_horizon} min={1} max={50} step={1}
          save={(v) => save({ forecast_horizon: v })} />
        <Field k="forecast_ranges" label="Ranges around a forecast" hint="The band a forecast fell inside 80% (or 95%) of the time in the back-test.">
          <div className="seg" role="group" aria-label="Ranges around a forecast">
            {([["80+95", "80% and 95%"], ["80", "80% only"], ["none", "None"]] as const).map(([v, label]) => (
              <button key={v} className={s.forecast_ranges === v ? "on" : ""} aria-pressed={s.forecast_ranges === v}
                onClick={() => save({ forecast_ranges: v })}>{label}</button>
            ))}
          </div>
        </Field>
        <Toggle k="forecast_official" label="Forecasters' own projections" hint="With Forecast on, single-country charts also draw the IMF's, OECD's and World Bank's latest forecasts."
          on={s.forecast_official} set={(v) => save({ forecast_official: v })} />
        <Toggle k="forecast_scores_keep" label="Keep and score each new forecast" hint="After each refresh, save the app's forecasts of the moment (flu and RSV, yearly figures, nowcasts, recession odds, fighting, coups, commodity prices) and score each once its figure comes in, on Forecasts > Look back and Track record. A few MB a year. Off: nothing new is saved; what was saved is still scored."
          on={s.forecast_scores_keep} set={(v) => save({ forecast_scores_keep: v })} />
        <Toggle k="event_forecasts_live" label="Fire and aftershock forecasts" hint="Once a day while the app runs, read NASA's fires of the last 7 days (about 10 MB) and every six hours USGS's quakes of the last month (under 1 MB), keep the counts, and forecast next week's fires and the chance of aftershocks after a big quake. Off: those two forecasts stop and nothing is read; the others go on."
          on={s.event_forecasts_live} set={(v) => save({ event_forecasts_live: v })} />
        <Toggle k="warning_signals_save" label="Save early warning signs" hint="While the app runs, keep per country and day: GPS jamming (from the map's GPS jamming readings), military planes in the air (adsb.lol, every 6 hours), internet outages (IODA, every 6 hours; the last 90 days at first) and news items naming it. A few MB a year, for forecasts of fighting and crises once there is enough history. Shown on Forecasts > Track record > Warning signs."
          on={s.warning_signals_save} set={(v) => save({ warning_signals_save: v })} />
        <Toggle k="calls_hide_weak" label="Hide predictions no better than a guess" hint="Forecasts > Coming up and the Briefing leave out calls from a model or forecaster whose record is no better than the simple guess (same as last time, the usual for the time of year, a coin toss). Off: they show, marked in red. They are still saved and scored either way."
          on={s.calls_hide_weak} set={(v) => save({ calls_hide_weak: v })} />
        <Toggle k="calls_briefing" label="Predictions on the Briefing" hint="The Briefing shows the five calls this month furthest from usual, and what came due in the last week with each hit and miss. Off: the Briefing leaves them out; Predictions still has them."
          on={s.calls_briefing} set={(v) => save({ calls_briefing: v })} />
        <NumberField k="forecast_backtest_years" label="Flu and RSV back-test" unit="years" value={s.forecast_backtest_years} min={1} max={8} step={1}
          save={(v) => save({ forecast_backtest_years: v })} />
        <p className="small ink-2">How many past years of weekly flu and RSV forecasts are made again and scored on Forecasts &gt; Track record. More years take longer to work out after each refresh (about a minute a year).</p>
        <NumberField k="forecast_yearly_max" label="Yearly figures kept and scored" unit="figures" value={s.forecast_yearly_max} min={8} max={3000} step={10}
          save={(v) => save({ forecast_yearly_max: v })} />
        <p className="small ink-2">After each refresh the app forecasts this many yearly figures for every country, keeps the forecasts and scores them as the figures come in: the 8 headline ones (growth, inflation, jobs, people, life expectancy, births, debt, income) and then those with recent figures for the most countries. More figures take longer after each refresh (a second or two each) and a few more MB a year. Down to 8: only the headline ones; what was kept is still scored.</p>
        <Toggle k="forecast_backtest_wide" label="Back-test those other yearly figures too" hint="After the main back-tests, make each of those other yearly figures' forecasts again from the past in the background (a minute or so each), so each gets a grade straight away. Off: they are graded only on their own record, once 20 forecasts have been checked (a year or two)."
          on={s.forecast_backtest_wide} set={(v) => save({ forecast_backtest_wide: v })} />
        <Toggle k="forecast_guards" label="Guard checks" hint="Check each forecast before it is kept: not a number, a chance below 0 or above 100%, outside its own range, a level figure 10 times away from its latest (a units slip), made from figures older than that kind allows. Ones that fail are held back with the reason (Forecasts > Look back > Held). Off: they are kept anyway and can sink a model's grade."
          on={s.forecast_guards} set={(v) => save({ forecast_guards: v })} />
        <Toggle k="forecast_recalibrate" label="Correct chances from their record" hint="For each model that gives chances (recession, downturn, coups, CrisisWatch, central banks, quakes), learn from the older half of its back-test whether its chances run too sure or not sure enough, and use the correction only if it helped the newer half. Off: the raw chances are kept, held within 2-98%."
          on={s.forecast_recalibrate} set={(v) => save({ forecast_recalibrate: v })} />
        <Toggle k="calls_teams" label="Team calls" hint="Where several voices answer the same question (the app, the IMF, OECD and World Bank, ViEWS, the New York Fed), add one best guess from the ones with a good record, weighted by it, and list where they disagree most. Off: each voice shows on its own, as before."
          on={s.calls_teams} set={(v) => save({ calls_teams: v })} />
        <Toggle k="trouble_revisions" label="Keep every move in Trouble ahead" hint="Keep each Trouble ahead call that moves (a new month's call, or the same month's moved by revised figures or a refitted model), with its inputs, so Outlook can show how it changed and why. Off: only the first call from each month's figures is kept, so moves inside a month are not shown."
          on={s.trouble_revisions} set={(v) => save({ trouble_revisions: v })} />
        <Toggle k="trouble_backcast" label="Back-cast earlier history" hint="Trouble ahead lines start years back, with today's model run on past months (dotted and labelled, never scored). Off: each line starts at the first real call, late November 2026."
          on={s.trouble_backcast} set={(v) => save({ trouble_backcast: v })} />
        <Toggle k="trouble_news" label="News around each change" hint="Under each change in a Trouble ahead forecast, list what happened in the country between the two calls: CrisisWatch notes, the deadliest fighting, coups, disasters, elections and news headlines. Off: only the model's inputs are shown."
          on={s.trouble_news} set={(v) => save({ trouble_news: v })} />
        <NumberField k="trouble_min_change" label="Smallest move marked" unit="percentage points" value={s.trouble_min_change} min={1} max={20} step={1}
          save={(v) => save({ trouble_min_change: v })} />
        <p className="small ink-2">Trouble ahead marks a chance that moved at least this much (deaths in fighting: by a quarter) and lists it among the biggest moves. Smaller moves are still kept and shown in each country&apos;s story.</p>
      </Sec>

      <AISettings s={s} save={save} />
      <SpottingSettings s={s} save={save} />

      <Sec id="storage-limits" title="Storage limits">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Warnings show at {s.storage_warn_pct}% and {s.storage_critical_pct}% on the <Link href="/data">Data status</Link> page, in the refresh report and as a banner.
          Nothing is ever deleted on its own; at 100% a refresh skips large downloads until you free space or raise the limit.
        </p>
        <NumberField k="disk_limit_gb" label="Whole data folder" unit="GB" value={s.disk_limit_gb} min={1} max={10000} step={1}
          note={used("disk") ? `${gb(used("disk")!.used)} used now` : undefined} save={(v) => save({ disk_limit_gb: v })} />
        <NumberField k="pictures_limit_gb" label="Pictures and cached pages" unit="GB" value={s.pictures_limit_gb} min={0.1} max={1000} step={0.5}
          note={used("pictures") ? `${gb(used("pictures")!.used)} used now` : undefined} save={(v) => save({ pictures_limit_gb: v })} />
        <NumberField k="basemap_limit_gb" label="Map files" unit="GB" value={s.basemap_limit_gb} min={0.1} max={5000} step={1}
          note={used("basemap") ? `${gb(used("basemap")!.used)} used now` : undefined} save={(v) => save({ basemap_limit_gb: v })} />
        <NumberField k="storage_warn_pct" label="Warn from" unit="% of a limit" value={s.storage_warn_pct} min={10} max={99} step={1}
          note="A banner at the top of every page, a line in the refresh report and an amber mark on Data status." save={(v) => save({ storage_warn_pct: v })} />
        <NumberField k="storage_critical_pct" label="Stronger warning from" unit="% of a limit" value={s.storage_critical_pct} min={11} max={100} step={1}
          note="The banner turns red. Kept above the first warning." save={(v) => save({ storage_critical_pct: v })} />
        <NumberField k="drive_free_warn_gb" label="Warn when the drive has less free than" unit="GB" value={s.drive_free_warn_gb} min={0} max={10000} step={5}
          note={`${used("drive") ? `${gb(used("drive")!.free ?? 0)} free now on the drive the data folder is on. ` : ""}The data folder's own limit can't help if the drive fills with other things first. Red below a quarter of this. 0: no drive warning.`}
          save={(v) => save({ drive_free_warn_gb: v })} />
        </Sec>
      <Sec id="expiry" title="Saved data kept for a time">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Some saved data is deleted once it is older than its setting allows. A banner names each one a few days before its oldest part first goes,
          so you can extend it in time; Keep as is hides that warning until you change the setting.
        </p>
        <NumberField k="expiry_warn_days" label="Warn before deleting starts" unit="days" value={s.expiry_warn_days} min={0} max={90} step={1}
          note="0: no warnings." save={(v) => save({ expiry_warn_days: v })} />
        {kept && kept.length > 0 && (
          <table className="small">
            <thead><tr><th>What</th><th>Kept</th><th>Oldest saved</th><th>Oldest goes</th><th /></tr></thead>
            <tbody>{kept.map((i) => (
              <tr key={i.key}>
                <td><Link href={i.href}>{i.label}</Link></td>
                <td>{i.keep} {i.unit}</td>
                <td>{i.oldest}</td>
                <td>{i.unit === "backups" ? "at the next backup" : i.days_left > 0 ? `${i.deletes_from} (in ${i.days_left} days)` : "now (deleting as it ages)"}</td>
                <td className="muted">{i.due ? (i.ok ? "kept as is" : "warning shown") : ""}</td>
              </tr>))}</tbody>
          </table>
        )}
        <Toggle k="problem_banner" label="Banner when a new refresh problem comes up"
          hint="Names a new failed check or download at the top of every page until you hide it or open Data status; after that it stays only in the Problems list there, and shows again only if it is fixed and later comes back. Off: no banner at all."
          on={s.problem_banner} set={(v) => save({ problem_banner: v })} />
        <Field k="todo_badge" label="Number on the Data menu" hint={{
          new: "Counts only To do items that came up since you last opened the To do page; opening it clears the number. The To do page still lists everything.",
          all: "Counts everything on the To do list, on every page, until each item is dealt with, marked done or snoozed.",
          off: "No number on the Data menu. Breaks: nothing tells you a new item needs you until you open To do.",
        }[s.todo_badge ?? "new"]}>
          <div className="seg" role="group" aria-label="Number on the Data menu">
            {([["new", "New since I looked"], ["all", "Everything"], ["off", "Off"]] as const).map(([v, t]) => (
              <button key={v} className={(s.todo_badge ?? "new") === v ? "on" : ""} aria-pressed={(s.todo_badge ?? "new") === v} onClick={() => save({ todo_badge: v })}>{t}</button>
            ))}
          </div>
        </Field>
      </Sec>

      <LookingAfter s={s} save={save} />

      <Sec id="api-access" title="API access">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The data for your own scripts, the Python client, Excel and AI assistants (MCP), at <code>/api/public/v1</code>. Only this PC and
          your home network can reach it; nothing is opened to the internet. <Link href="/api-access">Keys, examples and the log of calls</Link>
        </p>
        <Toggle k="api_public_on" label="Public API"
          hint="Off: scripts, the Python client, the MCP server and Copy API link get a message saying it is switched off. The app's own pages are not affected. From this PC no key is needed; other PCs need a key made on the API page."
          on={s.api_public_on} set={(v) => save({ api_public_on: v })} />
        <NumberField k="api_daily_limit" label="Calls a day for each key" unit="calls" value={s.api_daily_limit} min={10} max={1000000} step={100}
          save={(v) => save({ api_daily_limit: v })} />
      </Sec>

      <Sec id="find-data" title="Find data">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Search Dateno&apos;s index of open datasets (government, statistics and research portals worldwide) for topics the app
          does not hold yet. Needs a free key, DATENO_API_KEY (<Link href="/data">Data status</Link> &gt; Keys you can add). Each
          search is kept a day; files you download go to the <code>found</code> folder in the data folder.
        </p>
        <Toggle k="find_data" label="Find data"
          hint="On: Find data in the Data menu and 'Find data on this' links where a chart or search finds nothing. Off: the page, its links and the wish list on To do are hidden; nothing is asked of Dateno."
          on={s.find_data} set={(v) => save({ find_data: v })} />
      </Sec>

      <Sec id="query" title="Query">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The Query page reads plain words (&ldquo;power plants in NZ above 500 MW&rdquo;) into chips you can change. Its own word list
          comes from the data; for words it doesn&apos;t know it can ask the local AI, which may only pick real figures.
        </p>
        <Toggle k="query_ai" label="Let the local AI read unknown words"
          hint="On: when words are left over and Ollama is running, the local AI is asked which figures they mean; its picks are marked (AI). Off: such words are only listed as not used, and reading is quicker."
          on={s.query_ai} set={(v) => save({ query_ai: v })} />
      </Sec>

      <Sec id="console" title="Data console">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Ask the warehouse questions in SQL and see the answer as a table, with CSV export and saved queries. Read-only: it cannot change
          or delete anything, read other files or reach the internet. Works only on this PC, not from other devices on your network.
        </p>
        <Toggle k="data_console" label="Data console"
          hint="On: Data console appears in the Data menu. Off: the menu item is hidden and the page says it is switched off; nothing else changes."
          on={s.data_console} set={(v) => save({ data_console: v })} />
      </Sec>

      <Sec id="web-app" title="How the web app runs">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          start.bat serves a built copy of the web app: pages open faster and use less memory. update.bat builds it after each
          update (about a minute), and start.bat builds it first if the code changed since.
        </p>
        <Toggle k="web_dev_mode" label="Development mode"
          hint="On: start.bat runs the development server instead (slower pages, but code changes show without a build, and React's own warnings appear). Takes effect the next time you run start.bat."
          on={s.web_dev_mode} set={(v) => save({ web_dev_mode: v })} />
        <Toggle k="lan_view_only" label="View only for other computers on your network"
          hint="Others who open the app from another computer or phone on your network can look but not change anything: no Settings, keys, Data console, jobs, refreshes or saved calls, and the API refuses their changes. This computer is unaffected. Off: anyone on your network can change things, as before."
          on={!!s.lan_view_only} set={(v) => save({ lan_view_only: v })} />
        <label className="small setting setting-inline">Extra processes for reading{" "}
          <select value={s.api_readers} onChange={(e) => save({ api_readers: Number(e.target.value) })} aria-label="Extra processes for reading">
            <option value={0}>Off (one process, as before)</option>
            {[2, 3, 4, 6].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <span className="muted"> Copies of the API that only answer calls that read (map tiles, charts, country figures, long history), so a page&apos;s
            many calls are worked on side by side instead of taking turns. Each takes roughly 0.3 to 1 GB of memory once it has been used. The live
            collectors, jobs and everything you save stay in the main process. Off: busy pages are slower. Takes effect at the next start.bat.
            The <a href="/speed?tab=processes">Speed page</a> shows what each is doing.</span></label>
        <Toggle k="api_same_page" label="Same page, same reader"
          hint="A page's calls keep to one of those processes, which then has what that page needs in memory, unless it has clearly more waiting than another. Off: every call goes to the least busy one, and the first calls on a page can be slower because each process reads the same things for itself. Takes effect within a few seconds."
          on={s.api_same_page !== false} set={(v) => save({ api_same_page: v })} />
        <Toggle k="background_process" label="Heavy background work in a helper program"
          hint="Forecast scores, worked-out flight timetables and New Zealand's ready-made land use are worked out in a second Python program beside the API, so pages stay quick while they run (it uses a few hundred MB of memory while it works). Off: they run inside the API again, and pages can be slow while they do. Takes effect with the next job."
          on={s.background_process} set={(v) => save({ background_process: v })} />
        <Toggle k="background_wait_idle" label="Background work waits until the app is idle"
          hint="The watches' look, satellite rounds, scores and sweeps wait until nobody has clicked, typed or scrolled in the app for the minutes below, and step aside when you start again, so pages stay quick while you use them. A page left open on its own does not count as use. They still run within 3 hours on a busy day. Off: they run on their own timetables whatever you are doing, and pages can be slow while they do."
          on={s.background_wait_idle} set={(v) => save({ background_wait_idle: v })} />
        <NumberField k="background_idle_minutes" label="Idle after" unit="minutes" value={s.background_idle_minutes ?? 2} min={0} max={60} step={1}
          note="How long without a click, key or scroll counts as idle." save={(v) => save({ background_idle_minutes: v })} />
        <Toggle k="quiet_hours_on" label="Biggest rounds in quiet hours"
          hint="Field, region, zone and project watches and the worked-out flight timetables run in the hours below (this PC's clock), when the app is idle. If the PC is off then, they run at the next idle moment after a day. Breaks: their finds can be up to a day old. Off: they run on their own timetables, when the app is idle."
          on={s.quiet_hours_on} set={(v) => save({ quiet_hours_on: v })} />
        <NumberField k="quiet_hours_from" label="Quiet hours from" unit=":00" value={s.quiet_hours_from ?? 1} min={0} max={23} step={1}
          save={(v) => save({ quiet_hours_from: v })} />
        <NumberField k="quiet_hours_to" label="Quiet hours until" unit=":00" value={s.quiet_hours_to ?? 6} min={0} max={23} step={1}
          note="The same hour twice makes every hour quiet." save={(v) => save({ quiet_hours_to: v })} />
      </Sec>

      <Sec id="speed" title="Speed">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The app times every API call, page and map layer as you use it, so the <a href="/speed">Speed page</a> (Data menu) can list
          the slowest and say why. Timings stay on this PC, in var\reports\speed, a few MB a month.
        </p>
        <Toggle k="speed_record" label="Time calls, pages and map layers"
          hint="Off: nothing is timed as you use the app, and the Speed page shows only sweeps (Time everything, speed.bat and the weekly one). Takes effect within a few seconds."
          on={s.speed_record} set={(v) => save({ speed_record: v })} />
        <Toggle k="speed_queries" label="Count warehouse queries in each call"
          hint="How many queries each call runs, how long they take, and how often the same one comes again: the best clue to a slow call. Off: no query counts, so the 'why slow' guesses are thinner and the GitHub speed budget can't be checked here."
          on={s.speed_queries} set={(v) => save({ speed_queries: v })} />
        <NumberField k="speed_slow_api_s" label="An API call is slow over" unit="seconds" value={s.speed_slow_api_s} min={0.1} max={600} step={0.5}
          save={(v) => save({ speed_slow_api_s: v })} />
        <NumberField k="speed_slow_page_s" label="A page is slow over" unit="seconds" value={s.speed_slow_page_s} min={0.5} max={600} step={0.5}
          note="From opening it to the last of its data arriving." save={(v) => save({ speed_slow_page_s: v })} />
        <NumberField k="speed_slow_layer_s" label="A map layer is slow over" unit="seconds" value={s.speed_slow_layer_s} min={0.5} max={600} step={0.5}
          note="From ticking it to the map having drawn it." save={(v) => save({ speed_slow_layer_s: v })} />
        <NumberField k="speed_keep_days" label="Keep timings for" unit="days" value={s.speed_keep_days} min={1} max={365} step={1}
          note="Older days are removed; the 20 newest sweeps and 30 newest looks inside are kept." save={(v) => save({ speed_keep_days: v })} />
        <NumberField k="db_threads" label="Threads for each warehouse read" unit="threads" value={s.db_threads} min={0} max={256} step={1}
          note="How many CPU threads the app's data reads may use. A few (4) keeps the many small reads a page makes quick: with every core (0) each one spent most of its time waiting for the others, about 0.6 s per chart on this PC. Higher can make the few big scans (indicator years, the Scorecard) quicker but every chart slower. Takes effect within a few seconds."
          save={(v) => save({ db_threads: v })} />
        <NumberField k="build_memory_gb" label="Memory a rebuild may use" unit="GB" value={s.build_memory_gb} min={0} max={1024} step={1}
          note="The most memory the database holds while a refresh or update.bat rebuilds the data; Python needs about 3 GB more. Past it, the rebuild works from disk: slower, not bigger. Too low (under about 8) and a rebuild can fail for lack of memory; the app then keeps the data it had. 0 switches the limit off, and a rebuild may take up to 80% of the PC's memory. Takes effect at the next rebuild."
          save={(v) => save({ build_memory_gb: v })} />
        <Toggle k="memory_record" label="Note the memory each refresh and build uses"
          hint="The most memory in use per source, build step and the work after a build, DuckDB's share, and the lowest free memory on the PC, shown on Data status > Refreshes; a few KB a run in var\reports\memory, kept 90 days. Off: no memory is shown there, and no note when a run uses far more than usual or leaves the PC short. Takes effect at the next run."
          on={s.memory_record} set={(v) => save({ memory_record: v })} />
      </Sec>

      <MapDetail s={s} save={save} />
      <MapPictures s={s} save={save} />

      <Sec id="places" title="Places">
        <Toggle k="places_fetch" label="Metro and rail, universities, big companies, hospitals and military bases" hint="Nine Wikidata queries every four weeks during .\refresh.bat. They fill the Transport, universities and companies card on country and city pages and six map layers. Switching off keeps what is stored."
          on={s.places_fetch} set={(v) => save({ places_fetch: v })} />
        <Toggle k="map_hospitals_all" label="Show every hospital" hint="The Hospitals layer shows every hospital from every list below, small ones and those with no bed count too. Switch off to show only hospitals with at least the beds below. Takes effect at once."
          on={s.map_hospitals_all !== false} set={(v) => save({ map_hospitals_all: v })} />
        <NumberField k="map_hospital_beds" label="Hospitals on the map: at least" unit="beds" value={s.map_hospital_beds} min={0} max={10000} step={50}
          note="With 'Show every hospital' off: hospitals this size or bigger. 0 shows every hospital with a bed count."
          save={(v) => save({ map_hospital_beds: v })} />
        <Toggle k="map_hospitals_unsized" label="... and also hospitals with no bed count" hint="With 'Show every hospital' off: adds hospitals no list gives a bed count for."
          on={s.map_hospitals_unsized} set={(v) => save({ map_hospitals_unsized: v })} />
        <h3>More hospital lists</h3>
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Wikidata knows mostly the famous hospitals, so the Hospitals layer adds other lists and counts a hospital once where two lists
          share it. The layer&apos;s <a href="/layers/hospitals?tab=coverage">Coverage tab</a> shows where it is still thin.
        </p>
        <Toggle k="hospitals_osm_fetch" label="OpenStreetMap hospitals and official hospital counts" hint="healthsites.io's country files on the Humanitarian Data Exchange (about 500 MB, every three months), plus the WHO's hospitals per person and typed-in national counts used by the Coverage tab. Switching off keeps what is stored."
          on={s.hospitals_osm_fetch} set={(v) => save({ hospitals_osm_fetch: v })} />
        <Toggle k="hospitals_overture_fetch" label="Overture hospitals" hint="Hospitals from Overture Maps' places, read from its public files for the countries below, every six months. Strong where business listings are (India, Indonesia, Latin America), weak in China. Neighbouring countries share the cost: South and East Asia together read about 1.5 GB. Switching off keeps what is stored."
          on={s.hospitals_overture_fetch} set={(v) => save({ hospitals_overture_fetch: v })} />
        <TextField k="hospitals_overture_countries" label="Overture hospitals: countries" value={s.hospitals_overture_countries} placeholder="IND,IDN,BGD,PAK,VNM,PHL,THA,MYS,BRA,MEX,..."
          note="Three-letter codes, comma separated. Empty: India, Indonesia, Bangladesh, Pakistan, Vietnam, the Philippines, Thailand, Malaysia, Brazil, Mexico, Colombia, Peru, Argentina, Nigeria, Egypt, Kenya, South Africa, Türkiye and Iran. Hospitals of neighbours inside a country's box are kept too."
          save={(v) => save({ hospitals_overture_countries: v })} />
        <NumberField k="hospitals_overture_confidence" label="Overture hospitals: least confidence" value={s.hospitals_overture_confidence} min={0} max={1} step={0.05}
          note="Overture's own confidence that a place is real and open, 0 to 1. Lower adds more, and more mistakes (offices and clinics filed as hospitals)."
          save={(v) => save({ hospitals_overture_confidence: v })} />
        <Toggle k="hospitals_national_fetch" label="Official hospital lists" hint="Brazil's CNES register and the WHO's list of public health facilities in sub-Saharan Africa (hospitals only), every three months, plus any list you save in var\manual\national_hospitals (a CSV or Excel sheet with name, latitude and longitude; then .\load.bat national_hospitals). Switching off keeps what is stored."
          on={s.hospitals_national_fetch} set={(v) => save({ hospitals_national_fetch: v })} />
      </Sec>

      <Sec id="long-history" title="Long history">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The <a href="/long">Long history</a> page, the Map&apos;s &quot;World in year&quot; layer and each country&apos;s Long view card.
          Switching a source off keeps what is stored; the views then show what was last loaded.
        </p>
        <Toggle k="history_borders_fetch" label="Borders of states and empires (Cliopatria)" hint="One 46 MB download from GitHub, checked twice a year during .\refresh.bat, stored at about 15 MB. Off: no new borders; age of empires, who ruled where, empire maps and World in year keep the last ones (or stay empty)."
          on={s.history_borders_fetch} set={(v) => save({ history_borders_fetch: v })} />
        <Toggle k="ohm_states_fetch" label="OpenHistoricalMap's list of countries and empires (exact dates, Wikidata links)" hint="One query a month to OpenHistoricalMap's own query server, names and dates only (about 14 MB). Off: the border lines still draw, but the coverage strip on the history year bar and the links and versions on a border's card keep the last list (or are missing)."
          on={s.ohm_states_fetch} set={(v) => save({ ohm_states_fetch: v })} />
        <Toggle k="history_ohm" label="History maps: OpenHistoricalMap's border lines and names" hint="Country and empire borders as OpenHistoricalMap's volunteers map them, dated to the day, drawn from its online map tiles as you look (nothing stored). Strong from about 1700, patchy before. Off: the Map's history mode and World in year show only Cliopatria's states (the Borders of the time (OpenHistoricalMap) layer still works when ticked)."
          on={s.history_ohm} set={(v) => save({ history_ohm: v })} />
        <label className="small setting setting-inline">History maps&apos; borders{" "}
          <select value={s.history_border_source} onChange={(e) => save({ history_border_source: e.target.value as typeof s.history_border_source })} aria-label="History maps' borders">
            <option value="both">Both: Cliopatria colours with OpenHistoricalMap lines on top</option>
            <option value="cliopatria">Cliopatria only (no OpenHistoricalMap lines)</option>
            <option value="ohm">OpenHistoricalMap only (no Cliopatria colours, weapons colouring or state cards)</option>
          </select></label>
        <label className="small setting setting-inline">OpenHistoricalMap inner borders (provinces, states){" "}
          <select value={s.history_ohm_inner} onChange={(e) => save({ history_ohm_inner: e.target.value as typeof s.history_ohm_inner })} aria-label="Inner borders">
            <option value="zoom">From zoom 4</option><option value="always">Always (busy zoomed out)</option><option value="off">Off</option>
          </select></label>
        <label className="small setting setting-inline">OpenHistoricalMap date on today&apos;s map{" "}
          <select value={s.history_ohm_date} onChange={(e) => save({ history_ohm_date: e.target.value as typeof s.history_ohm_date })} aria-label="Date within the year">
            <option value="month">The month bar&apos;s month</option><option value="july">1 July of the month bar&apos;s year</option>
          </select> <span className="muted">History mode always uses 1 July of the Then year.</span></label>
        <label className="small setting setting-inline">OpenHistoricalMap lines on{" "}
          <select value={s.history_ohm_where} onChange={(e) => save({ history_ohm_where: e.target.value as typeof s.history_ohm_where })} aria-label="Where OpenHistoricalMap lines show">
            <option value="both">The Map&apos;s history mode and Long history&apos;s World map by year</option><option value="then">The Map&apos;s history mode only</option>
          </select></label>
        <Toggle k="history_series_fetch" label="Long-run figures (population since 10,000 BC, Maddison GDP, literacy...)" hint="Nine chart files from Our World in Data every three months. Off: the long charts, reach back, then and now and the eight factors keep the last figures."
          on={s.history_series_fetch} set={(v) => save({ history_series_fetch: v })} />
        <Toggle k="history_events_fetch" label="Events far back and rulers (Wikidata) and NOAA's earthquakes, eruptions and tsunamis" hint="Sixteen Wikidata queries a month, one after another (wars, battles, plagues, treaties; famous buildings, cities founded, religions, writing; rulers), and about 50 small NOAA pages every three months. Off: the events on long charts, empire cards and World in year maps keep the last ones."
          on={s.history_events_fetch} set={(v) => save({ history_events_fetch: v })} />
        <NumberField k="history_event_min_links" label="Events shown: articles in at least" unit="Wikipedias" value={s.history_event_min_links} min={5} max={200} step={5}
          note="Higher shows only the best-known wars, battles, plagues and treaties. NOAA's hazards have no article count and always show. Takes effect at once."
          save={(v) => save({ history_event_min_links: v })} />
        <Toggle k="history_events_on_charts" label="Events as marks on the long charts" hint="Plagues, famines, wars and big disasters as marks on People since 10,000 BC. Off: the line only."
          on={s.history_events_on_charts} set={(v) => save({ history_events_on_charts: v })} />
        <NumberField k="history_map_window" label="World in year maps: events from" unit="years either side" value={s.history_map_window} min={1} max={500} step={5}
          note="Dots for events and beginnings this many years before and after the year shown, fainter the further away. The kinds are picked above each World in year map."
          save={(v) => save({ history_map_window: v })} />
        <NumberField k="history_map_labels" label="World in year maps: names written on" unit="best-known dots" value={s.history_map_labels} min={0} max={50} step={1}
          note="The rest show their name on hover. More names crowd the map; during Play at most five."
          save={(v) => save({ history_map_labels: v })} />
        <Toggle k="history_map_rulers" label="World in year maps: rulers of the biggest states under the map" hint="Kings, queens, emperors and others from Wikidata (articles in 25+ Wikipedias). Off: no strip; the ruler still shows when you hover a state."
          on={s.history_map_rulers} set={(v) => save({ history_map_rulers: v })} />
        <NumberField k="history_map_rulers_most" label="Rulers strip: states" unit="states" value={s.history_map_rulers_most} min={1} max={30} step={1}
          note="The biggest states that year with a known ruler." save={(v) => save({ history_map_rulers_most: v })} />
        <Toggle k="history_map_places" label="World in year maps: castles, forts, palaces, pā and historic places standing that year" hint="Coloured by kind, grey once a ruin, gone once demolished; places with no known building year show only on today's map unless the next switch is on. Off: no castles on World in year maps; the Castles layer still works."
          on={s.history_map_places} set={(v) => save({ history_map_places: v })} />
        <Toggle k="history_map_undated" label="... also places with no known building year, drawn faint" hint="Most of the New Zealand Heritage List and many other places have no known building year, so a past year's map cannot tell whether they stood then. Off (the default): they are left out of past years and the History here card counts them apart; they always show on today's map. Also in Map > Layers > History mode."
          on={!!s.history_map_undated} set={(v) => save({ history_map_undated: v })} />
        <Toggle k="history_map_nations" label="World in year maps: North American nations (Comanche, Cherokee, Lakota and others)" hint="About 20 nations typed into the app with rough years, drawn paler than Cliopatria's states because their borders were never fixed lines: the outline of their Native Land Digital territory when that is loaded, else a circle around their home. Off: World in year shows Cliopatria's states only."
          on={s.history_map_nations !== false} set={(v) => save({ history_map_nations: v })} />
        <Toggle k="first_peoples_fetch" label="First peoples: land handed over, peoples, reservations and reserves" hint="Royce's 752 US land cessions 1784-1894 (US Forest Service), D-PLACE's Ethnographic Atlas (about 1,300 peoples and how they lived), US reservations and trust lands (Census, with ACS income and poverty when the Census key is set) and Canada's reserves (Natural Resources Canada); about 40 MB once a year. Off before the first read: no Native land handed over, Peoples and how they lived or Reservations and reserves map layers, and History here has no Land and treaties figures."
          on={s.first_peoples_fetch !== false} set={(v) => save({ first_peoples_fetch: v })} />
        <Toggle k="native_land_fetch" label="Traditional territories, languages and treaties (Native Land Digital)" hint="Native Land Digital's outlines, mostly the Americas and Australia (about 60 MB once a month). Needs a free key (NATIVE_LAND_API_KEY, under Keys). Their own words: not official or legal boundaries. Off, or no key: no Traditional territories, Indigenous languages or Treaties map layers, and the typed-in nations are drawn as circles."
          on={s.native_land_fetch !== false} set={(v) => save({ native_land_fetch: v })} />
        <Toggle k="historic_places_fetch" label="Castles, forts, palaces, pā, the NZ Heritage List and China's protected sites (Wikidata)" hint="Seven Wikidata queries a month, one after another, about 70 MB in all (about 21,000 castles, forts, palaces and cathedrals in 3+ Wikipedias, every place on the New Zealand Heritage List and about 7,000 temples, tombs, ancient sites and other places on China's national and provincial lists), plus 13 Chinese Wikipedia pages for the eras China's places are listed under. Off: the Castles layer and World in year keep the last ones."
          on={s.historic_places_fetch} set={(v) => save({ historic_places_fetch: v })} />
        <Toggle k="historic_sites_fetch" label="Their outlines and visiting details (OpenStreetMap)" hint="Read through Overpass like the power plant grounds: 10-degree squares, ten seconds apart, at most 20 minutes a refresh, New Zealand first, until the world is read; then each square once a year. It stops at the first refusal and carries on next time. Off: no new outlines or opening hours; a clicked place may still read its own outline from OpenStreetMap."
          on={s.historic_sites_fetch} set={(v) => save({ historic_sites_fetch: v })} />
        <NumberField k="historic_min_links" label="Castles shown outside New Zealand: articles in at least" unit="Wikipedias" value={s.historic_min_links} min={3} max={100} step={1}
          note="Higher shows only the better-known castles and palaces. Every place on the New Zealand Heritage List always shows. Takes effect at once."
          save={(v) => save({ historic_min_links: v })} />
        <Toggle k="historic_photos" label="Photos of historic places from Wikimedia Commons" hint="When you open a castle's card, the photos in its Commons category are listed with the dates they were taken (one request, kept 30 days); the pictures load from Commons as you look. Off: only photos listed before show."
          on={s.historic_photos} set={(v) => save({ historic_photos: v })} />
        <Toggle k="history_map_weapons" label="World in year maps: colour states by the weapons they had (Weapons then)" hint="Stone and wood up to nuclear, from Seshat where it codes the state, else estimated from its region's dates and drawn paler. The same choice as Colour by on the map. Off: states coloured by empire."
          on={s.history_map_weapons} set={(v) => save({ history_map_weapons: v })} />
        <Toggle k="peoples_fetch" label="Peoples and cultures where no state is recorded (historical-basemaps)" hint="29 small map files from GitHub (about 32 MB), drawn by volunteers, twice a year; kept at about 1.5 MB. GPL-3.0. Off: the history maps keep the last ones, or leave that land blank."
          on={s.peoples_fetch} set={(v) => save({ peoples_fetch: v })} />
        <Toggle k="history_map_peoples" label="History maps: show peoples and cultures" hint="Soft-edged areas with names in italics under the states, up to 1900: approximate, never a border. Fainter where colonies came later. Off: land with no recorded state stays blank on the Map's history mode and the World map by year."
          on={s.history_map_peoples} set={(v) => save({ history_map_peoples: v })} />
        <Toggle k="roman_roads_fetch" label="Roman roads (Itiner-e)" hint="One 78 MB download from Zenodo, checked once a year. CC BY 4.0. Off: the Old trade routes layer keeps the last roads, or draws five simplified lines instead."
          on={s.roman_roads_fetch} set={(v) => save({ roman_roads_fetch: v })} />
        <Toggle k="history_map_voyages" label="Old trade routes: also the great voyages" hint="Ten voyages (Zheng He, Columbus, Magellan, Cook and others) as dotted lines within 10 years of the Then year. Off: the layer shows trade routes only; Long history still has the voyages."
          on={s.history_map_voyages} set={(v) => save({ history_map_voyages: v })} />
        <Toggle k="seshat_military_fetch" label="Weapons through time: which states had which weapons (Seshat)" hint="Seshat's public API, 16 warfare variables (bronze, iron, crossbows, mail, guns, warships…) for about 375 states, 100 records a page a second apart (about 64 pages), twice a year. Data CC BY-NC-SA 4.0. Off: Long history > Weapons and Weapons then keep the last ones; with none, every state is estimated from its region."
          on={s.seshat_military_fetch} set={(v) => save({ seshat_military_fetch: v })} />
        <NumberField k="wikipedia_empires_daily" label="Wikipedia pages for empires, dynasties, voyages and map events per day" unit="pages" value={s.wikipedia_empires_daily} min={0} max={500} step={5}
          note="A page is read when its card is first opened (or an event on a World in year map is clicked) and kept for a month. 0 stops new reads (stored pages still show)."
          save={(v) => save({ wikipedia_empires_daily: v })} />
      </Sec>

      <Sec id="relationships" title="Relationship scan">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          After each refresh the scan tests pairs of figures for moving together, which comes first, and whether the link
          holds after allowing for income and time. Results are on the <a href="/relationships">Relationships</a> page.
          Changes here take effect at the next refresh (or run <code>worldmodel-data scan</code>).
        </p>
        <Toggle k="relations_scan" label="Look for relationships after each refresh" hint="About two minutes with the indicators switched on. Switching off keeps the last scan."
          on={s.relations_scan} set={(v) => save({ relations_scan: v })} />
        <Toggle k="relations_only_new" label="Only when there are new figures" hint="Skips the scan when no figure or event it reads has changed since the last scan, and the scan settings are the same. When some have changed, only the pairs that include a changed figure are tested again and the rest keep their numbers from last time. Switched off, every refresh tests every pair again (5 to 15 minutes). Run worldmodel-data scan --force to test every pair once."
          on={s.relations_only_new} set={(v) => save({ relations_only_new: v })} />
        <Field k="relations_indicators" label="Indicators scanned" hint="Every indicator means about 1,400 and some million pairs: hours of work, so raise the time limit and leave it overnight.">
          <div className="seg" role="group" aria-label="Indicators scanned">
            {([["on", "Those switched on (about 7,000 pairs)"], ["all", "Every indicator (overnight)"]] as const).map(([v, label]) => (
              <button key={v} className={s.relations_indicators === v ? "on" : ""} aria-pressed={s.relations_indicators === v}
                onClick={() => save({ relations_indicators: v })}>{label}</button>
            ))}
          </div>
        </Field>
        <NumberField k="relations_min_countries" label="Countries a pair needs" value={s.relations_min_countries} min={5} max={200} step={1}
          save={(v) => save({ relations_min_countries: v })} />
        <NumberField k="relations_min_years" label="Years of data per country" value={s.relations_min_years} min={5} max={60} step={1}
          save={(v) => save({ relations_min_years: v })} />
        <NumberField k="relations_max_minutes" label="Time limit" unit="minutes" value={s.relations_max_minutes} min={1} max={1440} step={1}
          note="The scan stops here and keeps what it has done."
          save={(v) => save({ relations_max_minutes: v })} />
        <NumberField k="relations_fdr" label="Chance finds allowed" unit="share" value={s.relations_fdr} min={0.001} max={0.25} step={0.01}
          note="The false discovery rate: 0.05 means about 1 in 20 reported links may be chance. Lower is stricter."
          save={(v) => save({ relations_fdr: v })} />
      </Sec>

      <Sec id="sectors" title="Sectors">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The <a href="/sectors">Sectors</a> page follows one industry across the globe: who mines or grows it, who
          processes it, where it is shipped and what it sells for. Trade comes from CEPII BACI, one large download.
        </p>
        <Toggle k="sectors_trade_fetch" label="Download trade by product (BACI)" hint="About 2 GB, checked every four months during .\refresh.bat; only the years you keep are stored (about 1 GB in the warehouse from 2005). Switching off keeps what is stored."
          on={s.sectors_trade_fetch} set={(v) => save({ sectors_trade_fetch: v })} />
        <NumberField k="sectors_trade_from" label="Trade kept from" unit="year" value={s.sectors_trade_from} min={1995} max={2030} step={1}
          note="BACI starts in 1995. Earlier years make the warehouse bigger; the change shows at the next refresh."
          save={(v) => save({ sectors_trade_from: v })} />
        <Toggle k="big_mines_fetch" label="Named mines by metal" hint="A refresh reads the open mine production database (1 MB, twice a year) and Wikidata's mines (one query a month), merged with the mines typed in by hand and any GEM iron ore or coal tracker saved in var\manual. Off: not read, so map layer Big mines and Sectors > Mines show only what is already stored."
          on={s.big_mines_fetch} set={(v) => save({ big_mines_fetch: v })} />
        <Toggle k="fields_fetch" label="Oil and gas fields" hint="A refresh reads Norway's (Sodir) and the UK's (NSTA) fields with their outlines and yearly output, MBIE's New Zealand reserves and outlook, and Wikidata's fields (one query a month), merged with the giants typed in by hand and GEM's extraction tracker if saved in var\manual. Off: not read, so map layers Big oil and gas fields and Oil and gas field outlines and Sectors > Fields show only what is already stored."
          on={s.fields_fetch} set={(v) => save({ fields_fetch: v })} />
        <Toggle k="plants_fetch" label="Steel and cement plants" hint="Loading reads GEM's steel and cement plant trackers saved by hand in var\manual. Off: not read, so map layers Steel plants and Cement plants and the plant lists on the steel and cement sector pages show only what is already stored."
          on={s.plants_fetch} set={(v) => save({ plants_fetch: v })} />
        <Toggle k="industry_sites_fetch" label="Steel, cement and oil and gas grounds" hint="A refresh reads the grounds of steel works, cement works and oil and gas sites from OpenStreetMap (Overpass, 10-degree squares, up to 20 minutes a refresh, New Zealand first). Off: not read, so the outlines drawn with Steel plants and Cement plants when zoomed in stay as they are."
          on={s.industry_sites_fetch} set={(v) => save({ industry_sites_fetch: v })} />
      </Sec>

      <Sec id="internet" title="Internet speeds">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Speeds come from Ookla&apos;s open Speedtest files, one for fixed broadband and one for mobile each quarter since 2019.
          Each is 200 to 400 MB; it is read, summed by country and deleted, so only a few kilobytes are kept.
        </p>
        <Toggle k="internet_speeds_fetch" label="Download internet speeds (Ookla)" hint="Read every four weeks during .\refresh.bat, newest quarters first. Switching off keeps what is stored."
          on={s.internet_speeds_fetch} set={(v) => save({ internet_speeds_fetch: v })} />
        <NumberField k="internet_speeds_from" label="Speeds kept from" unit="year" value={s.internet_speeds_from} min={2019} max={2030} step={1}
          note="Ookla's open data starts in 2019. Older quarters are read at later refreshes."
          save={(v) => save({ internet_speeds_from: v })} />
        <NumberField k="internet_speeds_per_refresh" label="Files read in one refresh" value={s.internet_speeds_per_refresh} min={1} max={60} step={1}
          note="All of 2019 to now is about 55 files (about 15 GB to download once). 8 a refresh is about 2.5 GB."
          save={(v) => save({ internet_speeds_per_refresh: v })} />
      </Sec>

      <Sec id="climate" title="Climate">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The <a href="/climate">Climate</a> page and the Climate section on country pages. Most sources are small files read at each refresh.
        </p>
        <Toggle k="climate_fetch" label="Download climate data" hint="Our World in Data emissions and climate charts, NOAA gases and El Niño, NASA temperatures, storm tracks (about 30 MB), disaster alerts and the World Bank projections. Switching off keeps what is stored."
          on={s.climate_fetch} set={(v) => save({ climate_fetch: v })} />
        <NumberField k="climate_storms_from" label="Storm tracks kept from" unit="year" value={s.climate_storms_from} min={1980} max={2030} step={1}
          note="Earlier years make the map slower. The change shows at the next refresh."
          save={(v) => save({ climate_storms_from: v })} />
        <Toggle k="climate_live_map" label="Live disaster alerts on the Storms tab" hint="Reads the alerts out now from GDACS when the tab opens, at most every 15 minutes."
          on={s.climate_live_map} set={(v) => save({ climate_live_map: v })} />
        <Toggle k="hazards_live" label="Live fires, heatwaves and coral bleaching on the map" hint="When one of those map layers is on, reads NASA FIRMS (fires, every 3 hours), Open-Meteo (5-day forecasts for about 600 big cities, every 6 hours) and NOAA Coral Reef Watch (daily). Off: those three layers and the country card's line about them stay empty."
          on={s.hazards_live} set={(v) => save({ hazards_live: v })} />
        <Toggle k="weather_warnings" label="Weather warnings now (map layer)" hint="While the map's Weather warnings now layer is on, reads MetService's warnings for New Zealand and the WMO's list of every weather service's warnings (Severe Weather Information Centre), every 15 minutes; each warning file is read once. Off: the layer stays empty."
          on={s.weather_warnings} set={(v) => save({ weather_warnings: v })} />
        <label className="small setting setting-inline">Warnings shown outside New Zealand{" "}
          <select value={s.weather_warnings_min} onChange={(e) => save({ weather_warnings_min: e.target.value as typeof s.weather_warnings_min })} aria-label="Smallest weather warning shown">
            <option value="moderate">Moderate and worse (many; slower to read the first time)</option>
            <option value="severe">Severe and extreme</option>
            <option value="extreme">Extreme only</option>
          </select> <span className="muted">New Zealand's own warnings and watches always show.</span></label>
        </Sec>
      <Sec id="weather" title="Weather">
        <Toggle k="weather_maps" label="Weather layers on the map" hint="While a layer in the map's Weather group is on: NOAA's GFS forecast (downloaded to this PC every 6 hours), RainViewer's rain radar, NASA's satellite clouds, and a place's forecast from the source below when you click the map. Off: the Weather layers stay empty and city pages show no Forecast card."
          on={s.weather_maps} set={(v) => save({ weather_maps: v })} />
        <label className="small setting setting-inline">Forecast model for the maps{" "}
          <select value={s.weather_model} onChange={(e) => save({ weather_model: e.target.value as typeof s.weather_model })} aria-label="Forecast model for the maps">
            <option value="gfs">NOAA GFS (a new run every 6 hours; detail below)</option>
            <option value="ecmwf">ECMWF IFS open data (often the most accurate; 0.25°, twice a day, about 170 MB a run)</option>
          </select> <span className="muted">Changing it downloads the other model&apos;s latest run. ECMWF forecasts are CC BY 4.0.</span></label>
        <label className="small setting setting-inline">Forecast map detail (GFS){" "}
          <select value={s.weather_detail} onChange={(e) => save({ weather_detail: e.target.value as typeof s.weather_detail })} aria-label="Forecast map detail">
            <option value="1p00">1° squares (about 100 km), about 2.5 MB a day of forecast</option>
            <option value="0p50">0.5° squares (about 50 km), about 10 MB a day of forecast</option>
            <option value="0p25">0.25° squares (about 25 km), about 40 MB a day of forecast</option>
          </select> <span className="muted">One run is kept (two while a new one downloads). Changing this downloads a new run.</span></label>
        <NumberField k="weather_days" label="Forecast days for the maps" unit="days" value={s.weather_days} min={1} max={10} step={1}
          note="3-hourly steps. More days: a bigger download every 6 hours."
          save={(v) => save({ weather_days: v })} />
        <label className="small setting setting-inline">Forecast for a place (map click, city pages){" "}
          <select value={s.weather_point} onChange={(e) => save({ weather_point: e.target.value as typeof s.weather_point })} aria-label="Forecast for a place">
            <option value="open_meteo">Open-Meteo (best model for each place, chance of rain, local times)</option>
            <option value="met_norway">MET Norway (yr.no)</option>
          </select></label>
        <Toggle k="weather_waves" label="Waves and swell on the map" hint="While the Waves or Swell layer is on, downloads NOAA's wave model (WAVEWATCH III, 0.25°, every 6 hours, about 120 MB a run; one run kept). Off: those two layers stay empty."
          on={s.weather_waves} set={(v) => save({ weather_waves: v })} />
        <Toggle k="weather_air" label="Air quality" hint="The map's Air quality layer (about 600 big cities, every 3 hours) and the air line on forecast cards, from Open-Meteo's CAMS forecast. Off: both stay empty."
          on={s.weather_air} set={(v) => save({ weather_air: v })} />
        <Toggle k="weather_skill" label="Score the forecast models" hint="Every 6 hours while the app runs, stores 8 models' forecasts for the next two days in 77 key cities and what then happened (airport weather reports, Open-Meteo where there are none): a few requests a round, a few MB a month. Off: Forecast accuracy, the Best forecast model layer and the forecast card's best-model line stop updating."
          on={s.weather_skill} set={(v) => save({ weather_skill: v })} />
      </Sec>

      <Sec id="nature" title="Nature and pollution">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The <a href="/climate?tab=zones">Climate zones</a> and <a href="/climate?tab=nature">Nature</a> tabs, the <a href="/pollution">Pollution</a> page and the
          Climate zones, Pollution and Nature cards on country pages. Switching a source off keeps what is stored; the pages then show what was last loaded.
          Air pollution deaths, ocean plastic, wildlife and threatened species charts come with Our World in Data and the World Bank (Climate and the main refresh).
        </p>
        <Toggle k="nature_zones_fetch" label="Climate zones (Köppen-Geiger, Beck et al. 2023)" hint="One download of about 1 GB from figshare, read once and cut to about 20 MB of 0.1° grids. Off before the first read: no zones map, no country zone breakdown and no city twins."
          on={s.nature_zones_fetch} set={(v) => save({ nature_zones_fetch: v })} />
        <label className="small setting setting-inline">Emissions path for future climate zones and city twins{" "}
          <select value={s.zones_scenario} onChange={(e) => save({ zones_scenario: e.target.value })} aria-label="Emissions path">
            <option value="ssp126">Low emissions (SSP1-2.6)</option><option value="ssp245">Middle (SSP2-4.5)</option><option value="ssp585">Very high (SSP5-8.5)</option>
          </select> <span className="muted">Each card can switch path too; this is where they start.</span></label>
        <Toggle k="nature_climate_extras_fetch" label="Berkeley Earth temperatures, PSMSL tide gauges and ND-GAIN" hint="About 200 small country files every three months, one 1 MB zip and one small zip twice a year. Off: no Berkeley Earth temperature series beside NASA's, no tide gauge map layer, no adaptation readiness scores."
          on={s.nature_climate_extras_fetch} set={(v) => save({ nature_climate_extras_fetch: v })} />
        <Toggle k="nature_pollution_fetch" label="UN SDG water and protected nature areas" hint="Seven series from the UN SDG database every three months. Off: no treated wastewater, water quality, water stress, Red List Index (UN) or key nature areas protected."
          on={s.nature_pollution_fetch} set={(v) => save({ nature_pollution_fetch: v })} />
        <Toggle k="nature_species_fetch" label="Invasive species, IUCN Red List and EPPO pests" hint="About 200 small GBIF requests twice a year; IUCN (twice a year) and EPPO (every three months) only once their free keys are in .env. Off: no introduced species counts, no named threatened species, no watched pests by country."
          on={s.nature_species_fetch} set={(v) => save({ nature_species_fetch: v })} />
        <Toggle k="nature_protected_fetch" label="Protected areas (World Database on Protected Areas)" hint="About 900 MB twice a year, deleted once the areas of 10 km² or more (and every area in New Zealand) are taken out, about 150 MB kept. Off: no protected areas map on the Recovering view."
          on={s.nature_protected_fetch} set={(v) => save({ nature_protected_fetch: v })} />
      </Sec>

      <Sec id="ports" title="Ports and sea lanes">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Ports, chokepoints, airports, rivers, waterways, undersea cables and pipelines for the Transport page, the map&apos;s Transport and trade layers and the
          country cards. Air, rail, port and tourism figures from the World Bank come with the main refresh whatever these say. Switching off keeps what is stored.
        </p>
        <Toggle k="transport_ports_fetch" label="Ports, chokepoints and shipping lanes" hint="IMF PortWatch weekly (ports, chokepoints, ships a day since 2019, port calls a month), the World Port Index twice a year and the shipping lanes once a year. Off: no chokepoint charts or events, no port layers or port calls by country."
          on={s.transport_ports_fetch} set={(v) => save({ transport_ports_fetch: v })} />
        <Toggle k="port_goods_fetch" label="Goods by port" hint="What goes through each port, by kind of goods and partner country: Stats NZ (about 28 MB a year, cut down as it arrives), Eurostat for Europe's main ports, the UK's PORT0499 table, US ports from the Census API (needs CENSUS_API_KEY) and Australia's top ten ports (BITRE). Checked once a month. Off: no Goods by port tab."
          on={s.port_goods_fetch} set={(v) => save({ port_goods_fetch: v })} />
        <Toggle k="port_weather_fetch" label="Weather at ports" hint="Each port's daily strongest gust, rain and highest waves since 2019 from Open-Meteo's history (free, no key), to set slow weeks beside the weather. Your key countries' ports first, then the world's busiest. Open-Meteo allows about 10,000 calls a day, so a refresh uses up to 3,000 and the first fill back to 2019 takes about two weeks of daily refreshes. Off: Port pressure puts no weeks down to gales, swell or rain."
          on={s.port_weather_fetch} set={(v) => save({ port_weather_fetch: v })} />
        <NumberField k="port_weather_ports" label="Ports with weather" unit="ports" value={s.port_weather_ports} min={0} max={400} step={10}
          note="A refresh fills about 55 port-years, so 100 ports take about two weeks to fill back to 2019; each port keeps about 150 KB." save={(v) => save({ port_weather_ports: v })} />
        <Toggle k="port_strikes_acled" label="Port strikes from ACLED" hint="Besides the big strikes typed in, find port workers' strikes in ACLED's protests within 20 km of a port. Needs ACLED on. Off: only the typed-in list."
          on={s.port_strikes_acled} set={(v) => save({ port_strikes_acled: v })} />
        <Toggle k="strike_watch" label="Strike watch" hint="Transport > Strike watch: port labour agreements, when they end and a rough strike chance. Off: the tab says it is off; nothing is fetched for it either way."
          on={s.strike_watch} set={(v) => save({ strike_watch: v })} />
        <Toggle k="risk_watch" label="Port watch and Sea lane watch" hint="Transport > Port pressure and Sea: where each port and lane stands, a rough chance of a disrupted week (ships 25% under normal) in the next 30 days and its likely impact, worked out from what is stored. Off: the tables are hidden."
          on={s.risk_watch} set={(v) => save({ risk_watch: v })} />
        <Toggle k="risk_watch_forecast" label="Weather forecast in Port watch" hint="Reads Open-Meteo's free 7-day forecast (gusts, rain and waves) for the ports that have weather history, a few calls at a time, kept 3 hours. Off: forecast weather is left out of the chance."
          on={s.risk_watch_forecast} set={(v) => save({ risk_watch_forecast: v })} />
      </Sec>
      <Sec id="ships-now" title="Ships now">
        <Toggle k="live_ships" label="Ships now (map layer)" hint="Ships from aisstream.io (needs a free AISSTREAM_API_KEY in Settings > Keys). Off: the layer stays empty and nothing is collected."
          on={s.live_ships} set={(v) => save({ live_ships: v })} />
        <Toggle k="ships_collect" label="Collect ships in the background" hint="While the app runs, keep one aisstream.io connection open for the area below and save every ship's position (moving ships every 10 minutes, still ones hourly) and details in var\live\ships, so the map shows ships at once, has a time slider and draws a ship's path, and the Ships and planes page lists them. Off: ships are only listened to for the area in view while the layer is on, and nothing is saved."
          on={s.ships_collect} set={(v) => save({ ships_collect: v })} />
        <label className="small setting setting-inline">Collect ships for{" "}
          <select value={s.ships_area} onChange={(e) => save({ ships_area: e.target.value as typeof s.ships_area })} aria-label="Where ships are collected">
            <option value="world">The whole world, all the time (the default; 50 MB or more a day)</option>
            <option value="pacific">New Zealand, Australia and the South Pacific (about 1 to 3 MB a day)</option>
          </select></label>
        <NumberField k="ships_world_every_hours" label="Whole-world snapshot every" unit="hours" value={s.ships_world_every_hours} min={0} max={168} step={1}
          note="With the South Pacific area: also listen to the whole world for 10 minutes this often, so the map and the time slider have ships everywhere (as at the last snapshot). The one aisstream connection widens to the world for that time, then goes back; the first snapshot is half an hour after the app starts. 0: none."
          save={(v) => save({ ships_world_every_hours: v })} />
        <NumberField k="ships_quiet_days" label="Show quiet ships for" unit="days" value={s.ships_quiet_days} min={0} max={60} step={1}
          note="Ships not heard for a while stay on the map, faded, for up to this long: moved on along their way by sea to the port they named at their last speed when that port is known, else where they were last heard. Their positions are estimates. 0: a ship leaves the map 20 minutes after it was last heard."
          save={(v) => save({ ships_quiet_days: v })} />
        <div id="keep-ships" />
        <NumberField k="ships_keep_days" label="Keep saved ships for" unit="days" value={s.ships_keep_days} min={1} max={3650} step={1}
          note="Older days of positions are deleted, and ships not seen in that time drop out of the table. Up to 3650 (ten years). Collecting the whole world all the time takes about 50 MB or more a day (18 GB or more a year), so a long keep counts against the storage limit; the estimate below uses the days saved so far."
          save={(v) => save({ ships_keep_days: v })} />
        <KeepEstimate path="/api/v1/live/ships/status" keep={s.ships_keep_days} limitGb={s.disk_limit_gb} />
        <Toggle k="openwaters_ships" label="Ships from Open Waters AIS too" hint="Also take ships from Open Waters AIS (openwaters.io, free, no key), which merges the AISHub volunteer network, aisstream.io and the Norwegian and Finnish coast feeds. It fills areas aisstream hears badly: about 500 ships in the Persian Gulf against a handful from aisstream. Ships from both are merged by their MMSI (the newer report wins), and the map note credits Open Waters, as it asks. Works without an aisstream key too. Off: aisstream only, and Open Waters is never asked."
          on={s.openwaters_ships} set={(v) => save({ openwaters_ships: v })} />
        <label className="small setting setting-inline">Ask Open Waters for{" "}
          <select value={s.openwaters_areas} onChange={(e) => save({ openwaters_areas: e.target.value as typeof s.openwaters_areas })} aria-label="Where Open Waters is asked">
            <option value="gaps">The Gulf, Arabian Sea, Red Sea, Gulf of Aden and eastern Mediterranean every few minutes, plus the map view when zoomed in (the default)</option>
            <option value="view">Only the map view, when zoomed in</option>
          </select> <span className="muted">Open Waters answers at most 10 × 10 degrees at a time without an account, so a view bigger than about six of those is not asked (zoom in).</span></label>
        <NumberField k="openwaters_every_minutes" label="Ask Open Waters for those areas every" unit="minutes" value={s.openwaters_every_minutes} min={2} max={120} step={1}
          note="Each time is about a dozen requests, one a second. Ships heard there are saved like the rest when ships are collected."
          save={(v) => save({ openwaters_every_minutes: v })} />
        <Toggle k="openwaters_history" label="Fill in ship history from Open Waters" hint="Open Waters keeps every ship's past positions for up to a year. Once a minute, one cargo ship or tanker heard in the last two days gets its last days (30 unless set below, or the days of ships kept, if fewer) saved where nothing was saved here, and its port calls from before collecting began added to its schedule (which the on-time and port delay figures use). Each ship again after a week. Also a ship card's Past track asks for it. Needs Collect ships. Off: only what was heard here is saved."
          on={s.openwaters_history} set={(v) => save({ openwaters_history: v })} />
        <NumberField k="openwaters_history_per_day" label="Fill in at most" unit="ships a day" value={s.openwaters_history_per_day} min={0} max={1440} step={10}
          note="One request each. 0: none in the background (a ship card's Past track still asks)."
          save={(v) => save({ openwaters_history_per_day: v })} />
        <NumberField k="openwaters_history_days" label="Fill in each ship's last" unit="days" value={s.openwaters_history_days} min={1} max={365} step={1}
          note="Open Waters keeps about a year. One answer holds at most 1000 positions, so a longer span gives a coarser track: 30 days is a position about every 45 minutes, a year about every 9 hours. Never more than the days of ships kept."
          save={(v) => save({ openwaters_history_days: v })} />
        <Toggle k="openwaters_history_nz" label="New Zealand waters first" hint="Ships of every kind last placed in New Zealand waters (fishing boats, ferries and tugs too, not only cargo ships and tankers) are filled in before the rest, and again every 3 days instead of every week, so gaps in their tracks around New Zealand get closed sooner. They count toward the ships a day above. Off: only cargo ships and tankers, newest heard first."
          on={s.openwaters_history_nz} set={(v) => save({ openwaters_history_nz: v })} />
        <FillHistoryButton />
        <Toggle k="ship_size_by_length" label="Size ships by length" hint="On the map, draw each ship's shape bigger the longer the ship (from the length it sends: boats up to about 60 m at the usual size, a 200 m ship one and a half times and a 400 m container ship twice as big). Ships that haven't sent their length are drawn at the usual size. Off: every ship the same size. Turn the Ships layer off and on again to see the change."
          on={s.ship_size_by_length} set={(v) => save({ ship_size_by_length: v })} />
        <Toggle k="ships_thin" label="Thin out ships when zoomed out" hint="Zoomed out (below about the size of a region), the map gets one ship per small square instead of every ship stacked on top of each other: a sanctioned one first, then one heard lately, then the longest. The map loads faster and stays smooth. Gives up: when zoomed out, ships close together show as one, and the map's count says how many are hidden. Zoom in, click a ship, or use the Ships table to see every ship and all its details. Off: every ship is sent at every zoom (up to 4,000)."
          on={s.ships_thin} set={(v) => save({ ships_thin: v })} />
      </Sec>
      <Sec id="ship-schedules" title="Ship schedules, services and owners">
        <Toggle k="ship_schedules" label="Cargo ship schedules" hint="For cargo and container ships: keep every ETA and destination they send and every port call seen, learn each ship's route, and say whether it is on time (Ships table, a ship's Schedule part, Live › Schedules). Needs ships collected. Off: nothing new is kept and the On time? column stays empty."
          on={s.ship_schedules} set={(v) => save({ ship_schedules: v })} />
        <Toggle k="port_lists_fetch" label="Port arrival lists" hint="Read the ports' public arrival lists every hour (Auckland, Tauranga, Port Chalmers, Port Botany, Sydney Harbour, Newcastle, Port Kembla, Melbourne, Hong Kong, and Singapore with its free key SG_OCEANSX_API_KEY) and keep each booking and every change to it. Off: on-time is measured against the line's schedule or the ship's own ETA only."
          on={s.port_lists_fetch} set={(v) => save({ port_lists_fetch: v })} />
        <Toggle k="carrier_schedules" label="Shipping lines' schedules" hint="Ask Maersk, Hapag-Lloyd and CMA CGM (with their free keys in Settings › Keys: MAERSK_CONSUMER_KEY, HLAG_CLIENT_ID + HLAG_CLIENT_SECRET, CMACGM_API_KEY) for the planned port calls of their ships seen in the last two days, at most 30 an hour. Off: they aren't asked."
          on={s.carrier_schedules} set={(v) => save({ carrier_schedules: v })} />
        <NumberField k="schedules_keep_days" label="Keep schedules for" unit="days" value={s.schedules_keep_days} min={7} max={800} step={1}
          note="ETA history, port calls (the learned routes need a few months) and port bookings older than this are dropped."
          save={(v) => save({ schedules_keep_days: v })} />
        <Toggle k="ship_services" label="Learn shipping services" hint="From the port calls kept above, learn each container line's loop of ports (the same ports in the same order, a ship every week or so) once a ship has sailed every leg of it twice, every 6 hours. Then fill the gaps free AIS leaves: calls a ship probably made where it wasn't heard, its likely next calls, and the likely way by sea across gaps in its track, all marked estimated with a chance (Live › Services, a ship's card, a port's history, the map). It grows slowly as more calls are seen. Off: nothing is learned and no estimates are shown; what was learned is kept."
          on={s.ship_services} set={(v) => save({ ship_services: v })} />
        <NumberField k="services_keep_days" label="Keep port calls for learning services for" unit="days" value={s.services_keep_days} min={90} max={3650} step={1}
          note="A small file (about 30 bytes a call). Longer means more rounds seen and firmer services; services no ship has sailed for this long are dropped."
          save={(v) => save({ services_keep_days: v })} />
        <Toggle k="ship_owners_gfw" label="Ship owners: Global Fishing Watch" hint="Opening a ship's details asks Global Fishing Watch (free GFW_API_TOKEN in Settings > Keys, non-commercial use) for its registered owners, flag history and authorisations, kept 30 days. Strongest for fishing boats and their carriers. Off: that part of the details is left out."
          on={s.ship_owners_gfw} set={(v) => save({ ship_owners_gfw: v })} />
        <Toggle k="ship_owners_wikidata" label="Ship owners: Wikidata and photos" hint="Opening a ship's details asks Wikidata (no key, one small query per ship, kept 30 days) for its builder, operator, owner and year, and Wikimedia Commons for up to 6 freely licensed photos filed under its IMO number, with credits. Only ships with an IMO number; well-known ones have the most. Off: those parts are left out."
          on={s.ship_owners_wikidata} set={(v) => save({ ship_owners_wikidata: v })} />
        <Toggle k="ship_owners_equasis" label="Ship owners: Equasis link" hint="A ship's details link to Equasis (free sign-in), which has owners and managers for nearly every merchant ship; its terms forbid automated reading, so it is only a link. Off: no link."
          on={s.ship_owners_equasis} set={(v) => save({ ship_owners_equasis: v })} />
      </Sec>
      <Sec id="planes" title="Planes now and saved planes">
        <Toggle k="live_planes" label="Planes now (map layer)" hint="While the map's Planes now layer is on, the server asks OpenSky Network for the planes in the area in view, at most once a minute (400 requests a day without an account, more with an API client in .env). Off: the layer stays empty."
          on={s.live_planes} set={(v) => save({ live_planes: v })} />
        <Toggle k="plane_emergencies" label="Plane emergencies" hint="Planes squawking 7700 (emergency), 7600 (radio failure) or 7500 (hijack) get a red ring on the Planes now and Military planes layers, and each one heard is written once to var\live\emergencies.jsonl so the Ships and planes page can list the last week's. Most end in an ordinary landing. Off: no rings and nothing written."
          on={s.plane_emergencies} set={(v) => save({ plane_emergencies: v })} />
        <Toggle k="emergency_checks" label="...check each emergency and find what became of it" hint="Each emergency OpenSky reports is asked of adsb.lol straight away (one plane per request), adsb.lol's lists of planes squawking 7700, 7600 and 7500 are read every 3 minutes, and for emergencies a second source backs up the route (adsbdb) and OpenSky's flight record (needs an OpenSky API client) are looked up once. Aviation Herald's front page is read every 6 hours to match reports. Off: none of these are asked, so most one-off readings (very often false) can't be told from real ones, and outcomes come only from positions saved here."
          on={s.emergency_checks} set={(v) => save({ emergency_checks: v })} />
        <Toggle k="gps_jamming" label="GPS interference (planes)" hint="While the app runs, asks adsb.lol every half hour for the planes in about 25 circles (the Baltic, Black Sea, eastern Mediterranean, Middle East, Korea, New Zealand and Australia, and the area in view while the layer is on) and counts, per hexagon and day, how many report poor GPS accuracy. Kept 30 days in var\live\gpsjam (a few MB). Off: nothing is asked and the GPS interference layer stays empty."
          on={s.gps_jamming} set={(v) => save({ gps_jamming: v })} />
        <Toggle k="planes_collect" label="Save planes" hint="Every plane OpenSky sends the map is saved (a position every 4 minutes each, in var\live\planes), so the time slider, plane paths and the Planes table keep planes that have landed or left the view; what was looked up about a plane (route, aircraft, path) is kept too and not asked again. Planes are only fetched while the Planes layer is open, so it grows only then: a whole-world view open all day is roughly 150 MB that day, about 30 MB once compacted overnight. Off: only the last answer is shown."
          on={s.planes_collect} set={(v) => save({ planes_collect: v })} />
        <label className="small setting setting-inline">Colour planes on the map by{" "}
          <select value={s.plane_colour_by ?? "kind"} onChange={(e) => save({ plane_colour_by: e.target.value as typeof s.plane_colour_by })} aria-label="Colour planes on the map by">
            <option value="kind">Kind (airliner, light plane, helicopter…)</option>
            <option value="height">Height (orange low, green, blue, purple high)</option>
            <option value="speed">Speed over the ground</option>
            <option value="climb">Climbing, level or descending</option>
          </select> <span className="muted">Also on the map, under the live layers&apos; status. Military planes follow it too.</span></label>
        <Toggle k="plane_path_by_height" label="Colour a clicked plane's path by height" hint="The path drawn behind a clicked plane goes from orange (low) through green and blue to purple (high), using the height OpenSky saved at each point. Off: the path is one orange line. Paths drawn from the positions saved here (when OpenSky has none) are always one colour."
          on={s.plane_path_by_height} set={(v) => save({ plane_path_by_height: v })} />
        <Toggle k="plane_photos" label="Photos of a clicked plane" hint="Shows photos of the plane you click, from planespotters.net (by its hex code or registration, with the photographer named and linked, as they ask), else from Wikimedia Commons. Asked once per plane and kept 30 days. Off: no photos, and nothing is asked of either site."
          on={s.plane_photos} set={(v) => save({ plane_photos: v })} />
        <Toggle k="planes_world" label="Planes from the whole world" hint="While the app runs, ask OpenSky for every plane in the world every 60 minutes (every 5 with a free OpenSky API client in Settings > Keys) and save them, so planes build up from everywhere even with the map closed. Each whole-world request uses 4 of OpenSky's daily credits (about 400 anonymous, 4,000 with a client); it is skipped when fewer than half the credits for the rest of the day are left, so the map comes first. Off: only the map's view is fetched, while the Planes layer is on."
          on={s.planes_world} set={(v) => save({ planes_world: v })} />
        <Toggle k="planes_types" label="Plane types and flags" hint="Download the free aircraft database tar1090 uses (about 600,000 aircraft, 9 MB, again once a month, into var\live\planes) so each plane gets its type (Boeing 737-800, Robinson R-44), registration and a map shape by type, even when it sends no category; the flag comes from the country that issued its transponder address. Off: shapes only from what the plane sends (most say nothing), no registration."
          on={s.planes_types} set={(v) => save({ planes_types: v })} />
        <Toggle k="planes_logos" label="Airline logos" hint="Show an airline's logo beside its planes (zoomed in on the map, and in the Planes table and card), fetched once per airline from a public collection on GitHub (github.com/Jxck-S/airline-logos) and kept in var\live\planes\logos. Logos belong to the airlines; for identification only. Off: no logos and nothing fetched."
          on={s.planes_logos} set={(v) => save({ planes_logos: v })} />
        <Toggle k="planes_badges" label="Flags beside planes on the map" hint="When the map is zoomed in to about a country's size, each plane gets its flag beside the shape (airliners also their logo, under Airline logos); badges that would overlap are left out. Also a tickbox under Planes in the map's Layers panel. Off: no flags on the map."
          on={s.planes_badges} set={(v) => save({ planes_badges: v })} />
        <div id="keep-planes" />
        <NumberField k="planes_keep_days" label="Keep saved planes for" unit="days" value={s.planes_keep_days} min={1} max={3650} step={1}
          note="Older days of plane positions are deleted. Up to 3650 (ten years); a long keep counts against the storage limit, and the estimate below uses the days saved so far."
          save={(v) => save({ planes_keep_days: v })} />
        <KeepEstimate path="/api/v1/live/planes/status" keep={s.planes_keep_days} limitGb={s.disk_limit_gb} />
        <NumberField k="flight_lookups_month" label="Flight schedule look-ups a month" unit="look-ups" value={s.flight_lookups_month} min={0} max={100000} step={10}
          note="Opening a plane's card asks AeroDataBox (free AERODATABOX_API_KEY in Settings > Keys) for its flight's published times, delay, terminal and gate; each flight is kept 20 minutes while flying (12 hours once landed), so opening it again asks nothing. Every answer is also saved for good in var\live\planes\flight_history, so the card shows how late the same flight was on earlier days. The free plan allows 600 units a month and a look-up uses about 2, so 250 stays inside it. When the month's number is reached, the card says so until next month. 0: off, no look-ups."
          save={(v) => save({ flight_lookups_month: v })} />
        <Toggle k="flight_fares" label="Seat prices for a plane's route" hint="Opening a plane's card asks Travelpayouts (free TRAVELPAYOUTS_TOKEN in Settings > Keys) for the cheapest fares people found on Aviasales for that route this month, in NZD, kept 12 hours and saved for good in var\live\planes\flight_history (the card shows the cheapest seen before). These are fares seen in recent searches, not a live price for a seat on that flight. Off: only the Google Flights, Skyscanner and Aviasales links show."
          on={s.flight_fares} set={(v) => save({ flight_fares: v })} />
        <Toggle k="live_military_planes" label="Military planes now (map layer)" hint="While the map's Military planes now layer is on, the server asks adsb.lol (volunteer receivers, no key) for military planes, at most once a minute, and keeps those in the area in view. Many military flights do not broadcast, so it is never the whole picture. Off: the layer stays empty."
          on={s.live_military_planes} set={(v) => save({ live_military_planes: v })} />
      </Sec>
      <Sec id="routes" title="Routes flown and timetables">
        <Toggle k="routes_flown" label="Routes flown" hint="Once a day, ask OpenSky for its list of every flight the day before (12 requests from its flights allowance, which is separate from the planes one; the full list needs your OpenSky API client in Settings › Keys). Each flight has the airport it left and the one it landed at. Used for the map's Routes flown layer, Transport › Routes, a plane's Recent flights, and the airport busy hours below (which then ask nothing of their own). The first time, the last 14 days are filled in while the allowance lasts. Kept in var\live\flights, about 1 to 2 MB a day. Off: nothing new is fetched, and the busy hours go back to two requests per airport per day."
          on={s.routes_flown} set={(v) => save({ routes_flown: v })} />
        <NumberField k="air_change_hours" label="How far by air: time per change of plane" unit="hours" value={s.air_change_hours} min={0} max={12} step={0.5} note="Transport › How far by air adds this to each trip for every change of plane, on top of flying time and half an hour per flight for take-off and landing." save={(v) => save({ air_change_hours: v })} />
        <Toggle k="routes_long_flights" label="… long flights too" hint="OpenSky's list of every flight only holds flights that start and end inside the two hours asked, so flights over two hours (nearly every long international flight, such as Auckland to Sydney or Los Angeles) are missing from it. With this on, each airport on the busy-hours list below is also asked for the whole day's departures and arrivals (two requests an airport a day from the same flights allowance, about 100 to 400 depending on the list), and the flights missing from the list are added. Days already saved over the last two weeks are filled in while the allowance lasts. Off: routes, airport cards and busy hours show mostly short, domestic flights."
          on={s.routes_long_flights} set={(v) => save({ routes_long_flights: v })} />
        <NumberField k="routes_keep_days" label="Keep routes flown for" unit="days" value={s.routes_keep_days} min={30} max={3650} step={30}
          note="Older days are deleted. Two years is about 1 GB."
          save={(v) => save({ routes_keep_days: v })} />
        <Toggle k="inferred_schedules" label="Worked-out timetables" hint="Some countries (China first) publish no airport timetables we can read, but their planes are seen taking off and landing. With this on, a flight number seen leaving an airport at about the same time on most days is taken to be a regular service: its usual local time, weekdays, the airport at the other end, airline, plane and rough seats, each with how sure that is (high, medium, low). The airport card's Worked-out timetable shows it for any airport (a check against airports whose timetables are known). Knowledge grows slowly: the learned countries' flights are copied out of each day's list and kept as long as routes flown, and a few extra asks a day (below) fill in their other airports a week at a time. Kept in var\live\flights\timetables (well under 1 MB a day). Not published schedules: times are when the plane was first or last seen, and fares, passengers and cancellations can't be worked out. Off: nothing new is learned; airports outside the learned countries still work theirs out from the saved days."
          on={s.inferred_schedules} set={(v) => save({ inferred_schedules: v })} />
        <TextField k="inferred_countries" label="… countries learned" value={s.inferred_countries} placeholder="CHN"
          note="Three-letter codes, comma separated (for example CHN,PRK,IRN,RUS). Their airports get the extra asks and their flights are kept apart. Changing it copies the saved days again on the next round."
          save={(v) => save({ inferred_countries: v })} />
        <NumberField k="inferred_asks_day" label="… extra asks a day" unit="asks" value={s.inferred_asks_day} min={0} max={2000} step={10}
          note="OpenSky asks for a learned airport's whole-day arrivals or departures (from the same flights allowance as Routes flown, which always goes first; they wait while fewer than 800 are left). A week of one airport is 7 to 14 asks, so 100 a day covers China's 200 or so airports in about two months, then starts again. 0: only the flights already in the daily list."
          save={(v) => save({ inferred_asks_day: v })} />
      </Sec>
      <Sec id="cityinside" title="Inside a city">
        <Toggle k="city_suburbs_fetch" label="Suburbs in the city view" hint="When you open a city's Inside the city page the first time, read its suburbs and their 2023 census figures (New Zealand: Stats NZ's SA2 areas, a few seconds and under 1 MB a city; England and Wales: the ONS's MSOAs). Kept 90 days in var\cities\suburbs. Off: suburbs already read still show; no new city gets them."
          on={s.city_suburbs_fetch} set={(v) => save({ city_suburbs_fetch: v })} />
        <Field k="map_city3d_colour" label="Cities you can open in 3D: edge colour and size" hint="For the main map's layer of that name (Layers > Cities): each city's edge in this colour, only cities of at least this many people (New Zealand and Britain, where the city view has suburb figures, always show once zoomed in), with or without names.">
          <City3dPick />
        </Field>
        <Toggle k="city_skyline" label="Buildings from far out" hint="Map tiles only carry buildings close in, so the first time you open a city's view the app reads the map detail's close-in tiles within 10 km of its centre once (about 20 MB read, under a minute) and keeps its buildings 8 m or taller (about 1 MB for Auckland, kept 90 days in var\cities\skyline). Off: buildings only stand up once you zoom right in."
          on={s.city_skyline} set={(v) => save({ city_skyline: v })} />
        <Toggle k="city_building_kinds" label="Buildings coloured by what they are" hint="In the city view, your browser reads Overture Maps' open building tiles (from tiles.overturemaps.org, only the pieces for the part of the city you look at) to colour each building as a home, flats, shop, office, factory, school, hospital and so on, mostly from OpenStreetMap's tags, with their heights. The app looks once a week for Overture's newest release. Off: buildings are coloured by height only, from the map detail."
          on={s.city_building_kinds} set={(v) => save({ city_building_kinds: v })} />
        <Toggle k="road_speeds" label="Live road speeds (New Zealand)" hint="Read the open file behind NZTA's Journey Planner map: the speed now on about 500 stretches of motorway and state highway (Auckland, Wellington, Hamilton, Tauranga, Queenstown and Napier among them; none in Christchurch or Dunedin). While the app runs it learns one usual week each of term time, school holidays and the Christmas break (06:00 to 21:59, about 0.5 GB of downloads a week, once), then makes only a few random checks a day (about 140 MB a month). A day that looks odd is left alone and left out, as are public holidays; when half of the last ten checked days were odd, that kind of week is learned again. Kept in var\congestion\speeds, about 1 MB a week learned. Off: nothing is read, so the city view keeps the usual speeds it has, without a live view, and hours not learned stay empty."
          on={s.road_speeds} set={(v) => save({ road_speeds: v })} />
        <NumberField k="road_speeds_every_min" label="… while learning a week, read every" unit="minutes" value={s.road_speeds_every_min} min={5} max={120} step={5}
          note="While a city view is open they are read about every four minutes whatever this says. 30 minutes halves the learning downloads; each hour then rests on two readings instead of three or four."
          save={(v) => save({ road_speeds_every_min: v })} />
        <NumberField k="road_speeds_checks" label="… after that, random checks" unit="a day" value={s.road_speeds_checks} min={0} max={16} step={1}
          note="Each is about 1.2 MB. 0: no checks, so odd days and lasting changes go unnoticed and the usual speeds stay as first learned."
          save={(v) => save({ road_speeds_checks: v })} />
        <Toggle k="cam_counts" label="Count vehicles in all of a city's cameras (New Zealand)" hint="Lets you start, from a New Zealand city's Inside the city page, counting the vehicles in every NZTA traffic camera within reach (82 in Auckland), on this PC's processor. Like the road speeds it learns one usual week each of term time, school holidays and the Christmas break, in daylight only, then makes a few random checks a day; a day that looks odd is left alone and left out, as are public holidays. In Auckland, learning takes about an hour of counting and 200 MB of downloads a day, the checks after it about 8 minutes and 25 MB. It carries on after a restart until you press Stop there. Kept in var\cities\camcounts, about 10 MB a day while learning. Off: nothing is counted, and what it has learned stays on show."
          on={s.cam_counts} set={(v) => save({ cam_counts: v })} />
        <NumberField k="cam_counts_every_min" label="… while learning a week, go round the cameras every" unit="minutes" value={s.cam_counts_every_min} min={10} max={120} step={5}
          note="Every 30 minutes gives each hour two pictures from each camera. More often steadies the hourly figures, and takes that much more counting and downloading."
          save={(v) => save({ cam_counts_every_min: v })} />
        <NumberField k="cam_counts_checks" label="… after that, random checks" unit="a day" value={s.cam_counts_checks} min={0} max={14} step={1}
          note="Each check is one round of the cameras. None: odd days and changes are not noticed, and the usual weeks stay as they were learned."
          save={(v) => save({ cam_counts_checks: v })} />
        <Toggle k="cam_counts_skip_unclear" label="… leave out pictures spoiled by rain or mist" hint="Far fewer vehicles can be made out behind drops or mist on a camera's glass (about 40% against 65% in clear pictures, checked by eye), so a wet hour would look quieter than it was. Each picture is compared with what its own camera usually shows, and the spoiled ones are left out, as when NZTA says a camera is down. A camera whose glass is always dirty is not noticed. Off: every picture counts, also those already kept, and wet hours look too quiet. Turning it on again leaves them out again; nothing is lost either way."
          on={s.cam_counts_skip_unclear} set={(v) => save({ cam_counts_skip_unclear: v })} />
        <Toggle k="cam_trial" label="Camera counting trial" hint="Lets you start, from a New Zealand city's Inside the city page, a short trial that reads a few NZTA traffic camera pictures every few minutes and counts the vehicles in them on this PC's processor (the model is downloaded once to var\models). No picture is read while the sun is down, as headlights can't be counted. It only runs after you press Start, ends by itself, and shows what it used (pictures, downloads, counting time, disk). Off: the trial can't be started and a running one does not carry on after a restart."
          on={s.cam_trial} set={(v) => save({ cam_trial: v })} />
        <NumberField k="cam_trial_cameras" label="… cameras, picked at random in the city" unit="cameras" value={s.cam_trial_cameras} min={1} max={20} step={1} save={(v) => save({ cam_trial_cameras: v })} />
        <NumberField k="cam_trial_hours" label="… runs for" unit="hours" value={s.cam_trial_hours} min={1} max={168} step={1} save={(v) => save({ cam_trial_hours: v })} />
        <NumberField k="cam_trial_every_min" label="… a picture of each camera every" unit="minutes" value={s.cam_trial_every_min} min={5} max={120} step={1} save={(v) => save({ cam_trial_every_min: v })} />
        <Toggle k="cam_trial_close" label="… look closely" hint="Look at each whole picture and then at nine enlarged pieces of it, with a larger model (62 MB, downloaded once). Checked by eye on 36 daylight pictures of Auckland's motorways, it found about 59% of the vehicles a person can make out, against 12% the quick way, for about 50 times the counting work (a few seconds a picture). Off: the quick way, with the 9 MB model on the whole picture only. Used from the next trial you start; the two ways' counts are never mixed."
          on={s.cam_trial_close} set={(v) => save({ cam_trial_close: v })} />
      </Sec>
      <Sec id="congestion" title="Congestion: airports, roads and trains">
        <Toggle k="airport_hours_fetch" label="Airport busy hours" hint="Once a day, count each airport's arrivals and departures of the days just gone (from the Routes flown list when that is on, else two OpenSky requests per airport) and count them by the airport's local hour (Transport › Congestion, and the map's Airport busy hours layer). Every New Zealand airport with scheduled flights and the large airports of Australia and the UK: about 50 airports, two requests each a day, two seconds apart, using your OpenSky API client when set in Settings › Keys. Kept in var\congestion\airports. Off: nothing new is counted."
          on={s.airport_hours_fetch} set={(v) => save({ airport_hours_fetch: v })} />
        <Toggle k="airport_hours_world" label="… the world's busiest airports too" hint="Also count the world's 100 or so busiest airports, the US's busiest among them (about 150 in all, three times the requests). Off: only NZ and the large airports of Australia and the UK."
          on={s.airport_hours_world} set={(v) => save({ airport_hours_world: v })} />
        <Toggle k="airport_gates_fetch" label="Airport gates and stands" hint="Once a month, count the gates and aircraft stands OpenStreetMap has mapped within a few kilometres of each of those airports (Overpass, 25 airports a question, ten seconds apart). Counts are only as good as the mapping. Off: the columns stay empty."
          on={s.airport_gates_fetch} set={(v) => save({ airport_gates_fetch: v })} />
        <Toggle k="airport_delays_fetch" label="Airport delays" hint="Once a week, EUROCONTROL's open files for European airports (flights a day, arrival delay held on the ground for want of airport capacity, extra taxi-out and holding time, by month; about 10 MB a year) and, when you open a US airport, the FAA's airport status now (ground stops, delay programmes). Off: neither is read."
          on={s.airport_delays_fetch} set={(v) => save({ airport_delays_fetch: v })} />
        <Toggle k="road_counts_fetch" label="Road traffic counts" hint="Once a week, roadside counts from NZTA (every state highway site, daily totals), England's National Highways WebTRIS (about 300 motorway and A-road sites, hourly, with speeds) and Transport for NSW (hourly, with TFNSW_API_KEY). The first read takes a while (about a year of NZ days). Kept in var\congestion\roads. Off: nothing new is read."
          on={s.road_counts_fetch} set={(v) => save({ road_counts_fetch: v })} />
        <Toggle k="road_traffic_live" label="Road traffic now (map layer)" hint="With a free TOMTOM_API_KEY in Settings › Keys, the map's Road traffic now layer shows TomTom's live traffic flow (roads coloured by speed against free flow), fetched only while the layer is on. TomTom's free terms allow showing the tiles, not keeping them, so nothing is saved. Off: the layer stays empty."
          on={s.road_traffic_live} set={(v) => save({ road_traffic_live: v })} />
        <Toggle k="trains_live" label="Trains now (map layer)" hint="Trains in Auckland (AT_API_KEY), Wellington (METLINK_API_KEY) and Sydney (TFNSW_API_KEY), all free keys, read from the operators' live feeds every 30 seconds while the layer is on, coloured by minutes late. Off: the layer stays empty."
          on={s.trains_live} set={(v) => save({ trains_live: v })} />
        <Toggle k="trains_collect" label="Save train positions" hint="Keep reading the train feeds while the app runs (not just while the map is open) and save each train's position every 30 seconds, so a train's path for the day can be shown and lateness by line and by hour builds up on Transport › Congestion. About 2 MB a day per city. Off: trains are read only while the layer is on, and nothing is saved."
          on={s.trains_collect} set={(v) => save({ trains_collect: v })} />
        <div id="keep-trains" />
        <NumberField k="trains_keep_days" label="Keep saved train positions for" unit="days" value={s.trains_keep_days} min={1} max={3650} step={1}
          note="Older days of train positions are deleted; lateness by line is kept as long. Up to 3650 (ten years), at about 2 MB a day per city."
          save={(v) => save({ trains_keep_days: v })} />
      </Sec>
      <Sec id="networks" title="Airports, rivers, rail, cables, borders and heritage">
        <Toggle k="transport_air_fetch" label="Airports and airport traffic" hint="OurAirports (one 12 MB file every three months) and Eurostat passengers and freight by airport. Off: no airports layer and no busiest airports; files you save by hand still load."
          on={s.transport_air_fetch} set={(v) => save({ transport_air_fetch: v })} />
        <Toggle k="transport_waterways_fetch" label="Inland waterways and river freight" hint="The US National Waterway Network and OpenStreetMap (Europe's classed waterways and about 30 big rivers, one query at a time, ten seconds apart, once a year), and Eurostat river freight. Off: no waterways layer and no river freight figures."
          on={s.transport_waterways_fetch} set={(v) => save({ transport_waterways_fetch: v })} />
        <Toggle k="rivers_fetch" label="Rivers and river basins (HydroSHEDS)" hint="About 700 MB downloaded once (nine regions), cut to rivers of 1 m³/s and up (0.1 m³/s in New Zealand), named from Natural Earth, and whole basins, roughly 300 MB kept. Off before the first read: no rivers or basins layers and no basins on country cards."
          on={s.rivers_fetch} set={(v) => save({ rivers_fetch: v })} />
        <Toggle k="railways_fetch" label="Railways (Natural Earth)" hint="The world's main and through railway lines, intercity and freight, about 40 MB once a year. Off: no Railways map layer."
          on={s.railways_fetch} set={(v) => save({ railways_fetch: v })} />
        <Toggle k="rail_freight_fetch" label="Freight trains in Australia (National Freight Data Hub)" hint="Freight trains and tonnes over each stretch of the ARTC network in the latest twelve months, by kind of train, with average speed: about 15 MB, checked every three months, no key. Off: no Freight trains map layer."
          on={s.rail_freight_fetch} set={(v) => save({ rail_freight_fetch: v })} />
        <Toggle k="us_fetch" label="US states and counties" hint="Population, income, GDP, prices, jobs, house prices, votes, health and energy for the 50 states, DC and about 3,100 counties (Census, BEA, FRED, BLS, FHFA, MIT Election Lab, County Health Rankings, EIA), and their outlines: about 150 MB at first, checked monthly. Income and the other survey figures need a free CENSUS_API_KEY (Settings > Keys). Off: no new US region figures; what is stored stays."
          on={s.us_fetch} set={(v) => save({ us_fetch: v })} />
        <Toggle k="cables_fetch" label="Undersea cables (TeleGeography)" hint="The cable map monthly, and each cable's owners and landing countries read once, 150 at a time, two seconds apart. Off: no cables layer and no cables on country cards."
          on={s.cables_fetch} set={(v) => save({ cables_fetch: v })} />
        <Toggle k="sea_borders_fetch" label="Sea borders: economic zones and flight regions" hint="Marine Regions' maritime boundary lines and zone list (about 50 MB, twice a year) and VATSIM's flight information region outlines (3 MB, every three months). Off: no economic zones or flight regions layers and no sea area figures; what is stored stays."
          on={s.sea_borders_fetch} set={(v) => save({ sea_borders_fetch: v })} />
        <Toggle k="undersea_names_fetch" label="Undersea mountains, ridges and trenches (GEBCO)" hint="The official list of about 5,400 named shapes on the sea floor (seamounts, ridges, trenches, canyons and more) with their lines and outlines: about 2 MB twice a year, no key. Off before the first read: no Undersea mountains, ridges and trenches map layer; what is stored stays. The Sea floor depth and Depth lines layers are read from the internet as you look and don't need this."
          on={s.undersea_names_fetch} set={(v) => save({ undersea_names_fetch: v })} />
        <Toggle k="natural_earth_fetch" label="Natural Earth extras (names, peaks, lakes, ice, roads, ferries, disputed areas)" hint="Natural Earth's public domain map sets: names of ranges, deserts and seas, peaks, lakes, glaciers and ice shelves, reefs, salt flats, main roads, ferry routes, disputed areas, parts of countries, the lines of latitude, and small islands added to the country shapes; about 85 MB once a year, no key. Off before the first read: those 13 map layers stay empty, small islands are not added, and Borders as seen by (Settings > Map detail) can't be used; what is stored stays."
          on={s.natural_earth_fetch} set={(v) => save({ natural_earth_fetch: v })} />
        <Toggle k="timezones_fetch" label="Time zones" hint="Every time zone's outline, out at sea too (timezone-boundary-builder, about 50 MB twice a year, about 5 MB kept). Local times and daylight saving are worked out on your computer, so they are always current. Off before the first read: no Time zones map layer."
          on={s.timezones_fetch} set={(v) => save({ timezones_fetch: v })} />
        <Toggle k="borders_then_fetch" label="Borders of the time (CShapes)" hint="Every state's borders month by month from 1886 to 2019, colonies too (CShapes 2.0, ETH Zurich and GIGA; about 26 MB once a year). Off before the first read: no Borders of the time map layer, and Alliances and blocs draws members on today's borders."
          on={s.borders_then_fetch} set={(v) => save({ borders_then_fetch: v })} />
        <Toggle k="sea_ice_map_fetch" label="Sea ice on the map (NSIDC outlines)" hint="Where the sea ice was each month since November 1978, Arctic and Antarctic, and the 1981-2010 middle ice edge (NSIDC Sea Ice Index): about 2,300 small files the first time, a short pause between each, then two a month. Off: no Sea ice map layer; the sea ice totals on Climate > Sea ice don't need it."
          on={s.sea_ice_map_fetch} set={(v) => save({ sea_ice_map_fetch: v })} />
        <Toggle k="tourism_fetch" label="UNESCO World Heritage sites" hint="One XML list twice a year. Off: no heritage sites layer or counts."
          on={s.tourism_fetch} set={(v) => save({ tourism_fetch: v })} />
        <NumberField k="transport_min_deaths" label="Air, sea and rail accidents from" unit="deaths" value={s.transport_min_deaths} min={0} max={100000} step={1}
          note="Smaller accidents stay off the charts, the Events page and the Transport page (they are still stored). Wikidata gives those of 5 deaths or more."
          save={(v) => save({ transport_min_deaths: v })} />
      </Sec>
      <Sec id="energy-net" title="Power plants, pipelines and grid">
        <Toggle k="power_fetch" label="Power plants, power lines and refineries" hint="WRI's Global Power Plant Database (10 MB, twice a year), gridfinder's power lines (700 MB downloaded once, about 150 MB kept) and EIA's US refinery files with the crude each refinery imports (a few MB every three months). Off before the first read: no power plants, power lines or refineries layers, and no US cargo chart on the Oil sector page."
          on={s.power_fetch} set={(v) => save({ power_fetch: v })} />
        <Toggle k="power_sites_fetch" label="Power plant grounds (OpenStreetMap)" hint="The outline of every power plant OpenStreetMap maps, with its kind (coal, gas, nuclear, hydro, solar, wind...), capacity and operator, read through Overpass one 20° square at a time, ten seconds apart: 40 squares a month (New Zealand, Australia, the UK and the US first), the whole world in about four refreshes, then each square again after a year. Stops at the first refusal and carries on next time. Off: no new outlines; what is stored stays."
          on={s.power_sites_fetch} set={(v) => save({ power_sites_fetch: v })} />
        <Toggle k="energy_flows_fetch" label="Energy flows and power links" hint="UN energy statistics for every country since 1990 (about 100 MB, every three months), drawn as each country's and group's energy flow chart, and Eurostat's yearly electricity trade between European countries for the Power links map layer. Off: no new figures; what is stored stays."
          on={s.energy_flows_fetch} set={(v) => save({ energy_flows_fetch: v })} />
        <Toggle k="grid_now" label="Grid now cards (live)" hint="New Zealand (Transpower), Australia (Open Electricity, free OPENELECTRICITY_API_KEY), Great Britain (Elexon and the Carbon Intensity API) and the US (EIA, your EIA_API_KEY): read only while a card is open, at most every five minutes, and not saved. Off: the cards are hidden."
          on={s.grid_now} set={(v) => save({ grid_now: v })} />
        <Toggle k="energy_infrastructure_fetch" label="Pipelines and LNG terminals (Global Energy Monitor)" hint="Read from the files you save in var\manual\gem_infrastructure (see Data status). Off: those files are not read again."
          on={s.energy_infrastructure_fetch} set={(v) => save({ energy_infrastructure_fetch: v })} />
      </Sec>
      <Sec id="live-other" title="Satellites, radio, wildlife, cameras and data centres">
        <Toggle k="datacentres_fetch" label="Data centres (OpenStreetMap)" hint="One Overpass query in six parts once a year, stopping at the first refusal. Off: no data centres layer or counts."
          on={s.datacentres_fetch} set={(v) => save({ datacentres_fetch: v })} />
        <Toggle k="street_photos" label="Street photos (map layer)" hint="While the Street photos layer is on and you are zoomed in to about a town, asks Panoramax (and Mapillary, if MAPILLARY_TOKEN is in Settings > Keys) for the photos in view. Nothing is saved. Off: the layer stays empty."
          on={s.street_photos} set={(v) => save({ street_photos: v })} />
        <Toggle k="wildlife_live" label="Wildlife seen lately (map layer)" hint="While the layer is on, asks iNaturalist for animals photographed in the area in view in the last 48 hours (whales and dolphins 7 days). Off: the layer stays empty."
          on={s.wildlife_live} set={(v) => save({ wildlife_live: v })} />
        <Toggle k="wildlife_plants" label="...plants and fungi too" hint="Many more dots, mostly gardens and walks."
          on={s.wildlife_plants} set={(v) => save({ wildlife_plants: v })} />
        <Toggle k="satellites_on" label="Satellites now and passes" hint="Reads CelesTrak's orbit lists twice a day (a few hundred KB) and works out where each satellite is. Off: the Satellites now layer and the passes card are empty."
          on={s.satellites_on} set={(v) => save({ satellites_on: v })} />
        <Toggle k="satellites_starlink" label="...Starlink too" hint="About 9,000 more satellites (a 4 MB list, and a busier map)."
          on={s.satellites_starlink} set={(v) => save({ satellites_starlink: v })} />
        <Toggle k="satellites_debris" label="...debris from the biggest breakups" hint="Pieces from the 2007 Chinese and 2021 Russian anti-satellite tests and the 2009 Iridium–Cosmos crash (a few thousand dots, lists read twice a day). Off: no debris on the Satellites now layer; the Earth orbit tab on the Space page still counts it."
          on={s.satellites_debris} set={(v) => save({ satellites_debris: v })} />
        <Toggle k="satellites_all" label="...every other active satellite" hint="CelesTrak's whole active list (about 15,000 with Starlink, a 7 MB list read twice a day); those not in a group above show in grey. Slows the map while the Satellites now layer is on. Off: only the groups above."
          on={s.satellites_all} set={(v) => save({ satellites_all: v })} />
        <Toggle k="who_watched_on" label="Who watched here (Satellite page)" hint="Works out the passes of about 1,000 imaging, weather and radar satellites over the place you pick (a few seconds of the server's time), and searches Microsoft Planetary Computer for their pictures of it. Off: the Who watched here tab says it is switched off."
          on={s.who_watched_on} set={(v) => save({ who_watched_on: v })} />
        <Toggle k="radio_on" label="World radio (map layer)" hint="Reads Radio Browser's list of stations with a place once a week (about 10 MB). Nothing ever plays by itself: a station plays only after you press Play, one at a time, and stops when you close the card or leave the tab. Off: the layer stays empty."
          on={s.radio_on} set={(v) => save({ radio_on: v })} />
        <Toggle k="live_cameras" label="Cameras (map layer)" hint="While the map's Cameras layer is on, the server reads the public camera lists of the road agencies whose area is in view (NZ Transport Agency, QLDTraffic, Live Traffic NSW with a free TFNSW_API_KEY, TfL, Caltrans, Fintraffic), kept six hours, and with a free WINDY_WEBCAMS_API_KEY asks Windy for webcams in the area in view (beaches, surf, harbours, cities). Webcams that Auckland clubs, beaches and an airfield publish themselves are built in; some open on their owner's page. Pictures load straight from each owner when you click a camera; nothing is saved. Off: the layer stays empty."
          on={s.live_cameras} set={(v) => save({ live_cameras: v })} />
      </Sec>

      <Sec id="osint" title="Fighting, wars, outages, sanctions and military strength">
        <p className="caption">Detail from the OSINT communities, read at each refresh. Switching a source off keeps what is stored; the pages and map layers that use it stop getting newer.</p>
        <Toggle k="conflict_events_fetch" label="UCDP located events" hint="Every deadly event since 1989 with a place and a death count (the yearly file, about 30 MB, and monthly candidate events for this year). Off: the Fighting and unrest layer, the fighting-by-month cards and the CrisisWatch detail stop getting newer."
          on={s.conflict_events_fetch} set={(v) => save({ conflict_events_fetch: v })} />
        <Toggle k="acled_on" label="ACLED battles, protests and riots" hint="Needs a free myACLED account: ACLED_EMAIL and ACLED_PASSWORD in .env (or Settings > Keys). Or save its CSV export in var\manual\acled. Off: no protests or riots, and no second death count beside UCDP's."
          on={s.acled_on} set={(v) => save({ acled_on: v })} />
        <NumberField k="acled_from_year" label="ACLED events from" value={s.acled_from_year} min={1997} max={2030} step={1}
          note="Each year is about 300,000 events worldwide (roughly 30 MB kept). Earlier years take longer on the first refresh."
          save={(v) => save({ acled_from_year: v })} />
        <Toggle k="wars_fetch" label="War trackers" hint="Oryx's two pages of photographed losses (once a day), Ukraine's claimed Russian losses and DeepState's front line (both from GitHub). Off: War trackers stops getting newer."
          on={s.wars_fetch} set={(v) => save({ wars_fetch: v })} />
        <Toggle k="oryx_backfill" label="Fill in Oryx's earlier months" hint="Reads older copies of the Oryx pages from the Internet Archive, six a refresh, so the seen-losses lines reach back to 2022. Off: the lines start from the first day the app read Oryx."
          on={s.oryx_backfill} set={(v) => save({ oryx_backfill: v })} />
        <Toggle k="outages_fetch" label="Internet outages" hint="IODA's outage alerts (every two days, no key) and Cloudflare Radar's verified outages (needs a free CLOUDFLARE_API_TOKEN). They show on country cards, under CrisisWatch months and as events on charts. Off: no newer outages."
          on={s.outages_fetch} set={(v) => save({ outages_fetch: v })} />
        <NumberField k="ioda_from_year" label="Internet outages from" value={s.ioda_from_year} min={2020} max={2030} step={1}
          save={(v) => save({ ioda_from_year: v })} />
        <Toggle k="sanctions_now_fetch" label="Sanctions in force (OpenSanctions)" hint="A 100 MB file once a week; only counts by target country and list, and names with their dates, are kept (a few MB). Also marks sanctioned ships on Ships now. Off: Relationships > Sanctions now stops getting newer."
          on={s.sanctions_now_fetch} set={(v) => save({ sanctions_now_fetch: v })} />
        <Toggle k="gfp_fetch" label="Military strength (Global Firepower)" hint="Its country listing and a few country pages each refresh, politely, stopping at the first refusal; verify.bat saves pages it blocks. Off: Military strength stops getting newer."
          on={s.gfp_fetch} set={(v) => save({ gfp_fetch: v })} />
        <NumberField k="gfp_pages_per_refresh" label="Global Firepower pages per refresh" value={s.gfp_pages_per_refresh} min={0} max={145} step={1}
          note="New Zealand, Australia, the UK and the US first, then the rest in turn. 12 a refresh covers all 145 countries in about two weeks of daily refreshes."
          save={(v) => save({ gfp_pages_per_refresh: v })} />
      </Sec>

      <Sec id="pressures" title="What comes before fighting">
        <p className="caption">Sixteen pressures (drought, heat, floods, quakes, food and fuel prices, export prices, recession, inflation, young people out of work,
          refugees, fighting next door, elections, coups, protests) scored each month against each country&apos;s own usual, lined up against fighting on
          Wars &gt; <Link href="/wars?tab=pressures">What comes before fighting</Link> and on country pages.</p>
        <Toggle k="pressures_on" label="Pressures and fighting" hint="Work out the monthly pressures after each refresh (a minute or so), and show the map, the league table, the watch list, the country card and the fighting starts forecast. Off: those pages are hidden, and the fighting forecast uses only each country's own past fighting."
          on={s.pressures_on} set={(v) => save({ pressures_on: v })} />
        <Toggle k="drought_fetch" label="Drought from Copernicus (SPEI)" hint="The ERA5 drought index month by month since 1989, averaged over each country and over its farmland. Needs a free Copernicus account: CDS_API_KEY in .env or Settings > Keys (about 8 years a refresh until it is caught up, then one file a fortnight). Without a key, save SPEIbase's files in var\manual\speibase instead. Off: the drought pressure stops getting newer."
          on={s.drought_fetch} set={(v) => save({ drought_fetch: v })} />
        <Toggle k="heat_fetch" label="Heat from Copernicus" hint="ERA5 monthly temperature over each country against its 1991-2020 usual for that month. Same key as drought. Off: the heat pressure stops getting newer."
          on={s.heat_fetch} set={(v) => save({ heat_fetch: v })} />
        <NumberField k="cds_wait_minutes" label="Minutes to watch the Copernicus queue" unit="minutes" value={s.cds_wait_minutes} min={0} max={120} step={5}
          note="Copernicus answers requests from a queue that can take hours. A refresh sends its requests, collects what is ready within these minutes (alongside the other sources), then moves on; the rest are collected by a later refresh. Longer: new drought and heat months can arrive one refresh sooner, but the refresh can take that much longer to finish."
          save={(v) => save({ cds_wait_minutes: v })} />
        <Toggle k="food_prices_fetch" label="Market food and fuel prices (WFP)" hint="The World Food Programme's market prices of staple foods and fuel, about 100 countries, from HDX once a month (a few MB each). Off: staple food prices and local fuel stop getting newer; fuel falls back to world energy prices."
          on={s.food_prices_fetch} set={(v) => save({ food_prices_fetch: v })} />
        <Toggle k="epr_fetch" label="Groups shut out of power (ETH EPR)" hint="Ethnic Power Relations: each country's ethnic groups and whether they share power, twice a year. Off: the 'groups shut out' condition stops getting newer."
          on={s.epr_fetch} set={(v) => save({ epr_fetch: v })} />
        <NumberField k="pressures_from" label="Scored from" value={s.pressures_from} min={1989} max={2020} step={1}
          note="UCDP's record of deaths starts in 1989. A later year leaves older months out of the league table and the forecasts (fewer months, but closer to today's world)."
          save={(v) => save({ pressures_from: v })} />
        <Field k="pressures_in_forecast" label="Pressures in the fighting forecast">
          <select value={s.pressures_in_forecast} onChange={(e) => save({ pressures_in_forecast: e.target.value as typeof s.pressures_in_forecast })} aria-label="Pressures in the fighting forecast">
            <option value="better">Only those that make it better on months they were not chosen on</option>
            <option value="all">All of them (may make it worse)</option>
            <option value="none">None: own past fighting only</option>
          </select>
        </Field>
        <p className="small ink-2">The pick is checked again after each refresh; Forecasts &gt; Track record &gt; Fighting says which were kept and by how much they helped.</p>
        <Field k="stress_parts" label="Stress now parts">
          <select value={s.stress_parts} onChange={(e) => save({ stress_parts: e.target.value as typeof s.stress_parts })} aria-label="Stress now parts">
            <option value="all">All 20 parts in five groups (with the pressures above)</option>
            <option value="original">The first six only: fighting, protests, outages, travel advice, news, CrisisWatch</option>
          </select>
        </Field>
        <p className="small ink-2">The first six only: the score, the country card and the map layer leave out the pressures (prices, weather, coups, elections, refugees, fighting next door) and Wikipedia attention, and the &quot;building up&quot; view is empty. Turning the pressures off above does the same.</p>
        <Toggle k="research_links" label="Research links" hint="A 'Research' link beside forecast inputs, pressures, scores, cycles, map keys, glossary words and stories: what studies found (each with a link and whether it agrees) and the app's own result from your data, plus the Research library page. Off: the links, the library and the research part of Ask AI are hidden."
          on={s.research_links} set={(v) => save({ research_links: v })} />
        <Toggle k="research_check" label="Check research links monthly" hint="Once a month asks OpenAlex (free, no key) for citation counts and newer free copies of the studies, and checks the other links still open. Off: the library shows only the typed-in links and no citation counts."
          on={s.research_check} set={(v) => save({ research_check: v })} />
      </Sec>

      <Sec id="land" title="Land, cities and trees">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          The Land page, the land cards on sector and city pages and the map&apos;s city outline, street tree and New Zealand land change layers.
          Farm and forest land from FAOSTAT comes with the sectors refresh whatever these say. Switching off keeps what is stored.
        </p>
        <Toggle k="land_history_fetch" label="Land use back to 1700 (HYDE)" hint="Two small chart files from Our World in Data every six months. Off: the land use charts start in 1961 (FAOSTAT)."
          on={s.land_history_fetch} set={(v) => save({ land_history_fetch: v })} />
        <Toggle k="land_cities_fetch" label="City outlines (GHSL urban centres)" hint="One download of about 60 MB a year. Off: no city outlines layer, no city size comparison and no built-up area on city pages."
          on={s.land_cities_fetch} set={(v) => save({ land_cities_fetch: v })} />
        <Toggle k="pop_grid_fetch" label="Population grid (GHSL)" hint="People in every 1 km square of the world (2025), added up for the map's Population grid layer, so spikes can show where people live inside each country. One download of a few hundred MB a year; about 20 MB kept. Off: no Population grid layer."
          on={s.pop_grid_fetch} set={(v) => save({ pop_grid_fetch: v })} />
        <Toggle k="farm_grid_fetch" label="Crops and animals grid (MapSPAM, FAO livestock)" hint="Where 44 crops are grown and six kinds of farm animal kept, in squares of about 10 km (2020), for the map's Crops and animals layer. One download of about 140 MB a year; about 50 MB kept. Off: no Crops and animals layer."
          on={s.farm_grid_fetch} set={(v) => save({ farm_grid_fetch: v })} />
        <Toggle k="weather_grid_fetch" label="Weather by month on squares (Copernicus ERA5)" hint="Rain, temperature, snow, sunshine, soil moisture, wind and humidity for every half-degree square and month, with the key you use for drought, for the map's Weather by month layer. Twelve years a refresh until all are held (about 40 MB of download a year, roughly 3 to 4 GB kept from 1991). Off: the layer stops getting newer months, and squares not held are read one at a time from Open-Meteo when clicked."
          on={s.weather_grid_fetch} set={(v) => save({ weather_grid_fetch: v })} />
        <NumberField k="weather_grid_from" label="Weather squares from" value={s.weather_grid_from} min={1940} max={2020} step={1}
          note="ERA5 goes back to 1940. The 1991-2020 normals need those years whatever you pick; each earlier year adds about 40 MB of download and 80 MB kept."
          save={(v) => save({ weather_grid_from: v })} />
        <Toggle k="land_trees_fetch" label="Tree cover and street trees" hint="Global Forest Watch's country file once a year, and council tree lists (Auckland, Wellington, Christchurch, Palmerston North, Hastings, New Plymouth, Waipā; pages of 2,000, a second apart, twice a year). Off: no tree cover loss charts and no street trees layer."
          on={s.land_trees_fetch} set={(v) => save({ land_trees_fetch: v })} />
        <Toggle k="council_trees_overseas" label="Overseas tree lists too" hint="Also Sydney, Melbourne and New York (about 900,000 trees, roughly 150 MB stored). Off: only New Zealand councils' lists (and any you save by hand)."
          on={s.council_trees_overseas} set={(v) => save({ council_trees_overseas: v })} />
        <Toggle k="land_nz_fetch" label="New Zealand land cover and forestry files" hint="Reads the LCDB and MPI forestry files you save in var\manual\nz_lcdb and var\manual\nz_forestry (see Data status). Off: those files are not read again."
          on={s.land_nz_fetch} set={(v) => save({ land_nz_fetch: v })} />
        <Toggle k="land_city_cover" label="Work out land cover inside cities" hint="When you ask on the Land page or a city page, reads the WorldCover pictures inside the city's outline (a few MB each, in the background) and keeps the result. Off: no tree, built and green shares for cities."
          on={s.land_city_cover} set={(v) => save({ land_city_cover: v })} />
        <label className="small setting setting-inline">Land cover picture of{" "}
          <select value={s.land_cover_year} onChange={(e) => save({ land_cover_year: e.target.value as Settings["land_cover_year"] })} aria-label="Land cover year">
            <option value="2021">2021</option><option value="2020">2020</option>
          </select> <span className="muted">ESA WorldCover at 10 m; the map&apos;s Land cover look and city shares use it.</span></label>
      </Sec>

      <Sec id="disease" title="Disease">
        <Toggle k="disease_fetch" label="Flu, COVID and other infections" hint="WHO FluNet, New Zealand's wastewater (PHF Science), UKHSA, US CDC, ECDC, Our World in Data's COVID figures, WHO's yearly case counts, OpenDengue and WHO outbreak news, every few days (a few MB). They fill the Disease page and the country Disease now card. Off: those stop getting newer."
          on={s.disease_fetch} set={(v) => save({ disease_fetch: v })} />
        <Toggle k="disease_forecast" label="Show flu and RSV forecasts" hint="Draw the forecast for the season under way (or the next) on the Seasons chart, and open the Now map on forecast peaks. Each chart and the map still have their own switch. Off: forecasts are hidden until switched on there."
          on={s.disease_forecast} set={(v) => save({ disease_forecast: v })} />
      </Sec>

      <Sec id="outlook" title="Outlook">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          What <Link href="/outlook?tab=trouble">Forecasts</Link> has under Outlook (recession odds, nowcasts, Wikipedia attention) and the release calendar, the Outlook and
          Wikipedia attention cards on country pages, and the Briefing&apos;s &quot;Coming up&quot; and &quot;Most read&quot; lines.
        </p>
        <Toggle k="econ_monthly_fetch" label="Monthly economic figures" hint="The OECD's key short-term indicators and confidence surveys (about 45 countries, checked weekly) the World Bank's Global Economic Monitor (about 150 countries, every two weeks) and Eurostat's harmonised prices (EU countries, the EU and the euro area, weekly): monthly inflation, unemployment, industrial production, retail sales, interest rates, bond yields, share prices, trade and reserves. A few tens of MB. They fill the Economy now card on country pages and the Economy now page. Off: those figures stop getting newer and the card falls back on yearly figures."
          on={s.econ_monthly_fetch} set={(v) => save({ econ_monthly_fetch: v })} />
        <Toggle k="econ_more_fetch" label="More economic figures (free sources)" hint="Fills most of the gaps against the big paid economic sites from free sources: OECD prices (core, food, energy, housing), money supply, industrial production by sector, housing starts, car sales, bankruptcies, labour (employment, participation, youth and long-term unemployment, wages, unit labour costs), household saving and income, quarterly GDP by industry and spending; BIS central bank assets and private credit; Eurostat job vacancies and home ownership; FRED US figures (payrolls, jobless claims, job openings, permits, orders, consumer credit, bitcoin); World Bank governance scores; corporate tax rates; credit ratings (Wikipedia list, monthly); ILO quarterly labour; MBIE weekly fuel prices. About 100 MB, mostly weekly. Off: those figures stop getting newer."
          on={s.econ_more_fetch} set={(v) => save({ econ_more_fetch: v })} />
        <Toggle k="econ_hover_preview" label="Preview a figure's recent line on hover" hint="On the Economy pages, resting the pointer on a figure shows its recent line; a click always opens the full history. Off: click only."
          on={s.econ_hover_preview} set={(v) => save({ econ_hover_preview: v })} />
        <Toggle k="outlook_fetch" label="Download leading indicators, quarterly GDP and the US yield curve" hint="The OECD's leading indicators and quarterly GDP growth (checked weekly, a few MB) and, from FRED, the US 10-year less 3-month yield gap and the Atlanta Fed's GDPNow (every three days). Off: recession odds and nowcasts stop updating and show what was last loaded."
          on={s.outlook_fetch} set={(v) => save({ outlook_fetch: v })} />
        <Toggle k="calendar_live" label="Release dates from the ONS and ABS" hint="Reads the UK's and Australia's official release calendars once a day. Off: the calendar shows only the dates typed into the app (US releases, central bank decisions, Stats NZ's estimated dates)."
          on={s.calendar_live} set={(v) => save({ calendar_live: v })} />
        <Toggle k="attention_on" label="Wikipedia attention" hint="Asks Wikimedia for a country article's daily readers when its page opens (kept 12 hours), and once a day for the most-read list. Off: the attention card and the Briefing's most-read line are empty."
          on={s.attention_on} set={(v) => save({ attention_on: v })} />
        <Toggle k="attention_all_on" label="Wikipedia attention: biggest jumps across every country" hint="Twice a day at most, while Forecasts > Wikipedia attention is open, asks Wikimedia for every country article's daily readers in the background (about 200 requests, one at a time, a few minutes; stops if Wikimedia says to slow down). Off: the Biggest jumps list only covers countries whose pages you have opened."
          on={s.attention_all_on} set={(v) => save({ attention_all_on: v })} />
      </Sec>

      <Sec id="predictions" title="Predictions and crowd forecasts">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          What <Link href="/predictions">Forecasts</Link> says is coming up, <Link href="/crowd?tab=topics">the crowd&apos;s questions</Link> and how past forecasts went, the country cards and the Briefing&apos;s crowd and watchlist cards.
          Your own log stays on this PC (var\user\predictions.json) whatever these say. Switching a site off keeps what is stored.
        </p>
        <Toggle k="crowd_polymarket" label="Polymarket" hint="Reads the questions in the categories below and their prices at each refresh (a few pages; no account). Off: no new Polymarket questions or chances."
          on={s.crowd_polymarket} set={(v) => save({ crowd_polymarket: v })} />
        <Toggle k="crowd_metaculus" label="Metaculus" hint="Reads questions and, where Metaculus allows it, the community forecast (since 2026 it hides that from ordinary API accounts unless they ask for fuller access). Needs a free token (METACULUS_TOKEN in .env; Settings > Keys). Off: no new Metaculus questions, comments or your own Metaculus forecasts."
          on={s.crowd_metaculus} set={(v) => save({ crowd_metaculus: v })} />
        <Toggle k="crowd_manifold" label="Manifold" hint="Reads questions and chances (play money; no account). Off: no new Manifold questions."
          on={s.crowd_manifold} set={(v) => save({ crowd_manifold: v })} />
        <Toggle k="crowd_comments" label="Metaculus comments" hint="Reads the comments on questions you follow and the 30 most discussed. Off: the Comments box on question pages stays as it was."
          on={s.crowd_comments} set={(v) => save({ crowd_comments: v })} />
        <Toggle k="crowd_mine" label="Your own Metaculus forecasts" hint="Reads your forecasts (and a bot's, with METACULUS_BOT_TOKEN) so the scorecard can score them beside the crowd. Off: they leave the scorecard after the next refresh."
          on={s.crowd_mine} set={(v) => save({ crowd_mine: v })} />
        <Field k="crowd_categories" label="Categories read" hint="Questions in other categories are not read. Sport, crypto and entertainment are always left out.">
          <div>{(["politics", "economics", "geopolitics", "climate", "science"] as const).map((c) => {
            const on = s.crowd_categories.split(",").includes(c);
            return (<label key={c} style={{ display: "block" }}><input type="checkbox" checked={on} onChange={(e) => save({ crowd_categories:
              [...s.crowd_categories.split(",").filter((x) => x && x !== c), ...(e.target.checked ? [c] : [])].join(",") })} /> {c[0].toUpperCase() + c.slice(1)}</label>);
          })}</div>
        </Field>
        <Toggle k="views_fetch" label="ViEWS conflict forecasts" hint="Monthly predicted deaths in state-based conflict for every country (Uppsala and PRIO), read about once a month. Off: no Conflict forecasts tab or country line."
          on={s.views_fetch} set={(v) => save({ views_fetch: v })} />
        <NumberField k="crowd_move_points" label="A big move" unit="points in a week" value={s.crowd_move_points} min={1} max={50} step={1}
          note="A crowd chance moving this much counts as news on the Briefing and as a watchlist alert." save={(v) => save({ crowd_move_points: v })} />
        <NumberField k="crowd_score_days" label="Score crowd sites" unit="days before closing" value={s.crowd_score_days} min={0} max={365} step={1}
          note="The scorecard uses each site's chance this long before a question closed, so last-minute certainty does not count. 0 = the last chance saved." save={(v) => save({ crowd_score_days: v })} />
        <Toggle k="predictions_on_charts" label="Predictions on charts" hint="Your number predictions show as diamonds on charts of their indicator and country. Off: the charts show none (the log keeps them)."
          on={s.predictions_on_charts} set={(v) => save({ predictions_on_charts: v })} />
        <Toggle k="watchlist_on" label="Watchlist alerts on the Briefing" hint="Off: the watchlist still works in Forecasts, but nothing shows on the Briefing."
          on={s.watchlist_on} set={(v) => save({ watchlist_on: v })} />
      </Sec>

      <Sec id="world" title="The world beyond borders, laws and holidays">
        <Toggle k="crisiswatch_fetch" label="CrisisWatch monthly conflict ratings" hint="International Crisis Group's page for each month, read one at a time a few seconds apart. Each refresh reads the latest two months again and fills in older ones back to August 2003. Switching off keeps what is stored."
          on={s.crisiswatch_fetch} set={(v) => save({ crisiswatch_fetch: v })} />
        <Toggle k="advisories_on" label="Travel advisories" hint="New Zealand's SafeTravel, Australia's Smartraveller, the UK's FCDO and the US State Department's advice levels for every country, read at most once a day in the background (one page or feed each; GOV.UK only for the countries whose advice changed). Level changes are saved and shown on the Briefing and country pages. Off: nothing is read; what is stored stays."
          on={s.advisories_on} set={(v) => save({ advisories_on: v })} />
        <label className="small setting setting-inline">Travel advisories map layer coloured by{" "}
          <select value={s.advisories_map_by} onChange={(e) => save({ advisories_map_by: e.target.value as typeof s.advisories_map_by })} aria-label="Whose travel advice colours the map">
            <option value="nz">New Zealand (SafeTravel)</option>
            <option value="au">Australia (Smartraveller)</option>
            <option value="gb">United Kingdom (FCDO)</option>
            <option value="us">United States (State Department)</option>
            <option value="strictest">The strictest of the four</option>
          </select></label>
        <Toggle k="holidays_fetch" label="Public holidays" hint="Nager.Date's holiday list for about 120 countries, this year and next, read every 90 days (small requests, a moment apart). Fills the holidays calendar on country pages. Switching off keeps what is stored."
          on={s.holidays_fetch} set={(v) => save({ holidays_fetch: v })} />
        <NumberField k="crisiswatch_backfill" label="Older CrisisWatch months per refresh" value={s.crisiswatch_backfill} min={0} max={300} step={1}
          save={(v) => save({ crisiswatch_backfill: v })} />
        <NumberField k="scrape_gap_seconds" label="Gap between web pages" unit="seconds" value={s.scrape_gap_seconds} min={2} max={120} step={1}
          note="For every source read from web pages (CrisisWatch, UN vetoes, WTO, treaties, Corrections, Electoral Commission, scrape.bat). Doubled on runs of more than 5 pages and tripled past 20, with a longer rest every 10 pages. A run stops at the first refused or odd page; Data status says why."
          save={(v) => save({ scrape_gap_seconds: v })} />
        <TextField k="voting_compare" label="UN voting compared with" value={s.voting_compare} placeholder="USA,CHN,RUS,eu"
          note="Country codes or group ids, comma-separated. A group (eu, nato, oecd, asean) shows the average over its members of each year. Used on every country's UN voting card."
          save={(v) => save({ voting_compare: v })} />
        <h3>WORLD Policy tables from Harvard Dataverse</h3>
        <p className="small ink-2" style={{ marginTop: 0 }}>
          WORLD&apos;s datasets (paid leave, minimum wage, working hours, schooling, constitutions and more) ask each downloader to fill in
          a short guestbook. Fill it in once here and <code>.\refresh.bat</code> downloads the data files itself, every 90 days, a few
          seconds apart. The answers go to Dataverse with each download and are kept on this PC only. Left blank, WORLD stays a source
          you download yourself.
        </p>
        <Toggle k="world_dataverse_fetch" label="Download WORLD Policy tables" hint="Switching off keeps what is stored; files you save by hand still load."
          on={s.world_dataverse_fetch} set={(v) => save({ world_dataverse_fetch: v })} />
        <TextField k="world_dataverse_name" label="Your name" value={s.world_dataverse_name} save={(v) => save({ world_dataverse_name: v })} />
        <TextField k="world_dataverse_email" label="Email" value={s.world_dataverse_email} save={(v) => save({ world_dataverse_email: v })} />
        <TextField k="world_dataverse_institution" label="Organisation" value={s.world_dataverse_institution} placeholder="(none)" save={(v) => save({ world_dataverse_institution: v })} />
        <TextField k="world_dataverse_position" label="Position" value={s.world_dataverse_position} placeholder="(none)" save={(v) => save({ world_dataverse_position: v })} />
        <TextField k="world_dataverse_purpose" label="Purpose" value={s.world_dataverse_purpose} note="Also the answer to any extra question a dataset's guestbook asks."
          save={(v) => save({ world_dataverse_purpose: v })} />
        <TextField k="world_dataverse_datasets" label="Only these datasets" value={s.world_dataverse_datasets} placeholder="(blank: every dataset with a data file)"
          note="Words from dataset titles (leave, wage, education) or DOIs, comma-separated."
          save={(v) => save({ world_dataverse_datasets: v })} />
      </Sec>

      <Sec id="packs" title="Country packs">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Extra sources for one country, fetched by <code>.\refresh.bat</code> while switched on. Switching one off keeps
          what is stored.
        </p>
        <Toggle k="pack_nz" label="New Zealand" hint="Reserve Bank interest and exchange rates, MBIE energy balances, Electoral Commission results and turnout, and justice statistics."
          on={s.pack_nz} set={(v) => save({ pack_nz: v })} />
      </Sec>

      <Sec id="limits" title="Daily limits for single-page fetches">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          These sites are never read in bulk. A fetch happens only when you ask for one country (or city), one page at a time,
          and stops at these daily totals. Countries you open most go first. Wikipedia is read through its official API: a country
          page fetches its introduction and pictures when you open it, and keeps them for a month. (The Numbeo button and city pages
          arrive with the city data.)
        </p>
        <NumberField k="numbeo_daily" label="Numbeo pages per day, all countries together" value={s.numbeo_daily} min={0} max={200} step={1}
          save={(v) => save({ numbeo_daily: v })} />
        <NumberField k="wikipedia_countries_daily" label="Wikipedia country pages per day" value={s.wikipedia_countries_daily} min={0} max={500} step={1}
          save={(v) => save({ wikipedia_countries_daily: v })} />
        <NumberField k="wikipedia_cities_daily" label="Wikipedia city pages per day" value={s.wikipedia_cities_daily} min={0} max={500} step={1}
          save={(v) => save({ wikipedia_cities_daily: v })} />
        <Toggle k="wikipedia_background" label="Fetch Wikipedia pages in the background"
          hint="Fills in countries you have not opened yet, a few an hour, most-populous first, using at most half of the daily Wikipedia limit so the pages you open always have room."
          on={s.wikipedia_background} set={(v) => save({ wikipedia_background: v })} />
      </Sec>

      <Sec id="country-pages" title="Country pages">
        <Field k="profile_tab" label="Country pages open on" hint="Overview shows the key figures, a map, the latest news, what is coming up and what changed, with each part of the page (People, Money, Places and so on) in the list on the left. Everything puts all the parts on one long page.">
          <div className="seg" role="group" aria-label="Country pages open on">
            {([["overview", "Overview"], ["everything", "Everything"]] as const).map(([v, t]) => (
              <button key={v} className={(s.profile_tab ?? "overview") === v ? "on" : ""} aria-pressed={(s.profile_tab ?? "overview") === v} onClick={() => save({ profile_tab: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Field k="profile_chart_size" label="Charts on country pages" hint="Small puts many charts to a row, each with its newest figure; pressing one opens it large. Full size draws every chart large, which takes longer to load. Each part of a country page has the same switch.">
          <div className="seg" role="group" aria-label="Charts on country pages">
            {([["small", "Small"], ["full", "Full size"]] as const).map(([v, t]) => (
              <button key={v} className={s.profile_chart_size === v ? "on" : ""} aria-pressed={s.profile_chart_size === v} onClick={() => save({ profile_chart_size: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Field k="timeline_view" label="Timeline shows" hint="Strip puts leaders, elections, the economy, wars, disasters and episodes in lanes on one line of years. List shows them newest first with a search box, as before.">
          <div className="seg" role="group" aria-label="Timeline shows">
            {([["strip", "Strip"], ["list", "List"]] as const).map(([v, t]) => (
              <button key={v} className={(s.timeline_view ?? "strip") === v ? "on" : ""} aria-pressed={(s.timeline_view ?? "strip") === v} onClick={() => save({ timeline_view: v })}>{t}</button>
            ))}
          </div>
        </Field>
      </Sec>

      <Sec id="money" title="Money">
        <Field k="money_unit" label="Show money figures in" hint="US$ is how the sources publish them. NZ$ multiplies every year by that year's NZ$ per US$. Fair-price (PPP) dollars divide by each country's price level, so poorer countries with cheaper prices look bigger; groups have no price level, so they drop out. Years with no exchange rate are left out. Charts, tables and the map follow this; pages worked out ahead (forecasts, Discover, rankings) stay in US$. Back to US$ puts everything as before.">
          <div className="seg" role="group" aria-label="Show money figures in">
            {([["usd", "US$ (as published)"], ["nzd", "NZ$"], ["ppp", "Fair-price $ (PPP)"]] as const).map(([v, t]) => (
              <button key={v} className={(s.money_unit ?? "usd") === v ? "on" : ""} aria-pressed={(s.money_unit ?? "usd") === v} onClick={() => save({ money_unit: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Toggle k="money_per_person" label="Money totals per person"
          hint="GDP, trade, debt, aid and other totals divided by each place's population, so small and big countries compare. Figures already per person are unchanged. Off shows the totals."
          on={!!s.money_per_person} set={(v) => save({ money_per_person: v })} />
      </Sec>

      <Sec id="city-pages" title="City pages">
        <TextField k="distance_key_cities" label="Key cities for Distance to…" value={s.distance_key_cities} placeholder="Auckland, Sydney, London, Los Angeles, Tokyo, Singapore"
          note="Each city page lists how far these are. Separate with commas. A name picks the biggest city of that name; add a country code to pick another (London CAN)."
          save={(v) => save({ distance_key_cities: v })} />
      </Sec>

      <Sec id="look" title="Look of charts">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          How charts across the app show their figures. New Zealand, Australia, the UK, the US, the world and the main groups always
          keep the same colour on every chart, and continents keep theirs on every map.
        </p>
        <Toggle k="colour_safe" label="Colour-blind-safe colours"
          hint="Chart colours come from a set that people with red-green colour blindness can tell apart, and good/bad marks and the two-way map scales become blue and orange instead of green and red. Your fixed country colours stay. Off: the usual colours."
          on={!!s.colour_safe} set={(v) => save({ colour_safe: v })} />
        <Field k="text_size" label="Text size" hint="Makes the whole page bigger, charts and maps included. Your browser's own zoom (Ctrl and +) works too.">
          <div className="seg" role="group" aria-label="Text size">
            {([["normal", "Normal"], ["large", "Large"], ["larger", "Larger"]] as const).map(([v, t]) => (
              <button key={v} className={(s.text_size ?? "normal") === v ? "on" : ""} aria-pressed={(s.text_size ?? "normal") === v} onClick={() => save({ text_size: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Field k="page_width" label="Page width" hint="How far pages spread on a wide screen. Narrow keeps the 1,280 px column of before; Wide goes up to 1,800 px; Whole window uses the full width. Windows under about 1,300 px look the same whichever you pick. Reading pages (Glossary, Guide, Notes, Research, Learn, story and episode text) stay narrow unless you pick a width for them. The ↔ button in the top bar (or the W key) keeps a different width for one page.">
          <div className="seg" role="group" aria-label="Page width">
            {WIDTHS.map((w) => (
              <button key={w.id} title={w.hint} className={(s.page_width ?? "wide") === w.id ? "on" : ""} aria-pressed={(s.page_width ?? "wide") === w.id} onClick={() => save({ page_width: w.id })}>{w.label}</button>
            ))}
          </div>
          {Object.keys(s.page_widths ?? {}).length > 0 && (
            <div className="small ink-2" style={{ marginTop: 4 }}>
              Kept for single pages: {Object.entries(s.page_widths ?? {}).map(([k, v]) => `${k.replace(/-item$/, " pages")} ${WIDTHS.find((w) => w.id === v)?.label ?? v}`).join(", ")}.{" "}
              <button className="link-btn" onClick={() => save({ page_widths: {} })}>Clear them</button>
            </div>
          )}
        </Field>
        <Toggle k="nav_favourites" label="Favourites on the menu bar"
          hint="The pages you starred sit beside Map and Briefing, one press away, as many as fit on the line. Off: they are only in the Mine menu, one press further."
          on={s.nav_favourites !== false} set={(v) => save({ nav_favourites: v })} />
        <Toggle k="show_estimates" label="Show our estimates"
          hint="Where a source has no figure, the app fills a year between two sourced years, takes a second source's change, or fills a group's missing members, always marked: dotted lines with hollow dots, hatched bars and map areas, and “≈ … est.” in numbers, with how it was made on hover. Off shows sourced figures only everywhere (charts, maps, tables, cards, downloads and Ask AI), and group figures go back to the members that reported. Each chart also has its own switch."
          on={s.show_estimates} set={(v) => save({ show_estimates: v })} />
        <Toggle k="chart_end_labels" label="Name lines at their ends"
          hint="Each line ends with its name and latest value. Off brings back the legend at the top (charts with more than 12 lines always use it)."
          on={s.chart_end_labels} set={(v) => save({ chart_end_labels: v })} />
        <Toggle k="chart_values" label="Write values on bars"
          hint="Every bar when there are up to 24, else the latest, highest and lowest. Off leaves the numbers to the tooltip."
          on={s.chart_values} set={(v) => save({ chart_values: v })} />
        <Toggle k="scatter_lens" label="Lens on bubble charts"
          hint="Bubble charts open with a lens: a circle you drag over crowded dots, with the countries under it listed beside it and their values. Each chart's Lens tickbox can still turn it on or off for that chart. Off: charts open without it, and you hover dots one by one."
          on={s.scatter_lens !== false} set={(v) => save({ scatter_lens: v })} />
        <Toggle k="chart_findings" label="Say the finding in chart titles"
          hint="A line such as “1.56 in 2023, the lowest since records began in 1960” above each chart, worked out from its figures. Off shows only the measure's name."
          on={s.chart_findings} set={(v) => save({ chart_findings: v })} />
        <Toggle k="chart_lines" label="A plain-English line under charts"
          hint="One more thing worth saying, from the chart's own figures: a run of rises or falls, who changed most in ten years, or a change much bigger than usual. Off hides the line."
          on={s.chart_lines !== false} set={(v) => save({ chart_lines: v })} />
        <Toggle k="chart_notes" label="Notes on charts"
          hint="Your notes (Mine > Notes) as ✎ pins on points and dashed lines on dates. Off hides them on charts; the notes are kept and still listed."
          on={s.chart_notes !== false} set={(v) => save({ chart_notes: v })} />
        <Toggle k="event_labels" label="Name event bands on the chart"
          hint="Recession and crisis bands carry a short name standing up their left edge (when a chart has 10 or fewer). Off leaves names to hovering."
          on={s.event_labels} set={(v) => save({ event_labels: v })} />
        <Toggle k="shocks_compare" label="Compare these (events lined up)"
          hint="Charts with event bands get “Compare these” in their ⋯ menu: each event lined up at its start (= 100), side by side, like Compare the shocks. Off takes the menu item away; the Big shocks cards keep their own Compare the shocks."
          on={s.shocks_compare !== false} set={(v) => save({ shocks_compare: v })} />
        <Toggle k="shocks_found" label="Found shocks"
          hint="Compare the shocks also draws big moves the app finds in the figures (a 30% move, or 2 points for rates, within six months) that have no note typed in, as dashed grey lines and pale bands. Off shows only the shocks typed in."
          on={s.shocks_found} set={(v) => save({ shocks_found: v })} />
        <Field k="sure_marks" label="How sure marks" hint="A small dot beside a figure that sources disagree about, or that is a kind of number people argue over (a striped dot); hover it for each source's figure. Off hides the dots, the bands on charts, the hatching on maps and the How sure filter on tables. Data status > Where sources disagree still lists them.">
          <div className="seg" role="group" aria-label="How sure marks">
            {([["disagree", "Only when sources disagree"], ["all", "On every figure"], ["off", "Off"]] as const).map(([v, t]) => (
              <button key={v} className={(s.sure_marks ?? "disagree") === v ? "on" : ""} aria-pressed={(s.sure_marks ?? "disagree") === v} onClick={() => save({ sure_marks: v })}>{t}</button>
            ))}
          </div>
        </Field>
        <Toggle k="sure_band" label="Band between sources on charts"
          hint="On a chart of one measure for up to three countries, a pale band from the lowest to the highest source each year where they differ. Off: only the line."
          on={s.sure_band !== false} set={(v) => save({ sure_band: v })} />
        <Toggle k="sure_map_hatch" label="Hatch disputed countries on maps"
          hint="Light stripes over a country whose figure that year sources disagree about by more than 15%, or that is disputed by hand (no census for decades, say). Off: plain colours."
          on={s.sure_map_hatch !== false} set={(v) => save({ sure_map_hatch: v })} />
      </Sec>

      <Sec id="events" title="Events on charts">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Dated events show as shaded bands (anything that lasts) and dotted lines (a single day) on the line charts of a country page
          and on map-page charts of up to three countries. Hover one for its name. All events are listed on each country&apos;s
          timeline and on the <Link href="/events">Events</Link> page whatever is ticked here.
        </p>
        <Toggle k="events_on_charts" label="Show events on charts" on={s.events_on_charts} set={(v) => save({ events_on_charts: v })} />
        <Toggle k="projections_on_charts" label="Show projected years on charts (dashed lines, such as the UN's population projections)" on={s.projections_on_charts} set={(v) => save({ projections_on_charts: v })} />
        <Toggle k="year_strips" label="Show each indicator's years in the indicator drop-downs (a small strip: grey for history, orange for forecasts; off saves a little room)" on={s.year_strips} set={(v) => save({ year_strips: v })} />
        <Field k="event_kinds" label="Kinds shown" hint="Leaders' terms and elections are left off by default: with them, every chart is striped.">
          <div className="chips-row">
            {KINDS.map((k) => {
              const on = s.event_kinds.split(",").includes(k.kind);
              const next = (on ? s.event_kinds.split(",").filter((x) => x !== k.kind) : [...s.event_kinds.split(","), k.kind]).filter(Boolean).join(",");
              return (
                <button key={k.kind} className={`chip kind ${on ? "" : "off"}`} aria-pressed={on} style={{ borderColor: kindVar(k.kind) }}
                  onClick={() => save({ event_kinds: next })}>
                  <i style={{ background: kindVar(k.kind) }} />{k.label}
                </button>
              );
            })}
          </div>
        </Field>
        <NumberField k="disaster_min_deaths" label="Disasters and epidemics from" unit="deaths" value={s.disaster_min_deaths} min={0} max={1000000} step={10}
          save={(v) => save({ disaster_min_deaths: v })} />
      </Sec>

      <Sec id="parties" title="Governing party">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          A one-country line chart can be coloured by the party in government: the line and the area under it in the party&apos;s
          colour, with each leader&apos;s name where their term starts. Switch it on for a map-page chart with its
          &ldquo;Governing party&rdquo; box. Leaders, parties and colours come from Wikidata.
        </p>
        <Toggle k="party_colours" label="Colour country page charts by governing party" on={s.party_colours} set={(v) => save({ party_colours: v })} />
        <Field k="party_office" label="Whose party" hint="A prime minister's party for parliamentary countries; a president's where the president governs.">
          <div className="seg">
            <button className={s.party_office === "government" ? "on" : ""} aria-pressed={s.party_office === "government"}
              onClick={() => save({ party_office: "government" })}>Head of government</button>
            <button className={s.party_office === "state" ? "on" : ""} aria-pressed={s.party_office === "state"}
              onClick={() => save({ party_office: "state" })}>Head of state</button>
          </div>
        </Field>
      </Sec>

      <Sec id="history" title="History">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          A private log of what you open, kept only on this computer. See it on the <Link href="/history">History</Link> page.
        </p>
        <Toggle k="history_paused" label="Pause history" hint="Nothing new is logged while paused." on={s.history_paused} set={(v) => save({ history_paused: v })} />
        <div id="keep-history" />
        <Field k="history_retention_days" label="Keep history for" hint="Older entries are dropped as new ones come in; starred entries are always kept.">
          <select value={s.history_retention_days} onChange={(e) => save({ history_retention_days: +e.target.value })}>
            <option value={0}>Forever</option>
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
            <option value={365}>1 year</option>
            <option value={1825}>5 years</option>
          </select>
        </Field>
        <Field label="Clear history" hint="Starred entries are kept unless you tick the box.">
          <ClearHistory />
        </Field>
      </Sec>

      <Libraries />

      <Sec id="reset" title="Reset all settings">
        <p className="small">
          <button className="link" onClick={() => window.confirm("Put every setting back to its default?") && save(DEFAULT_SETTINGS)}>
            Reset all settings to defaults
          </button>
        </p>
      </Sec>
    </SettingsLayout>
  );
}

// Local AI: where Ollama is, which model, and web search with its limits.
function AISettings({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [status, setStatus] = useState<AIStatus | null>(null);
  useEffect(() => { api.aiStatus().then(setStatus).catch(() => setStatus(null)); }, [s.ollama_url, s.ai_search_engine, s.searxng_url]);
  const names = status?.models.map((m) => m.name) ?? [];
  const sees = new Set(status?.models.filter((m) => m.vision).map((m) => m.name) ?? []);
  const tag = (n: string) => (sees.has(n) ? `${n} (sees pictures)` : n);
  const parts = s.ai_context_default.split(",").filter(Boolean);
  const u = status?.search.usage;
  return (
    <>
    <Sec id="ai" title="Local AI">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        Ask AI sends a question, with what is on screen, to a model in Ollama on this PC (or another on your network). The
        app&apos;s server talks to Ollama, so asking from another PC works too. Answers are kept on the <Link href="/ai">AI notes</Link> page.
      </p>
      <Toggle k="ai_enabled" label="Local AI" hint="Ask AI buttons, the AI notes page, and Ask AI in the highlight menu." on={s.ai_enabled} set={(v) => save({ ai_enabled: v })} />
      <TextField k="ollama_url" label="Ollama address" value={s.ollama_url} placeholder="http://localhost:11434"
        note={status ? (status.ollama.ok ? `Connected${status.ollama.version ? `, Ollama ${status.ollama.version}` : ""}; ${names.length} model${names.length === 1 ? "" : "s"} installed${names.length ? (sees.size ? `; ${sees.size} can see pictures (charts are sent to them as pictures as well as numbers): ${[...sees].join(", ")}` : "; none can see pictures, so charts go as numbers only") : ""}.` : status.ollama.error ?? "Not reachable.") : "Checking…"}
        save={(v) => save({ ollama_url: v })} />
      <Field k="ai_model" label="Default model" hint={names.length ? "Largest first. Pull more with: ollama pull <name>" : "No models found yet."}>
        <select value={s.ai_model} onChange={(e) => save({ ai_model: e.target.value })} aria-label="Default model">
          <option value="">First installed{names[0] ? ` (${names[0]})` : ""}</option>
          {names.map((n) => <option key={n} value={n}>{tag(n)}</option>)}
          {s.ai_model && !names.includes(s.ai_model) && <option value={s.ai_model}>{s.ai_model} (not installed)</option>}
        </select>
      </Field>
      <Field k="ai_model_compare" label="Model to compare with" hint="Offered by “Compare with a second model” in the Ask AI box, which puts its answer beside the first.">
        <select value={s.ai_model_compare} onChange={(e) => save({ ai_model_compare: e.target.value })} aria-label="Second model">
          <option value="">Choose each time</option>
          {names.map((n) => <option key={n} value={n}>{tag(n)}</option>)}
        </select>
      </Field>
      <Toggle k="ai_compare_default" label="Side by side from the start" hint="Off: each question goes to one model, and you add the second in the box when you want it."
        on={s.ai_compare_default} set={(v) => save({ ai_compare_default: v })} />
      <NumberField k="ai_temperature" label="Temperature" value={s.ai_temperature} min={0} max={2} step={0.1}
        note="0 keeps answers steady and literal; higher is more varied." save={(v) => save({ ai_temperature: v })} />
      <NumberField k="ai_context_tokens" label="Context length" unit="tokens" value={s.ai_context_tokens} min={1024} max={1048576} step={1024}
        note="How much text the model reads at once (Ollama num_ctx). Long tables need more; more uses more graphics memory." save={(v) => save({ ai_context_tokens: v })} />
      <Field label="Ticked by default" hint="What goes with a question unless you untick it.">
        <div className="chips-row">
          {([["data", "Chart data"], ["description", "Descriptions"], ["events", "Events"], ["highlight", "Highlighted text"]] as const).map(([k, label]) => {
            const on = parts.includes(k);
            return <button key={k} className={`chip${on ? " on" : ""}`} aria-pressed={on}
              onClick={() => save({ ai_context_default: (on ? parts.filter((x) => x !== k) : [...parts, k]).join(",") })}>{label}</button>;
          })}
        </div>
      </Field>
      <Toggle k="highlight_menu" label="Menu when you select text" hint="Select text on a page to Ask AI about it or Save highlight." on={s.highlight_menu} set={(v) => save({ highlight_menu: v })} />

      </Sec>
      <Sec id="web-search" title="Web search">
      <Field k="ai_search_engine" label="Search engine" hint="Used when you tick Search the web on a question.">
        <div className="seg" role="group" aria-label="Search engine">
          {([["brave", "Brave"], ["searxng", "SearXNG (free)"], ["off", "Off"]] as const).map(([v, label]) => (
            <button key={v} className={s.ai_search_engine === v ? "on" : ""} aria-pressed={s.ai_search_engine === v}
              onClick={() => save({ ai_search_engine: v })}>{label}</button>
          ))}
        </div>
      </Field>
      {status && !status.search.ready && status.search.why && <p className="small error">{status.search.why}</p>}
      {s.ai_search_engine === "brave" && (
        <>
          <p className="small"><b>Brave can cost money.</b> Its $5 monthly credit covers about 1,000 searches; past that it bills
            your card. Each question with Search the web ticked uses one search, whichever models answer.</p>
          <NumberField k="brave_daily_limit" label="Searches a day" unit="(0 = no limit)" value={s.brave_daily_limit} min={0} max={1000000} step={1}
            note={u ? `${u.today} used today` : undefined} save={(v) => save({ brave_daily_limit: v })} />
          <NumberField k="brave_monthly_limit" label="Searches a month" unit="(0 = no limit)" value={s.brave_monthly_limit} min={0} max={10000000} step={10}
            note={u ? `${u.month} used this month; estimated cost past the credit $${u.estimated_cost_usd.toFixed(2)}` : undefined}
            save={(v) => save({ brave_monthly_limit: v })} />
          <NumberField k="brave_free_monthly" label="Searches the credit covers" unit="a month" value={s.brave_free_monthly} min={0} max={10000000} step={100}
            save={(v) => save({ brave_free_monthly: v })} />
          <NumberField k="brave_price_per_1000" label="Price past the credit" unit="US$ per 1,000" value={s.brave_price_per_1000} min={0} max={1000} step={0.5}
            save={(v) => save({ brave_price_per_1000: v })} />
        </>
      )}
      {s.ai_search_engine === "searxng" && (
        <TextField k="searxng_url" label="SearXNG address" value={s.searxng_url} placeholder="http://localhost:8080"
          note="Run it with Docker (see the README); its settings.yml must allow the json format." save={(v) => save({ searxng_url: v })} />
      )}
      <Toggle k="ai_search_default" label="Search the web by default" hint="Search the web starts ticked in the Ask AI box (and for questions typed in the top bar). Untick it for one question in the box."
        on={s.ai_search_default} set={(v) => save({ ai_search_default: v })} />
      <Toggle k="ai_research_quotes" label="Quote studies from the reading list" hint="Up to three studies from the app's reading list that share words with your question go with it, and the model cites them as [R1], [R2] with links under the answer. Off sends only the page's figures and web results."
        on={s.ai_research_quotes !== false} set={(v) => save({ ai_research_quotes: v })} />
      <Toggle k="ai_steps" label="Offer steps in the app under each answer" hint="Countries and figures the answer names become buttons (open a country, compare them on a figure, two periods), each with Do it and Undo. Off shows the answer only."
        on={s.ai_steps !== false} set={(v) => save({ ai_steps: v })} />
      <Toggle k="ai_gpu_pause" label="Let other programs pause the local AI"
        hint={`Another program on this PC (such as Forge) can stop the app using AI models while it needs the graphics card, by writing a file: ${status?.gpu?.pause_file ?? "gpu-pause.json in %LOCALAPPDATA%\\Worldmodel"}. While paused, Ask AI and the AI forecaster say why and wait for you to ask again, and satellite scans wait and carry on after. The app says what it is using in gpu-state.json beside it. Off ignores the file, so the app may hold the graphics card while the other program needs it.${status?.gpu?.paused ? ` Now: ${status.gpu.words}` : ""}`}
        on={s.ai_gpu_pause !== false} set={(v) => save({ ai_gpu_pause: v })} />
      <Toggle k="ai_gpu_pause_slim" label="Use less memory while paused"
        hint={`While another program has the AI paused, the app also gives back memory it can do without: the helper for heavy jobs stops (it starts again for the next job), all but ${s.api_readers_paused ?? 1} of the extra reading processes stop, and figures and map layers kept read are let go and read from disk again when a page asks. Pages, ships, planes, cameras and refreshes keep working; some pages are slower at first. Everything comes back when the pause ends. Off keeps the usual memory (about 8 GB in all) during a pause. A database rebuild runs as its own program and is not held back.${status?.gpu?.memory?.last?.before && status?.gpu?.memory?.last?.after ? ` Last pause: main process ${Math.round(status.gpu.memory.last.before / 1e6).toLocaleString()} MB to ${Math.round(status.gpu.memory.last.after / 1e6).toLocaleString()} MB.` : ""}`}
        on={s.ai_gpu_pause_slim !== false} set={(v) => save({ ai_gpu_pause_slim: v })} />
      <NumberField k="api_readers_paused" label="Reading processes kept while paused" value={s.api_readers_paused ?? 1} min={0} max={6} step={1}
        save={(v) => save({ api_readers_paused: v })} />
      <NumberField k="ai_search_results" label="Web results per question" value={s.ai_search_results} min={1} max={20} step={1} save={(v) => save({ ai_search_results: v })} />
    </Sec>
    <Sec id="ai-forecaster" title="AI forecaster">
      <p className="small muted">Predictions: Ask the AI to forecast. A local model makes its own forecast, a critic checks it, and the middle
        of several tries is kept as "AI (local)" in your log. It runs only when you click.</p>
      <NumberField k="ai_forecast_runs" label="Tries per question" value={s.ai_forecast_runs} min={1} max={7} step={1}
        note="More tries steady the answer but take longer (each try is several model calls)." save={(v) => save({ ai_forecast_runs: v })} />
      <NumberField k="ai_forecast_rounds" label="Forecaster and critic rounds per try" value={s.ai_forecast_rounds} min={1} max={6} step={1}
        note="1 = no critic." save={(v) => save({ ai_forecast_rounds: v })} />
      <Toggle k="ai_forecast_web" label="Search the web" hint="One web search per question, ticked by default in the AI forecaster. Off: it works from the app's figures, similar closed questions and saved news only."
        on={s.ai_forecast_web} set={(v) => save({ ai_forecast_web: v })} />
      <NumberField k="ai_forecast_brave_daily" label="Brave searches a day for the AI forecaster" value={s.ai_forecast_brave_daily} min={0} max={1000} step={1}
        note="Counted inside the Brave limits above. 0 = none." save={(v) => save({ ai_forecast_brave_daily: v })} />
      <Toggle k="ai_forecast_sees_others" label="Show it the other forecasts" hint="Give the AI the app's, experts' and crowd's answers on the question. Off (default) keeps it an independent voice, which is what makes it worth adding to a Team call; on, it tends to copy them."
        on={s.ai_forecast_sees_others} set={(v) => save({ ai_forecast_sees_others: v })} />
    </Sec>
    </>
  );
}

// A line of text that saves when you leave the box or press Enter.
const START_PAGES: [Settings["start_page"], string, string][] = [
  ["briefing_after_refresh", "Briefing after each refresh", "Once per new warehouse, then the map."],
  ["briefing", "Briefing every time", "The map is one click away (Explore > Map)."],
  ["map", "The map", "The Briefing is still in the menu (Today > Briefing) but never opens by itself."],
  ["board", "One of your boards", "The board ticked “Open the app on this board” on Mine > Boards (the first board if none is)."],
];
const LAYER_TEXT: [string, string][] = [["w", "CrisisWatch this month"], ["e", "Events"], ["n", "Reported in the news"], ["q", "Earthquakes"],
  ["s", "Storm tracks"], ["v", "Volcanoes"], ["p", "Plate boundaries"], ["c", "Major cities"]];

function SpottingSettings({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [vm, setVm] = useState<VisionModels | null>(null);
  useEffect(() => { visionModels().then(setVm).catch(() => setVm(null)); }, [s.ollama_url]);
  const names = vm?.models.map((m) => m.name) ?? [];
  const lc10 = s.spot_change_source !== "lcyears";
  const [lo, hi] = lc10 ? [2017, 2025] : [1992, 2020];
  const years = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
  return (
    <>
    <Sec id="spotting" title="Satellite">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        Map layers the app works out from the pictures (8 Land change, 9 Water gained and lost) and what your local AI spots in them (0 Spotted by AI).
        Scans only run when you start one on the <Link href="/spotting?tab=scans">Satellite page</Link>.
      </p>
      <Field k="spot_change_source" label="Land change from" hint="Esri: every year since 2017 at 10 m, sharp but flickers between years. ESA: every year 1992-2020 at 300 m, coarse but goes back further.">
        <div className="seg" role="group" aria-label="Land change maps">
          {([["lc10", "Esri 10 m (2017-2025)"], ["lcyears", "ESA 300 m (1992-2020)"]] as const).map(([v, t]) => (
            <button key={v} className={(s.spot_change_source ?? "lc10") === v ? "on" : ""} aria-pressed={(s.spot_change_source ?? "lc10") === v}
              onClick={() => save(v === "lcyears" ? { spot_change_source: v, spot_change_from: 1992, spot_change_to: 2020 } : { spot_change_source: v, spot_change_from: 2017, spot_change_to: 2025 })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="spot_change_from" label="Years compared" hint="A change counts only if it already held the year before the last year, so one-year flickers are left out.">
        <span className="chips-row small">
          <select value={s.spot_change_from} onChange={(e) => save({ spot_change_from: +e.target.value })} aria-label="First year">{years.slice(0, -1).map((y) => <option key={y}>{y}</option>)}</select>
          to <select value={s.spot_change_to} onChange={(e) => save({ spot_change_to: +e.target.value })} aria-label="Last year">{years.filter((y) => y > s.spot_change_from).map((y) => <option key={y}>{y}</option>)}</select>
        </span>
      </Field>
      <Field k="spot_water_show" label="Water layer shows" hint="Only changes: water gained, lost or turned seasonal. Also water that stayed: every lake and river, pale.">
        <div className="seg" role="group" aria-label="Water layer">
          {([["changes", "Only changes"], ["all", "Also water that stayed"]] as const).map(([v, t]) => (
            <button key={v} className={(s.spot_water_show ?? "changes") === v ? "on" : ""} aria-pressed={(s.spot_water_show ?? "changes") === v} onClick={() => save({ spot_water_show: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="spot_ask_model" label="Model for What is here?" hint={vm?.error ?? "Your models that can see pictures. Bigger ones describe better but answer more slowly."}>
        <select value={s.spot_ask_model} onChange={(e) => save({ spot_ask_model: e.target.value })} aria-label="Model for What is here">
          <option value="">Biggest{vm?.models.length ? ` (${names[names.length - 1]})` : ""}</option>
          {names.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </Field>
      <Field k="spot_scan_model" label="Model for area scans" hint="A scan asks about thousands of squares, so a small fast model is the usual pick; a scan can also pick its own.">
        <select value={s.spot_scan_model} onChange={(e) => save({ spot_scan_model: e.target.value })} aria-label="Model for area scans">
          <option value="">Smallest{vm?.models.length ? ` (${names[0]})` : ""}</option>
          {names.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </Field>
      <NumberField k="spot_min_sure" label="Spotted by AI shows" value={s.spot_min_sure} min={0} max={1} step={0.05}
        note="What the model was at least this sure of (0 to 1). Lower shows more, with more mistakes; finds you mark right always show, finds you mark wrong never do."
        save={(v) => save({ spot_min_sure: v })} />
      </Sec>
      <Sec id="projects" title="Projects being built">
        <ProjectsBoard s={s} save={save} />
      </Sec>
      <Sec id="shipyards" title="Shipyards">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        <Link href="/sectors?tab=shipyards">Sectors &gt; Shipyards</Link>, map layer Ş Shipyards and <Link href="/spotting?tab=shipyards">Satellite &gt; Things I watch &gt; Shipyards</Link>.
      </p>
      <Toggle k="shipyards_fetch" label="Shipyard figures" hint="A refresh reads ships built and broken up by country (UNCTAD), and the monthly yard output of the US (FRED, needs FRED_API_KEY), Europe (Eurostat) and China (statistics bureau). Off: Sectors > Shipyards shows only what is stored."
        on={s.shipyards_fetch} set={(v) => save({ shipyards_fetch: v })} />
      <Toggle k="shipyards_osm_fetch" label="Shipyard outlines from OpenStreetMap" hint="A refresh reads shipyard grounds square by square through Overpass (about a year between reads). Off: only the hand-typed big yards are on the map and watched."
        on={s.shipyards_osm_fetch} set={(v) => save({ shipyards_osm_fetch: v })} />
      <NumberField k="shipyards_osm_min_ha" label="Watch OpenStreetMap yards from" unit="ha" value={s.shipyards_osm_min_ha} min={1} max={10000} step={10}
        note="Smaller makes the list longer (each yard keeps about 0.5 MB a check). New Zealand and Australian yards are watched at any size." save={(v) => save({ shipyards_osm_min_ha: v })} />
      <Toggle k="shipyards_watch" label="Count hulls afloat from radar" hint="Checks each yard from the newest Sentinel-1 radar picture while the app runs (Planetary Computer, no key). Off: no checks; what is kept stays, and the map layer shows no counts."
        on={s.shipyards_watch} set={(v) => save({ shipyards_watch: v })} />
      <Field k="shipyards_every" label="Check each yard" hint="Monthly keeps about 0.5 MB a yard a month; fortnightly sees launches sooner and keeps twice as much.">
        <select value={s.shipyards_every} onChange={(e) => save({ shipyards_every: e.target.value as Settings["shipyards_every"] })} aria-label="Check each yard">
          <option value="monthly">Monthly</option><option value="fortnightly">Fortnightly</option>
        </select>
      </Field>
      <Toggle k="shipyards_new_ships" label="New ships first heard in a yard" hint="Once a day, looks in the ships this app saved for ones whose first signal came from inside a yard. Off: the yard cards show no new ships."
        on={s.shipyards_new_ships} set={(v) => save({ shipyards_new_ships: v })} />
      </Sec>
      <Sec id="sat-watches" title="Satellite watches">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        Satellite &gt; Dark ships, Disasters and events, New buildings and bare ground and My fields, and map layers Ë Radar ship spots, Ì Ships gone silent, Î Oil slicks,
        Í Disasters and events, Ï Possible new buildings, Ð Watched fields, Ò Forest alerts, Ó Tree cover lost and Ô Solar farms and wind turbines.
        Everything they show is a possible find with how sure it is and why, never a verdict.
      </p>
      <Toggle k="watch_dark_ships" label="Dark ship watches" hint="Radar ship spots from Global Fishing Watch (needs the free GFW_API_TOKEN), checked against the ships this app saved, and ships that went silent at sea. Off: both layers and the Dark ships tab stay empty."
        on={s.watch_dark_ships} set={(v) => save({ watch_dark_ships: v })} />
      <Toggle k="watch_optical_ships" label="Optical ship spots too" hint="Also Sentinel-2 optical spots: smaller, wooden and fibreglass boats radar misses, but only in daylight and clear sky. A second report to Global Fishing Watch per area."
        on={s.watch_optical_ships} set={(v) => save({ watch_optical_ships: v })} />
      <NumberField k="watch_dark_hours" label="Gone silent after" unit="hours" value={s.watch_dark_hours} min={2} max={168} step={1}
        note="A moving ship heard nothing from for this long counts as gone silent. Shorter finds more, most of them receiver gaps." save={(v) => save({ watch_dark_hours: v })} />
      <NumberField k="watch_dark_port_km" label="Away from ports by" unit="km" value={s.watch_dark_port_km} min={1} max={500} step={1}
        note="Ships last heard closer than this to a port are left out (they are usually berthed or at anchor)." save={(v) => save({ watch_dark_port_km: v })} />
      <Toggle k="watch_disasters" label="Disasters and events" hint="GDACS orange and red alerts and Copernicus EMS emergency maps, with before and after pictures. Off: the Events tab and layer stay empty."
        on={s.watch_disasters} set={(v) => save({ watch_disasters: v })} />
      <Toggle k="watch_slicks" label="Oil slicks" hint="Possible slicks found in radar pictures by SkyTruth Cerulean. Off: the layer stays empty."
        on={s.watch_slicks} set={(v) => save({ watch_slicks: v })} />
      <Toggle k="watch_plant_heat" label="Are the plants running" hint="Once a day, NASA FIRMS's hot spots (no key) are matched against the refineries, LNG terminals and coal, gas and oil power plants of 300 MW or more on the map. After a few weeks each plant has a usual share of hot days, and a plant that goes quiet, or shows heat for the first time, becomes a find. Off: nothing is read."
        on={s.watch_plant_heat} set={(v) => save({ watch_plant_heat: v })} />
      <Toggle k="watch_meetings" label="Ships meeting at sea" hint="Global Fishing Watch's encounters (two ships side by side far from port) and loitering (ships waiting about) around New Zealand, your places and the busiest ship-to-ship transfer spots, read twice a day (needs the free GFW_API_TOKEN). Off: nothing is read and the Meetings tab only answers when you ask."
        on={s.watch_meetings} set={(v) => save({ watch_meetings: v })} />
      <Toggle k="watch_night_lights" label="Night lights" hint="NASA Black Marble (needs the free EARTHDATA_TOKEN): New Zealand's main cities and your places, this month against the same month a year before, and disasters night by night (lights going out). A few tiles of 10 to 60 MB a month, read and thrown away. Off: nothing is read."
        on={s.watch_night_lights} set={(v) => save({ watch_night_lights: v })} />
      <Toggle k="watch_crop_health" label="Crop health by province" hint="NOAA's Vegetation Health Index (no key), weekly, for every province of the main growers of wheat, maize, rice and soybeans and New Zealand's farm land, about 600 small requests a second apart once a week. Off: nothing is read."
        on={s.watch_crop_health} set={(v) => save({ watch_crop_health: v })} />
      <Toggle k="watch_mines" label="Mine activity" hint="While the app runs, reads the bare ground in and around the biggest mines, New Zealand's and those in your places from Esri's yearly 10 m land cover since 2017, two mines every half hour, and says which are growing or shrinking (Satellite > Flares and mines). Needs the mines loaded (Mines, below). Off: not read."
        on={s.watch_mines} set={(v) => save({ watch_mines: v })} />
      <Toggle k="watch_buildings" label="Buildings and land" hint="Possible new buildings, buildings gone and new bare ground (mines, quarries, building sites), worked out from Esri's yearly 10 m land cover maps for the areas you look at. Off: the tab and layer stay empty."
        on={s.watch_buildings} set={(v) => save({ watch_buildings: v })} />
      <Toggle k="watch_linz_outlines" label="NZ building counts from LINZ" hint="Buildings in LINZ's outlines per district, counted when you press Count now (needs a free LINZ_DATA_API_KEY). Off: the table is hidden."
        on={s.watch_linz_outlines} set={(v) => save({ watch_linz_outlines: v })} />
      <Toggle k="watch_fields" label="Field watch" hint="Greenness of the fields you add, from every clear Sentinel-2 picture (Planetary Computer, no key), read again every few days while the app runs. Off: nothing is read and the tab is empty."
        on={s.watch_fields} set={(v) => save({ watch_fields: v })} />
      <NumberField k="watch_fields_max" label="Fields at most" unit="fields" value={s.watch_fields_max} min={1} max={200} step={1}
        note="Each field reads about 200 pictures the first time (a few minutes), then only new ones." save={(v) => save({ watch_fields_max: v })} />
      <NumberField k="watch_fields_days" label="Read fields again every" unit="days" value={s.watch_fields_days} min={1} max={60} step={1}
        note="Sentinel-2 passes every 2 to 5 days; reading more often finds nothing new." save={(v) => save({ watch_fields_days: v })} />
      <Toggle k="zones_on" label="My zones" hint="Zones you draw (Satellite > My zones) are checked on their own timetables from the clearest new Sentinel-2 picture (Planetary Computer, no key), while the app runs and from the hourly refresh task; each check keeps its pictures and a report in var\\zones. Off: zones are only checked when you press Check now."
        on={s.zones_on} set={(v) => save({ zones_on: v })} />
      <NumberField k="zones_full_km" label="Full detail for zones up to" unit="km across" value={s.zones_full_km} min={5} max={300} step={5}
        note="Zones up to this wide keep 10 m pictures (a 50 km zone is about 1 MB a check). Wider zones keep coarser pictures so each check stays small." save={(v) => save({ zones_full_km: v })} />
      <Toggle k="zones_radar" label="Radar when cloudy" hint="After three cloudy checks in a row, a zone also keeps a Sentinel-1 radar picture, which sees through cloud. Off: cloudy checks keep nothing new."
        on={s.zones_radar} set={(v) => save({ zones_radar: v })} />
      <Toggle k="aerials_on" label="National aerial photos in Then and now" hint="Then and now lists the free national aerial photos of the Netherlands, France, Switzerland, Austria, Spain and the USA where they cover the place (8-60 cm), and NAIP's yearly US photos (Planetary Computer). The lists of years are read once a month. My zones also say when a new year covers a zone. Off: only LINZ, Esri and Sentinel-2 pictures are offered."
        on={s.aerials_on} set={(v) => save({ aerials_on: v })} />
      <Toggle k="maxar_on" label="Maxar, Vantor, Planet and ICEYE pictures" hint="Reads the free catalogues of disaster pictures from Maxar (now Vantor, 30-50 cm) and Planet (about 50 cm to 4 m), and ICEYE's radar pictures, once a day for new releases (a few MB the first time, then only new events) and shows them wherever they cover a place: Then and now, Big events, Satellite > Disasters and events, and My zones (new releases over a zone come up in Worth a look). Tiles are cut from Maxar's files as you look and kept in var\\basemap\\maxar_tiles. Off: Maxar is not read and its pictures are not offered."
        on={s.maxar_on} set={(v) => save({ maxar_on: v })} />
      <Toggle k="lidar_on" label="Laser surveys (LiDAR, New Zealand)" hint="Reads LINZ's list of laser surveys (mostly paid for by councils) once a month and offers them: the Satellite > Laser surveys tab (what is available, by region and on a map), map layers for tree height, shaded ground, trees cut and grown and ground that moved (cut from LINZ's files as you look, zoom 12 and closer, kept in var\\basemap\\lidar), and the laser cards. No key. Off: none of these are read or shown."
        on={s.lidar_on} set={(v) => save({ lidar_on: v })} />
      <Toggle k="lidar_zones" label="Laser card for zones in New Zealand" hint="Each zone in New Zealand gets the trees, ground, buildings and changes between every survey that covers it, worked out once (about a minute per survey for a 10 km zone; tens of MB per survey kept in the zone's folder) and again when the zone's check finds a new survey. Off: zones have no laser card."
        on={s.lidar_zones} set={(v) => save({ lidar_zones: v })} />
      <Toggle k="lidar_places" label="Ready-made laser places (NZ cities)" hint="Works out the middle of ten main cities (Auckland, Hamilton, Tauranga, Napier, Gisborne, Palmerston North, Wellington, Nelson, Christchurch, Dunedin) when the app is quiet, about 50-150 MB each, and again when LINZ adds a survey. Off: they are only worked out when you press Work it out."
        on={s.lidar_places} set={(v) => save({ lidar_places: v })} />
      <Toggle k="bigevents_on" label="Big events" hint="Big quakes (USGS, GeoNet) and disasters (GDACS) open as events (Events > Big events) and are checked again hourly for a day, every 6 hours to a week and daily to the end, each check kept in var\\events. The first start also picks up the events of the last two weeks. Off: nothing opens on its own; you can still open an event from the news, the map or the list."
        on={s.bigevents_on} set={(v) => save({ bigevents_on: v })} />
      <NumberField k="bigevents_quake_min" label="Quakes anywhere from" unit="magnitude" value={s.bigevents_quake_min} min={4} max={9} step={0.1}
        note="6 opens about two or three events a week worldwide." save={(v) => save({ bigevents_quake_min: v })} />
      <NumberField k="bigevents_quake_near_min" label="Quakes near New Zealand or Australia from" unit="magnitude" value={s.bigevents_quake_near_min} min={3} max={9} step={0.1}
        note="5 near Tonga, Fiji, Vanuatu, Papua New Guinea and Indonesia opens about one event a day; raise it to 5.5 for fewer." save={(v) => save({ bigevents_quake_near_min: v })} />
      <NumberField k="bigevents_near_km" label="Near means within" unit="km" value={s.bigevents_near_km} min={100} max={5000} step={100}
        save={(v) => save({ bigevents_near_km: v })} />
      <NumberField k="bigevents_geonet_min" label="GeoNet quakes from" unit="magnitude" value={s.bigevents_geonet_min} min={3} max={9} step={0.1}
        save={(v) => save({ bigevents_geonet_min: v })} />
      <label className="small setting setting-inline">USGS loss alert that opens an event at any size{" "}
        <select value={s.bigevents_pager} onChange={(e) => save({ bigevents_pager: e.target.value })} aria-label="USGS PAGER alert that opens an event">
          <option value="green">Green and worse</option>
          <option value="yellow">Yellow and worse</option>
          <option value="orange">Orange and worse</option>
          <option value="red">Red only</option>
        </select></label>
      <label className="small setting setting-inline">GDACS alert that opens an event{" "}
        <select value={s.bigevents_gdacs} onChange={(e) => save({ bigevents_gdacs: e.target.value })} aria-label="GDACS alert that opens an event">
          <option value="orange">Orange and red</option>
          <option value="red">Red only</option>
        </select></label>
      <NumberField k="bigevents_keep_days" label="Check each event for" unit="days" value={s.bigevents_keep_days} min={3} max={365} step={1}
        note="After this the event is closed but kept with all its checks; nothing is deleted." save={(v) => save({ bigevents_keep_days: v })} />
      <NumberField k="bigevents_backfill_days" label="First start picks up" unit="days back" value={s.bigevents_backfill_days} min={0} max={60} step={1}
        note="Only used once. Events older than a week are checked once and closed." save={(v) => save({ bigevents_backfill_days: v })} />
      <Toggle k="bigevents_pictures" label="Satellite pictures for events" hint="Each check looks for new clear Sentinel-2 or radar pictures before and after, and keeps a small copy of each new pair (a few MB an event). Off: the event screen still shows pictures live, but none are kept."
        on={s.bigevents_pictures} set={(v) => save({ bigevents_pictures: v })} />
      <Toggle k="bigevents_news_search" label="Search the news for each event" hint="Each event looks for its own news by its place and kind: GDELT (news in 65 languages, searched through its translations) and Google News (regional English outlets), every 6 hours for its first two weeks. The app's own news feeds only carry big world stories, so smaller events are often missed without it. Off: only the Briefing's news is matched."
        on={s.bigevents_news_search} set={(v) => save({ bigevents_news_search: v })} />
      <Toggle k="bigevents_guess_place" label="Place news-only events from their headline" hint="When the news names an event that no official record (USGS, GeoNet, GDACS) has, such as a small fire or flood, each check asks OpenStreetMap for the town the headline names, inside the event's country, so the event gets a map and satellite pictures. Only those words are sent. The official record replaces it when one turns up. Off: such events wait with no map until a record is found."
        on={s.bigevents_guess_place} set={(v) => save({ bigevents_guess_place: v })} />
      <Toggle k="bigevents_notify" label="Browser notice for a new event" hint="While the app is open, the browser shows a notice when a new event opens (it asks for permission once). Off: new events show only on the Briefing card and the list."
        on={s.bigevents_notify} set={(v) => save({ bigevents_notify: v })} />
      <NumberField k="worth_a_look_count" label="Worth a look on the Briefing" unit="finds" value={s.worth_a_look_count} min={0} max={20} step={1}
        note="The best few new finds from every watch, at most two from one watch. 0 switches the card off. How loud each watch is follows your checks (Satellite > Farming regions and checks)." save={(v) => save({ worth_a_look_count: v })} />
      <Toggle k="watch_regions" label="Region signals" hint="Sample fields in each of 10 NZ farming regions and 122 overseas, read once a week from Sentinel-2 (Planetary Computer), rolled into one greener or browner than usual line per region and checked against rain and soil moisture (Open-Meteo, no key). Each field's land use is looked at again monthly and the field swapped if it has been built on, planted in trees or flooded. Off: nothing is read and the Regions tab is empty."
        on={s.watch_regions} set={(v) => save({ watch_regions: v })} />
      <Toggle k="watch_regions_world" label="Big farming regions round the world" hint="Adds 118 more regions to the region signals: the main grain, oilseed, rice, cotton, cane, cocoa, coffee, palm oil and pasture areas of North and Latin America, Europe, the Black Sea, Asia and Africa, and more of Australia. The first reading of all their sample fields takes a week or two in the background (each region gets its first fields early). Off: only NZ's 10 regions and Murray-Darling, the Corn Belt, Ukraine and Punjab are read."
        on={s.watch_regions_world} set={(v) => save({ watch_regions_world: v })} />
      <Toggle k="price_outlook_fetch" label="Long-term price forecasts beside the farming regions" hint="About once a month, reads the OECD-FAO Agricultural Outlook's world prices ten years ahead (wheat, maize, rice, soybeans, sugar, cotton, beef, dairy) from the OECD's data API, to draw after each price chart and set against the season. Off: only the World Bank's two-year forecasts (typed into the app) show."
        on={s.price_outlook_fetch} set={(v) => save({ price_outlook_fetch: v })} />
      <Toggle k="region_fill_daytime" label="Fill in new farming regions in the day too" hint="While sample fields wait for their first reading, a region round runs every 20 minutes whenever nobody has used the app for a couple of minutes, not only in quiet hours, and steps aside when you come back. Off: only in quiet hours, so new regions take weeks of nights to fill in."
        on={s.region_fill_daytime} set={(v) => save({ region_fill_daytime: v })} />
      <Toggle k="region_forecasts" label="Forecasts beside the farming regions" hint="Once a day per region, reads the weather for the next 16 days (Open-Meteo) and the coming months (ECMWF's seasonal forecast through Open-Meteo); once a week, USDA's production forecasts by country and crop (PSD Online, about 30 MB of downloads). Off: the regions show no weather outlook or USDA figures; the greenness guess ahead still shows."
        on={s.region_forecasts} set={(v) => save({ region_forecasts: v })} />
      <NumberField k="region_samples" label="Sample fields per region" unit="fields" value={s.region_samples} min={8} max={40} step={1}
        note="More fields make each region's line steadier and less thrown by one odd field, but take longer to read (each new field reads three years of pictures once). Regions that cannot find this many farmland places say so. Lowering it keeps the fields already picked." save={(v) => save({ region_samples: v })} />
      <NumberField k="region_check_days" label="Read each sample field again after" unit="days" value={s.region_check_days} min={5} max={30} step={1}
        note="Each field waits this long, plus its own fixed extra of up to a day so re-reads stay spread over the week. While new fields are still waiting for their first reading, re-reads wait longer (up to three times this) so the first readings catch up; then it goes back to this. Sentinel-2 passes about every 5 days." save={(v) => save({ region_check_days: v })} />
      <NumberField k="region_weather_budget" label="Weather calls a day for the farming regions" unit="calls" value={s.region_weather_budget} min={500} max={9000} step={250}
        note="Open-Meteo's free service allows 10,000 calls a day for the whole app (weather layers and city heat use it too) and counts a long request as many: a new region's rain, temperature and soil since 2015 is about 310 calls (enough for its rain check), 1991 to 2014 about 630 more, the years back to 1950 about 1,070 more. Lower: new regions get their rain checks more slowly. Higher: other weather in the app may be refused late in the day." save={(v) => save({ region_weather_budget: v })} />
      <Toggle k="watch_consents" label="Homes consented check" hint="Built-up land added in 10 NZ growth areas against new homes consented in the district (Stats NZ's monthly download, about 25 MB, no key). Off: not downloaded, and the check is empty."
        on={s.watch_consents} set={(v) => save({ watch_consents: v })} />
      <Toggle k="watch_forest_alerts" label="Forest loss layers" hint="Map layers Ò (plant loss alerts, last 90 days) and Ó (tree cover lost each year), drawn from Global Forest Watch's map tiles. Off: both layers stay empty."
        on={s.watch_forest_alerts} set={(v) => save({ watch_forest_alerts: v })} />
      <Toggle k="renewables_fetch" label="Solar farms and wind turbines" hint="A refresh reads Global Renewables Watch (about 450 MB, twice a year): every commercial solar farm and onshore wind turbine found in satellite pictures since 2017, for map layer Ô and two figures per country. Off: not read."
        on={s.renewables_fetch} set={(v) => save({ renewables_fetch: v })} />
      <Toggle k="flaring_fetch" label="Gas flares" hint="A refresh reads the World Bank's Global Gas Flaring Tracker (two Excel files, a few times a year): every flare the VIIRS satellites see, for map layer Ø, and gas flared and flaring intensity by country. Off: not read."
        on={s.flaring_fetch} set={(v) => save({ flaring_fetch: v })} />
      <Toggle k="mines_fetch" label="Mines" hint="A refresh reads the mining polygons once a year (about 100 MB): 45,000 mines outlined from satellite pictures, for map layer Ù, the land used by mines per country, and Mine activity. Off: not read, and Mine activity has nothing to watch."
        on={s.mines_fetch} set={(v) => save({ mines_fetch: v })} />
    </Sec>
    </>
  );
}

function BriefingSettings({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [words, setWords] = useState(s.news_watch_words.split(",").join(", "));
  useEffect(() => setWords(s.news_watch_words.split(",").join(", ")), [s.news_watch_words]);
  const flip = (letter: string, on: boolean) =>
    save({ map_open_layers: LAYER_TEXT.map(([l]) => l).filter((l) => (l === letter ? on : s.map_open_layers.includes(l))).join("") });
  return (
    <Sec id="briefing" title="Briefing and the map&apos;s events">
      <Field k="start_page" label="The app opens on" hint={START_PAGES.find(([id]) => id === s.start_page)?.[2]}>
        <div className="seg" role="group" aria-label="The app opens on">
          {START_PAGES.map(([id, label]) => (
            <button key={id} className={s.start_page === id ? "on" : ""} aria-pressed={s.start_page === id} onClick={() => save({ start_page: id })}>{label}</button>
          ))}
        </div>
      </Field>
      <NumberField k="briefing_days" label="Happening looks back" unit="days" value={s.briefing_days} min={1} max={90} step={1}
        note="The Briefing's first lane: CrisisWatch's month, news with a watch word, events and top news from this many days." save={(v) => save({ briefing_days: v })} />
      <Toggle k="briefing_since_visit" label="Open on “Since last visit”"
        hint="The Briefing looks back to your previous visit (visits within half an hour count as one): news, events, figures out, records and moves since then. Off: it opens on the look-back above. Which blocks it shows, and how many lines of each, is under Choose blocks on the Briefing itself."
        on={s.briefing_since_visit !== false} set={(v) => save({ briefing_since_visit: v })} />
      <Toggle k="on_this_day" label="On this day"
        hint="A block in the Yours lane of events that started on today's date in past years. Off hides it."
        on={s.on_this_day !== false} set={(v) => save({ on_this_day: v })} />
      <Field k="records_scope" label="Records cover" hint={s.records_scope === "all"
        ? "Every country and group: many more records, slower to work out the first time each day. Records need 10 years of figures, and daily figures count at most once a month."
        : "Your key countries (Settings > Discover). Records need 10 years of figures, and daily figures count at most once a month. The Records page can still show everywhere."}>
        <div className="seg" role="group" aria-label="Records cover">
          {([["key", "Key countries"], ["all", "Everywhere"]] as const).map(([v, t]) => (
            <button key={v} className={(s.records_scope ?? "key") === v ? "on" : ""} aria-pressed={(s.records_scope ?? "key") === v} onClick={() => save({ records_scope: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <NumberField k="screen_seconds" label="Screen mode turns every" unit="seconds" value={s.screen_seconds ?? 20} min={5} max={600} step={5}
        note="Today > Screen mode shows each panel this long. Esc leaves." save={(v) => save({ screen_seconds: v })} />
      <Toggle k="github_checks" label="Say when the app's own checks fail"
        hint="Once an hour, asks GitHub whether the latest code passed its tests, and says so in the morning note if not, so you can wait before running update.bat. Off: nothing is asked and the note leaves it out."
        on={s.github_checks !== false} set={(v) => save({ github_checks: v })} />
      <Toggle k="digest_on" label="Keep a weekly digest" hint="Briefing > Week: each Monday-to-Sunday week is made on the first visit after it ends and kept, so it reads the same later. Off: weeks are still shown, worked out each time, and nothing is kept (past weeks then show what the app holds now, not what it held then)."
        on={s.digest_on} set={(v) => save({ digest_on: v })} />
      <Field k="map_remember" label="Remember the map" hint={{
        always: "The Map link opens the map as you left it (panels, layers, years, pins, zoom and position), even after the app or browser was closed. Layouts > Start again gives a fresh map. Breaks: the opening layers below only apply after Start again.",
        visit: "As you left it while this browser stays open; a new browser window opens a fresh map with the layers below.",
        off: "Every visit to the Map link opens a fresh map with the layers below; what you had set up is lost when you leave (save it under Layouts to keep it).",
      }[s.map_remember ?? "always"]}>
        <div className="seg" role="group" aria-label="Remember the map">
          {([["always", "Always"], ["visit", "Until the browser closes"], ["off", "Off"]] as const).map(([v, t]) => (
            <button key={v} className={(s.map_remember ?? "always") === v ? "on" : ""} aria-pressed={(s.map_remember ?? "always") === v} onClick={() => save({ map_remember: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="map_open_layers" label="Layers the opening map turns on" hint="Only a fresh map (first visit, Start again, or Remember the map off); layouts and links keep their own layers. None ticked: a plain map.">
        <div>{LAYER_TEXT.map(([l, label]) => (
          <label key={l} style={{ marginRight: 10, whiteSpace: "nowrap" }}>
            <input type="checkbox" checked={s.map_open_layers.includes(l)} onChange={(e) => flip(l, e.target.checked)} /> {label}
          </label>))}</div>
      </Field>
      <Field k="map_window" label="Default time window" hint="For events, news, earthquakes and storms on the map; each map can change it in its Layers panel.">
        <div className="seg" role="group" aria-label="Default time window">
          {(["7d", "30d", "90d", "1y"] as const).map((w) => (
            <button key={w} className={s.map_window === w ? "on" : ""} aria-pressed={s.map_window === w} onClick={() => save({ map_window: w })}>
              {{ "7d": "7 days", "30d": "30 days", "90d": "90 days", "1y": "This year" }[w]}
            </button>
          ))}
        </div>
      </Field>
      <div id="watch-words" />
      <Field label="News watch words" hint="News that names one of these and a country goes on the map (hollow until a dataset confirms it) and into the Briefing. Commas between words; short phrases work. Empty: no news on the map.">
        <textarea value={words} rows={3} style={{ width: "min(520px, 100%)" }} aria-label="News watch words"
          onChange={(e) => setWords(e.target.value)} onBlur={() => save({ news_watch_words: words })} />
      </Field>
      <NumberField k="news_watch_outlets" label="Outlets before it shows" unit="outlets" value={s.news_watch_outlets} min={1} max={5} step={1}
        note="1 shows a story as soon as one outlet has it. More waits for others to report it too: fewer false alarms, but slower, and stories from one outlet never show."
        save={(v) => save({ news_watch_outlets: v })} />
      <Toggle k="news_watch_headline" label="Only when the headline has the word" hint="On: a story counts as reported only when its headline has a watch word. Off: the word may be anywhere in the summary, which finds a few more events but also many stories that only mention one as background (&quot;since the invasion&quot;, &quot;after last year's protests&quot;)."
        on={s.news_watch_headline} set={(v) => save({ news_watch_headline: v })} />
      <Toggle k="news_previews" label="Read article pages for pictures" hint="Opening a news item on the map reads that one article's page once (and keeps it) for the picture and summary it offers link previews. Off: the news panel shows only what the feeds gave, so items from Wikipedia and some feeds have no picture and a short summary."
        on={s.news_previews} set={(v) => save({ news_previews: v })} />
      <Toggle k="newsdesk_on" label="Newsdesk stories" hint="Newsdesk is the separate news app (collects many outlets and languages and groups them into stories). On: the Briefing shows its Top stories and each country page its In the news card. Off: nothing from Newsdesk shows: neither card, nor its weekly report, forecasts, war updates or map layer below."
        on={s.newsdesk_on} set={(v) => save({ newsdesk_on: v })} />
      <Toggle k="newsdesk_week" label="Newsdesk's weekly report in the Week digest" hint="On: Briefing > Week shows Newsdesk's write-up of the week (its top stories, storylines rising and gone quiet, its local model's overview), and keeps it with the digest. Off: the Week digest leaves it out; a digest already kept keeps it."
        on={s.newsdesk_week} set={(v) => save({ newsdesk_week: v })} />
      <Toggle k="newsdesk_forecasts" label="Newsdesk's forecasts" hint="On: Newsdesk's storyline chances (escalates, calms down or ends within 30 and 90 days) show in Forecasts > Coming up, and every one Newsdesk has scored shows in Look back and the Track record, graded against its base rate. Off: Predictions leaves them out."
        on={s.newsdesk_forecasts} set={(v) => save({ newsdesk_forecasts: v })} />
      <Toggle k="newsdesk_war_updates" label="Newsdesk's war updates on Wars and the map" hint="On: each war's page lists Newsdesk's war updates of the last 24 hours (unchecked Telegram posts, translated, tagged escalation, calming or development), the Current wars list counts them, and the Fighting and unrest map layer draws them. Off: none of these show."
        on={s.newsdesk_war_updates} set={(v) => save({ newsdesk_war_updates: v })} />
      <Toggle k="newsdesk_highlights" label="Newsdesk's Worth a look" hint="On: the Briefing's From the news desk card shows what Newsdesk's own checks found (early signs before big stories, big stories New Zealand media missed, likely campaigns, names suddenly linked, under-covered countries, the quickest outlet), each country page shows the finds naming it, and the map can draw Under-covered in the news. Off: none of these show."
        on={s.newsdesk_highlights} set={(v) => save({ newsdesk_highlights: v })} />
      <Toggle k="newsdesk_upcoming" label="Newsdesk's Coming up and alerts" hint="On: Forecasts > Release calendar adds From the news (dates, deadlines, threats and predictions named in the news, next 30 days), each country page shows those naming it, and the Briefing's From the news desk card shows alerts on Newsdesk's watched storylines. Off: none of these show."
        on={s.newsdesk_upcoming} set={(v) => save({ newsdesk_upcoming: v })} />
      <TextField k="newsdesk_url" label="Newsdesk address" value={s.newsdesk_url} placeholder="http://127.0.0.1:8020"
        note="Where Newsdesk answers. When it does not, its summary file is read from the folder below."
        save={(v) => save({ newsdesk_url: v })} />
      <TextField k="newsdesk_folder" label="Newsdesk folder" value={s.newsdesk_folder} placeholder="blank: a Newsdesk folder beside the worldmodel folder"
        note="worldmodel also writes its groups (EU, NATO, ASEAN ...) to var\in\names.json there, so Newsdesk can tag stories about them."
        save={(v) => save({ newsdesk_folder: v })} />
      <p className="caption">News is fetched when the Briefing or Discover &gt; News is opened (Settings &gt; Discover: sources and how often).</p>
    </Sec>
  );
}

function TextField({ k, label, value, placeholder, note, save }: { k?: string; label: string; value: string; placeholder?: string; note?: string; save: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const commit = () => { if (text.trim() !== value) save(text.trim()); };
  return (
    <Field k={k} label={label} hint={note}>
      <input type="text" value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)} onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()} aria-label={label} style={{ width: 260 }} />
    </Field>
  );
}

// The inbox and Downloads, the scheduled refresh and backups.
function LookingAfter({ s, save }: { s: Settings; save: (p: Partial<Settings>) => Promise<void> }) {
  const [u, setU] = useState<Upkeep | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const { job, start } = useJob();
  const load = () => api.upkeep().then(setU).catch(() => {});
  useEffect(() => { load(); }, [s.backup_folder]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (job && !job.running && (job.kind === "backup" || job.kind === "nas")) load(); }, [job?.running]); // eslint-disable-line react-hooks/exhaustive-deps
  const schedule = async (patch: { on?: boolean; often?: string; day?: string; time?: string; wake?: boolean }) => {
    const on = patch.on ?? s.schedule_on;
    try {
      const r = await api.setSchedule(on, patch.often ?? s.schedule_often, patch.day ?? s.schedule_day, patch.time ?? s.schedule_time,
        patch.wake ?? s.schedule_wake);
      setNote(r.message);
      if (r.ok) await saveSettings({ schedule_on: on, schedule_often: (patch.often ?? s.schedule_often) as Settings["schedule_often"],
        schedule_day: patch.day ?? s.schedule_day, schedule_time: patch.time ?? s.schedule_time, schedule_wake: patch.wake ?? s.schedule_wake });
      load();
    } catch (e) { setNote(String((e as Error).message || e)); }
  };
  const times = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);
  return (
    <Sec id="looking-after" title="Looking after the data">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        The <Link href="/todo">To do</Link> page lists what needs you; <Link href="/data">Data status</Link> has every source and can switch sources off.
      </p>
      <h3>Inbox</h3>
      <Toggle k="inbox_downloads" label="Also look in my Downloads folder"
        hint="Files downloaded in the last days whose source the app is sure of (by name, a file like it loaded before, or the site it came from) are copied into that source's folder and loaded. Downloads itself is never changed. Off: only the var\inbox folder is read, so you move files there yourself."
        on={s.inbox_downloads} set={(v) => save({ inbox_downloads: v })} />
      <NumberField k="inbox_downloads_days" label="Days back to look in Downloads" unit="days" value={s.inbox_downloads_days} min={1} max={365} step={1} save={(v) => save({ inbox_downloads_days: v })} />
      <TextField k="inbox_downloads_folder" label="Downloads folder" value={s.inbox_downloads_folder} placeholder="Your own Downloads folder" note="Leave blank unless your browser saves somewhere else."
        save={(v) => save({ inbox_downloads_folder: v })} />
      <Toggle k="refresh_alongside" label="Fetch slow sites alongside the rest"
        hint="About a dozen sources are slow only because the refresh waits politely between requests (Global Firepower, NSIDC sea ice, Metaculus, IODA, Polymarket, WHO flu, port weather, GIE gas storage, OpenStreetMap power sites, GDACS and others). Each site gets a lane of its own, up to 4 at once, while the other sources go on; each site still gets one request at a time with the same gaps. Off: every source is fetched in turn, which takes much longer."
        on={s.refresh_alongside} set={(v) => save({ refresh_alongside: v })} />
      <h3>Rebuilding</h3>
      <Toggle k="build_reuse" label="Reuse what has not changed"
        hint="A refresh that brought in nothing new leaves the warehouse as it is instead of building it again, and a build reuses the slow steps whose inputs are the same as last time (the hospital merge, each map layer's dots by country, port pressure). Off: every refresh rebuilds everything from scratch, which takes longer but nothing else changes. Run worldmodel-data build --force to rebuild once."
        on={s.build_reuse} set={(v) => save({ build_reuse: v })} />
      <Toggle k="warm_after_build" label="Warm slow pages after a build"
        hint="A minute after a new build appears (and once a day), the app works out the answers behind its slowest pages (Briefing, Discover, Scorecard, Coming up, Port watch, City stress, Connections, Sectors, the economy grid, and with the next setting on, Stress now's Past view, Trouble ahead's Past view, Pressures, Climate, Long history, map layer Details and more) so they open at once. Off: each is worked out the first time you open it after a build, which can take several seconds to minutes."
        on={s.warm_after_build} set={(v) => save({ warm_after_build: v })} />
      <Toggle k="marketmonitor_file" label="Market symbols file for other apps"
        hint="After each new build (and once a day), writes var\out\marketmonitor.json: every market symbol the app can match (currencies, share indices, bond yields, commodities, crypto, central banks) with its latest value, changes, a year of points, related country figures, the 30-day range and the next releases. A market-watching app on this PC reads it. It takes about a minute. Off: the file is not written or updated; GET /api/v1/marketmonitor/symbol/... still answers."
        on={s.marketmonitor_file} set={(v) => save({ marketmonitor_file: v })} />
      <Toggle k="prebuilt_keep" label="Keep slow answers on disk"
        hint="Answers that only change with a new build (Stress now's Past view, Trouble ahead's Past view, the pressures, Sectors, Climate, Cities, Long history, map layer Details and more) are saved in var\prebuilt for this build and the one before (a few tens of MB), so after a restart they open in a moment. Off: they are kept in memory only, so after each restart or refresh the first visit to each works it out again, which can take seconds to minutes."
        on={s.prebuilt_keep} set={(v) => save({ prebuilt_keep: v })} />
      <Toggle k="prebuilt_stale" label="Show the last copy while a new one is made"
        hint="Just after a refresh, a kept page whose new copy is not ready yet opens at once with the copy from the build before, under a note saying it is the past copy and when it was made; the new copy is made in the background and Reload shows it. Off: the page waits for the new copy, which can take seconds to minutes."
        on={s.prebuilt_stale} set={(v) => save({ prebuilt_stale: v })} />
      <h3>Scheduled refresh</h3>
      <Toggle k="schedule_on" label="Refresh by itself"
        hint={u?.schedule.available === false ? "Only on Windows: a Windows scheduled task runs refresh.bat." :
          "A Windows scheduled task runs refresh.bat while you are signed in; the Briefing shows what came in. If the PC is off or asleep then, it runs when the PC is next on. update.bat sets the task up. Off: nothing is fetched until you run refresh.bat or press Refresh."}
        on={s.schedule_on} set={(v) => schedule({ on: v })} />
      <Field k="schedule_often" label="When" hint={u?.schedule.exists ? `Windows has it${u.schedule.next_run ? `; next run ${u.schedule.next_run}` : ""}.` : "Not set up in Windows."}>
        <select value={s.schedule_often} onChange={(e) => schedule({ often: e.target.value })} aria-label="How often">
          <option value="weekly">Weekly</option><option value="daily">Every night</option></select>
        {s.schedule_often === "weekly" && <select value={s.schedule_day} onChange={(e) => schedule({ day: e.target.value })} aria-label="Day">
          {["mon", "tue", "wed", "thu", "fri", "sat", "sun"].map((d) => <option key={d} value={d}>{d[0].toUpperCase() + d.slice(1)}</option>)}</select>}
        <select value={s.schedule_time} onChange={(e) => schedule({ time: e.target.value })} aria-label="Time">
          {times.map((t) => <option key={t} value={t}>{t}</option>)}</select>
      </Field>
      <Toggle k="schedule_wake" label="Wake the PC to refresh"
        hint="On: Windows wakes a sleeping PC for the scheduled refresh (it does not turn on a PC that is shut down). Off: a night the PC is asleep, the refresh runs when it next wakes."
        on={s.schedule_wake} set={(v) => schedule({ wake: v })} />
      {note && <p className="small muted">{note}</p>}
      <Timetables s={s} save={save} remake={() => schedule({})} />
      <Toggle k="refresh_note" label="Note on last night's refresh"
        hint="The Briefing opens with what the scheduled refresh brought in, what failed and when the new build went live, until you close it. Off: see Data status instead."
        on={s.refresh_note} set={(v) => save({ refresh_note: v })} />
      <Toggle k="selfcheck_weekly" label="Check the app each week"
        hint="Once a week, after a new build, the app asks every API call, collector and source itself and keeps the result (Self check > Past checks), so slow decline shows up. Off: only checks you run on the Self check page are kept."
        on={s.selfcheck_weekly} set={(v) => save({ selfcheck_weekly: v })} />
      <NumberField k="address_check_days" label="Check download addresses every" unit="days" value={s.address_check_days} min={0} max={90} step={1}
        note="A refresh asks whether the files of sources not due that day are still where they were (one small request each), so a moved file shows on Data status before its source is next fetched. 0: never."
        save={(v) => save({ address_check_days: v })} />
      <Toggle k="quiet_check" label="Notice figures that go quiet"
        hint="After each build the app looks for figures that stopped being updated although their download still works, for some countries or all (Data status > Needs a look), and says so under their charts. Off: a source can stop without you being told."
        on={s.quiet_check} set={(v) => save({ quiet_check: v })} />
      <Toggle k="layout_check" label="Notice layout changes"
        hint="Each new download's files, columns and units are compared with the last one's. Off: renamed columns and changed units are only caught if the reader fails or the build's own checks stop them."
        on={s.layout_check} set={(v) => save({ layout_check: v })} />
      {s.layout_check && <Toggle k="layout_hold" label="Hold back suspicious downloads"
        hint="When old values all moved by the same factor, or a missing column emptied a figure, the app keeps the old data and asks you on To do. Off: such a download goes live, listed under Layout changed."
        on={s.layout_hold} set={(v) => save({ layout_hold: v })} />}
      <h3>Backups</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>
        A backup holds what only you can replace: the files you saved by hand (var\manual), your settings, predictions, highlights and
        layouts (var\user) and the names of your keys (.env). Downloads and builds are left out; a refresh makes them again.
      </p>
      <Toggle k="backup_on_update" label="Back up when update.bat runs" hint="Once a day at most, before the update rebuilds anything. Off: only when you press Back up now."
        on={s.backup_on_update} set={(v) => save({ backup_on_update: v })} />
      <TextField k="backup_folder" label="Backup folder" value={s.backup_folder} placeholder={u?.backup_folder ?? "worldmodel-backups beside the worldmodel folder"}
        note={u ? `Now: ${u.backup_folder}` : undefined} save={(v) => save({ backup_folder: v })} />
      <div id="keep-backups" />
      <Toggle k="backup_nightly" label="Back up after the scheduled refresh"
        hint="After each scheduled refresh, the files that changed since the last backup are backed up (a full backup when one is due). Off: backups only when update.bat runs or you press Back up now."
        on={s.backup_nightly} set={(v) => save({ backup_nightly: v })} />
      <NumberField k="backup_full_days" label="A full backup every" unit="days" value={s.backup_full_days} min={1} max={90} step={1}
        note="Backups in between hold only the files that changed, so they are small. To get files back: worldmodel-data restore <backup name> puts them, as they were then, in var\restored (the live folders are not touched)."
        save={(v) => save({ backup_full_days: v })} />
      <NumberField k="backup_keep" label="Full backups kept" unit="" value={s.backup_keep} min={1} max={100} step={1}
        note="Each with the smaller backups after it. Older backups the app made (worldmodel-backup-*.zip) are removed; nothing else in the folder is touched." save={(v) => save({ backup_keep: v })} />
      <Toggle k="backup_keys" label="Put the keys themselves in backups"
        hint="Off: a backup lists which keys were set (.env.names) so you can type them in again after a restore. On: the whole .env goes in, keys and the ACLED password in plain text, as the zips are not encrypted; keep the backup folder private."
        on={s.backup_keys} set={(v) => save({ backup_keys: v })} />
      <NumberField k="backup_big_mb" label="Leave out files bigger than" unit="MB" value={s.backup_big_mb} min={0} max={100000} step={50}
        note="Big downloads (trade or map files) the site can give again; 0 keeps everything." save={(v) => save({ backup_big_mb: v })} />
      <Field label="Back up now" hint={u?.backups[0] ? `Last: ${u.backups[0].name} (${(u.backups[0].bytes / 1024 ** 2).toFixed(1)} MB${u.backups[0].kind === "changes" ? ", changed files only" : ""}); ${u.backups.filter((b) => b.kind !== "changes").length} full and ${u.backups.filter((b) => b.kind === "changes").length} smaller kept. Back up now makes a full one.` : "No backup yet."}>
        <button disabled={!!job?.running} onClick={() => start("backup")}>{job?.running && job.kind === "backup" ? "Backing up…" : "Back up now"}</button>
      </Field>
      {job?.kind === "backup" && !job.running && job.lines.length > 0 && <p className="small muted">{job.lines.slice(-3).join(" ")}</p>}
      <h3 id="nas-backup">Weekly copy on a NAS</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>
        A second copy on a network drive, so a failed disk in this PC loses nothing. After the scheduled refresh, once a week, the same
        files go to a worldmodel folder on the NAS, with (unless switched off below) what the app gathered over time and cannot fetch again.
        If the NAS is off or asleep, the next refresh tries again.
      </p>
      <TextField k="nas_backup_folder" label="NAS folder" value={s.nas_backup_folder}
        placeholder={u?.nas?.from_env && u.nas.folder ? u.nas.folder.replace(/[\\/]worldmodel$/, "") : "\\\\server\\Backups"}
        note={u?.nas?.folder ? `Copies go to ${u.nas.folder}${u.nas.from_env ? " (NAS_BACKUP_FOLDER in .env)" : ""}.` : "Blank: no NAS copy (unless NAS_BACKUP_FOLDER is set in .env)."}
        save={(v) => save({ nas_backup_folder: v })} />
      <NumberField k="nas_backup_days" label="Copy to the NAS every" unit="days" value={s.nas_backup_days} min={1} max={90} step={1}
        note="Counted from the last copy that worked." save={(v) => save({ nas_backup_days: v })} />
      <NumberField k="nas_backup_full_days" label="A full NAS copy every" unit="days" value={s.nas_backup_full_days} min={7} max={365} step={1}
        note="The copies in between hold only what changed. To get files back: worldmodel-data restore <name> --nas (into var\restored; the live folders are not touched)."
        save={(v) => save({ nas_backup_full_days: v })} />
      <NumberField k="nas_backup_keep" label="Full NAS copies kept" unit="" value={s.nas_backup_keep} min={1} max={52} step={1}
        note="Each with the weekly copies after it. Older worldmodel-backup-*.zip files in the NAS worldmodel folder are removed; nothing else on the NAS is touched."
        save={(v) => save({ nas_backup_keep: v })} />
      <Toggle k="nas_backup_gathered" label="Also what the app gathered"
        hint="The planes, ships and flights seen (var\live), the app's own forecast record, events, watched zones and projects, shipyards, road counts and saved news pictures: a few GB at first, then a few hundred MB a week. Off: the NAS copy holds only what the local backup holds, and that history is lost if this disk fails."
        on={s.nas_backup_gathered} set={(v) => save({ nas_backup_gathered: v })} />
      <NumberField k="nas_backup_big_mb" label="Leave out of the NAS copy files bigger than" unit="MB" value={s.nas_backup_big_mb} min={0} max={100000} step={50}
        note="0 keeps everything." save={(v) => save({ nas_backup_big_mb: v })} />
      <Field label="Copy to the NAS now" hint={!u?.nas?.folder ? "Set a NAS folder first." :
        [u.nas.last_ok ? `Last copy: ${u.nas.last_ok.replace("T", " ")}${u.nas.last_file ? ` (${u.nas.last_file}, ${u.nas.last_mb} MB)` : ""}.` : "No NAS copy yet.",
         u.nas.error && u.nas.last_try && u.nas.last_try !== u.nas.last_ok ? `Last try ${u.nas.last_try.replace("T", " ")} failed: ${u.nas.error}.` : "",
         u.nas.due ? "Due: made after the next scheduled refresh." : ""].filter(Boolean).join(" ")}>
        <button disabled={!!job?.running || !u?.nas?.folder} onClick={() => start("nas")}>{job?.running && job.kind === "nas" ? "Copying…" : "Copy to the NAS now"}</button>
      </Field>
      {job?.kind === "nas" && !job.running && job.lines.length > 0 && <p className="small muted">{job.lines.slice(-3).join(" ")}</p>}
    </Sec>
  );
}

// One setting row (see SettingRow): k is the setting's key, for its link, the changed mark and Find.
function Field({ k, label, hint, off, children }: { k?: string; label: string; hint?: string; off?: boolean; children: React.ReactNode }) {
  return <SettingRow k={k} label={label} hint={hint} off={off}>{children}</SettingRow>;
}

function Toggle({ k, label, hint, on, set }: { k?: string; label: string; hint?: string; on: boolean; set: (v: boolean) => void }) {
  return (
    <Field k={k} label={label} hint={hint} off={!on}>
      <label className="switch">
        <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} aria-label={label} />
        <span>{on ? "On" : "Off"}</span>
      </label>
    </Field>
  );
}

// A number that saves when you leave the box or press Enter, held to its range.
function NumberField({ k, label, unit, value, min, max, step, note, save }: {
  k?: string; label: string; unit?: string; value: number; min: number; max: number; step: number; note?: string; save: (v: number) => void;
}) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const v = Number(text);
    if (!Number.isFinite(v)) return setText(String(value));
    const held = Math.min(max, Math.max(min, v));
    setText(String(held));
    if (held !== value) save(held);
  };
  return (
    <Field k={k} label={label} hint={note}>
      <input type="number" value={text} min={min} max={max} step={step} onChange={(e) => setText(e.target.value)}
        onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()} aria-label={label} />
      {unit && <span className="muted"> {unit}</span>}
    </Field>
  );
}

function ClearHistory() {
  const [all, setAll] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const clear = async () => {
    if (!window.confirm(all ? "Delete the whole history, starred entries too?" : "Delete the history, keeping starred entries?")) return;
    const r = await api.clearHistory(!all).catch((e) => ({ deleted: -1, error: String(e.message || e) }));
    setMsg(r.deleted >= 0 ? `Deleted ${r.deleted} entries.` : "Could not clear the history.");
  };
  return (
    <>
      <label className="small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> starred too</label>{" "}
      <button onClick={clear}>Clear history</button>
      {msg && <span className="small muted"> {msg}</span>}
    </>
  );
}

type TileArea = { id: string; set: string; t: string; name: string; bbox: number[]; minzoom: number; maxzoom: number; tiles: number; bytes: number; missing: number; saved: string };
type TileStatus = { areas: TileArea[]; size: string; job: { state: string; step?: string; done?: number; total?: number; error?: string };
  starter_done: boolean; starter_size: string };
type TileCheck = { tiles: number; size: string; fits: boolean; why: string | null };
const SET_NAME: Record<string, string> = { relief: "Relief", satellite: "Satellite", night: "Night lights", aerial: "Aerial photos (LINZ)", satyears: "Satellite by year" };
// Places in New Zealand offered for saving aerial photos (a whole country at zoom 15 would be far too big).
const NZ_SAVE_PLACES: Record<string, number[]> = {
  Auckland: [174.60, -37.05, 174.95, -36.75], Hamilton: [175.20, -37.84, 175.36, -37.71], Tauranga: [176.05, -37.76, 176.35, -37.60],
  Wellington: [174.70, -41.35, 174.95, -41.10], Christchurch: [172.50, -43.62, 172.78, -43.42], Queenstown: [168.60, -45.06, 168.78, -44.97],
  Dunedin: [170.42, -45.92, 170.56, -45.84],
};

// Relief, satellite and night lights: how they look, where they come from, and the copies saved here.
function MapPictures({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [st, setSt] = useState<TileStatus | null>(null);
  const [area, setArea] = useState<{ set: string; t: string; country: string; maxzoom: number }>({ set: "relief", t: "-", country: "NZL", maxzoom: 10 });
  const [chk, setChk] = useState<TileCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const refresh = () => fetch("/api/v1/tiles").then((r) => r.json()).then(setSt).catch(() => setSt(null));
  useEffect(() => { refresh(); }, []);
  useEffect(() => {
    if (st?.job.state !== "running") return;
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  }, [st?.job.state]);
  useEffect(() => setChk(null), [area]);
  const post = async (path: string, body?: unknown) => {
    setErr(null);
    const r = await fetch(`/api/v1/tiles/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json();
    if (!r.ok) { setErr(j.detail ?? "That did not work"); return null; }
    return j;
  };
  const yearOf = (set: string, t: string) => (set === "night" ? (t === "-" ? "2016" : t) : set === "lcyears" ? (/^\d{4}$/.test(t) ? t : "2020")
    : set === "lc10" ? (/^\d{4}$/.test(t) ? t : "2024") : "-");
  const body = () => (area.set === "aerial"
    ? { set: "aerial", t: "aerial", bbox: NZ_SAVE_PLACES[area.country] ?? NZ_SAVE_PLACES.Christchurch, name: NZ_SAVE_PLACES[area.country] ? area.country : "Christchurch", minzoom: 0, maxzoom: area.maxzoom }
    : { set: area.set, t: yearOf(area.set, area.t), country: area.country, minzoom: 0, maxzoom: area.maxzoom });
  const drop = async (a: TileArea) => {
    if (!confirm(`Delete the saved ${SET_NAME[a.set] ?? a.set} for ${a.name}? The map fetches it online again when needed.`)) return;
    await fetch(`/api/v1/tiles/areas/${encodeURIComponent(a.id)}`, { method: "DELETE" });
    refresh();
  };
  const maxz = area.set === "night" ? 8 : area.set === "lcyears" ? 9 : area.set === "aerial" ? s.sharp_save_maxzoom : 14;
  return (
    <>
    <Sec id="maps" title="Maps: relief, satellite and night lights">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        A picture under the country colours, picked here or in any map&apos;s Layers panel (Background). Shaded relief comes from AWS Terrain Tiles
        (land heights and sea depths), the satellite picture is Sentinel-2 cloudless by EOX, and night lights are NASA&apos;s Black Marble.
      </p>
      <Field k="map_look" label="Background">
        <div className="seg" role="group" aria-label="Background">
          {([["plain", "Plain"], ["relief", "Shaded relief"], ["satellite", "Satellite (10 m)"], ["sharp", "Satellite (sharp)"], ["night", "Night lights"]] as const).map(([v, t]) => (
            <button key={v} className={s.map_look === v ? "on" : ""} aria-pressed={s.map_look === v} onClick={() => save({ map_look: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="map_style_default" label="Map style new maps open with" hint="Light is the app's own look. Deep Water (navy sea in depth bands, graphite land) and Signal (near-black, glowing lines) make shipping routes, chokepoints, sea ice and alliances stand out; only the map, its key and cards go dark. Each map can change its own in Layers > Look > Style.">
        <div className="seg" role="group" aria-label="Map style">
          {([["light", "Light"], ["deep", "Deep Water"], ["signal", "Signal"]] as const).map(([v, t]) => (
            <button key={v} className={(s.map_style_default ?? "light") === v ? "on" : ""} aria-pressed={(s.map_style_default ?? "light") === v} onClick={() => save({ map_style_default: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Toggle k="map_tour" label="Map tour button" hint="A small Tour button at the top of the main map: it flies round today's most-reported stories or the current wars, 12 seconds each, with pause, back and next. Off: no Tour bar, so no tours. The ✕ on the bar and Layers > Map look switch it too."
        on={s.map_tour !== false} set={(v) => save({ map_tour: v })} />
      <Field k="sharp_outside_nz" label="Satellite (sharp) outside New Zealand" hint="In New Zealand the sharp background is LINZ's aerial photos (needs the free LINZ_BASEMAPS_API_KEY: Data status > Keys you can add). Elsewhere: Esri World Imagery, about 0.5 m, shown straight from Esri for looking only (its terms do not allow saving it or giving it to AI), or the 10 m Sentinel-2 picture.">
        <div className="seg" role="group" aria-label="Sharp pictures outside New Zealand">
          {([["esri", "Esri World Imagery"], ["eox", "Stay at 10 m"]] as const).map(([v, t]) => (
            <button key={v} className={s.sharp_outside_nz === v ? "on" : ""} aria-pressed={s.sharp_outside_nz === v} onClick={() => save({ sharp_outside_nz: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <NumberField k="sharp_save_maxzoom" label="Aerial photos saved to zoom" value={s.sharp_save_maxzoom} min={10} max={20} step={1} note="Saved copies of LINZ's photos (Save an area below) stop here; closer is read online. 15 is about 4 m a pixel in New Zealand; each zoom closer is four times the size (Christchurch at 15 is about 20 MB, at 18 about 1 GB, at 20 over 15 GB)." save={(v) => save({ sharp_save_maxzoom: v })} />
      <Field k="relief_style" label="Relief style" hint="Height colours: green lowlands to brown mountains and blue seas. Grey: shading only, quiet under strong colours.">
        <div className="seg" role="group" aria-label="Relief style">
          {([["classic", "Height colours"], ["grey", "Grey"], ["satellite", "Over satellite"]] as const).map(([v, t]) => (
            <button key={v} className={s.relief_style === v ? "on" : ""} aria-pressed={s.relief_style === v} onClick={() => save({ relief_style: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <NumberField k="relief_shading" label="Hill shading" value={s.relief_shading} min={0} max={1} step={0.05} note="0 to 1; stronger makes mountains stand out more." save={(v) => save({ relief_shading: v })} />
      <NumberField k="map_colours_over" label="Country colours over a picture" value={s.map_colours_over} min={0} max={1} step={0.05} note="0 shows only the picture, 1 hides it. Countries without a figure are always left clear." save={(v) => save({ map_colours_over: v })} />
      <Field k="night_year" label="Night lights of" hint="NASA made whole-year pictures for 2012 and 2016; last night's picture is the newest but shows clouds and moonlight.">
        <select value={s.night_year} onChange={(e) => save({ night_year: e.target.value as Settings["night_year"] })}>
          <option value="2016">2016</option><option value="2012">2012</option><option value="latest">Last night</option>
        </select>
      </Field>
      <Toggle k="map_3d" label="3D" hint="Tilts the map and raises the land (right-drag or Ctrl-drag to turn and tilt). Slower on older PCs. Off: flat maps." on={s.map_3d} set={(v) => save({ map_3d: v })} />
      <NumberField k="map_3d_exaggeration" label="Raise the land by" unit="times" value={s.map_3d_exaggeration} min={1} max={5} step={0.5} save={(v) => save({ map_3d_exaggeration: v })} />
      <Toggle k="map_3d_buildings" label="3D buildings" hint="When 3D is on and the map is zoomed in close on a city, buildings stand up at their height (from OpenStreetMap, online base map only). Off: buildings stay flat." on={s.map_3d_buildings} set={(v) => save({ map_3d_buildings: v })} />
      <Field k="map_hexagons" label="Hexagons for crowded dot layers" hint="When a dot layer has more dots in view than the number below, count them into hexagons, shaded by how many each holds (Automatic), always do it (On), or never (Off: every dot is drawn, which can be slow and hard to read). Zoom in and the dots come back.">
        <select value={s.map_hexagons} onChange={(e) => save({ map_hexagons: e.target.value as Settings["map_hexagons"] })}>
          <option value="auto">Automatic (when crowded)</option><option value="on">On</option><option value="off">Off</option>
        </select>
      </Field>
      <NumberField k="map_hex_from" label="Automatic hexagons from" unit="dots in view" value={s.map_hex_from} min={100} max={100000} step={100} note="A layer turns to hexagons when it has more dots than this in view. Each layer can have its own choice (when crowded, always or never) beside it in Layers." save={(v) => save({ map_hex_from: v })} />
      <NumberField k="map_hex_px" label="Hexagon size" unit="px across" value={s.map_hex_px} min={10} max={80} step={2} note="Bigger hexagons count more dots each and show broad patterns; smaller ones keep more detail." save={(v) => save({ map_hex_px: v })} />
      <Toggle k="plain_map_borders" label="Borders on the plain map" hint="Country outlines on the world map when no figure is picked (None, plain map). Off: just the base map and the layers; outlines come back as soon as you pick a figure." on={s.plain_map_borders} set={(v) => save({ plain_map_borders: v })} />
      <Toggle k="map_globe" label="Globe" hint="Draws the world map as a globe you can drag to spin, with every layer, colour and background still on it (the globe button under the zoom buttons switches it too). Small maps on other pages stay flat. Off: the flat map." on={s.map_globe} set={(v) => save({ map_globe: v })} />
      <Toggle k="globe_space" label="Globe space look" hint="Dark sky round the globe with a blue glow, blue land and a dark sea, like a view from space. Countries with a figure keep their colours. Off: the page's own colours." on={s.globe_space} set={(v) => save({ globe_space: v })} />
      <Toggle k="globe_grid" label="Globe grid lines" hint="Lines of latitude and longitude every 15 degrees on the globe, so you can see which way it is turned." on={s.globe_grid} set={(v) => save({ globe_grid: v })} />
      <NumberField k="map_spike_height" label="Spikes: tallest spike" unit="px" value={s.map_spike_height} min={30} max={400} step={10} note="Layers drawn as spikes (Layers panel: the Spikes switch beside a layer) stand up to this height; the biggest figure in view is always this tall, so heights compare with it." save={(v) => save({ map_spike_height: v })} />
      <NumberField k="map_spike_width" label="Spikes: width" unit="px" value={s.map_spike_width} min={2} max={24} step={1} note="How wide each spike is at its foot. Thinner spikes keep crowded places apart." save={(v) => save({ map_spike_width: v })} />
      <Field k="map_spike_join" label="Spikes: join nearby" hint="Fighting and fires: points this close add up into one spike, which keeps busy places tidy and builds them into ranges. Off: one spike for every point (slower with many).">
        <div className="seg" role="group" aria-label="Spikes: join nearby">
          {([["0", "Off"], ["1", "Within 1°"], ["2", "Within 2°"]] as const).map(([v, t]) => (
            <button key={v} className={s.map_spike_join === v ? "on" : ""} aria-pressed={s.map_spike_join === v} onClick={() => save({ map_spike_join: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="map_spike_scale" label="Spikes: height" hint="In proportion: twice the figure, twice as tall, so the biggest towers over the rest. Square root: small figures show better.">
        <div className="seg" role="group" aria-label="Spikes: height">
          {([["linear", "In proportion"], ["sqrt", "Square root"]] as const).map(([v, t]) => (
            <button key={v} className={s.map_spike_scale === v ? "on" : ""} aria-pressed={s.map_spike_scale === v} onClick={() => save({ map_spike_scale: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Toggle k="map_spike_label" label="Spikes: label the tallest" hint="Writes the tallest spike's figure over its tip (for example 387 deaths)." on={s.map_spike_label} set={(v) => save({ map_spike_label: v })} />
      <Field k="map_tiles" label="Where the pictures come from" hint="Saved copies first: the map uses what is saved on this PC and fetches the rest online through the app (nothing extra is saved while you browse). Always online: straight from the sites, nothing read from this PC.">
        <div className="seg" role="group" aria-label="Picture source">
          {([["local_first", "Saved copies first"], ["online", "Always online"]] as const).map(([v, t]) => (
            <button key={v} className={s.map_tiles === v ? "on" : ""} aria-pressed={s.map_tiles === v} onClick={() => save({ map_tiles: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Toggle k="map_tiles_starter" label="Starter copies" hint={`Downloaded once in the background after the app starts: world relief to zoom 6, New Zealand's relief and satellite closer in, the whole world's satellite at overview zoom, 2016 night lights and land cover (the world at overview zoom, New Zealand closer in) (about ${st?.starter_size ?? "1 GB"}). Off: nothing is downloaded until you save an area below.`}
        on={s.map_tiles_starter} set={(v) => save({ map_tiles_starter: v })} />
      <Toggle k="landuse_nz_ready" label="Ready-made New Zealand land use" hint="The Land use in view table works out all of New Zealand once a month in the background (tens of thousands of the map's zoom 13 pieces, read and not kept), so New Zealand views answer in about a second. Off: every view is read piece by piece as you look, which takes longer for wide views."
        on={s.landuse_nz_ready} set={(v) => save({ landuse_nz_ready: v })} />
      <Field k="land_cover_years_keep" label="Yearly land cover maps" hint="ESA's land cover maps for the whole world to zoom 6, saved with the starter copies so the Land page's year slider is quick. Online only: each year is fetched as you look (slower, nothing stored). Esri's 10 m maps are always online unless you save an area below.">
        <div className="seg" role="group" aria-label="Yearly land cover maps">
          {([["every5", "Every 5 years (about 350 MB)"], ["every", "Every year (about 1.5 GB)"], ["none", "Online only"]] as const).map(([v, t]) => (
            <button key={v} className={s.land_cover_years_keep === v ? "on" : ""} aria-pressed={s.land_cover_years_keep === v} onClick={() => save({ land_cover_years_keep: v })}>{t}</button>
          ))}
        </div>
      </Field>
      {st && !st.starter_done && <p className="small"><button onClick={() => post("starter").then(refresh)} disabled={st.job.state === "running"}>Download the starter copies now</button></p>}

      </Sec>
      <Sec id="save-area" title="Save an area">
      <div className="chips-row" style={{ gap: 10, alignItems: "end" }}>
        <label className="small">Picture <select value={area.set} onChange={(e) => setArea({ ...area, set: e.target.value, country: e.target.value === "aerial" ? "Christchurch" : "NZL", maxzoom: Math.min(area.maxzoom, e.target.value === "night" ? 8 : 14) })}>
          <option value="relief">Relief</option><option value="aerial">Aerial photos (LINZ, New Zealand)</option><option value="satellite">Satellite</option><option value="night">Night lights</option><option value="landcover">Land cover</option>
          <option value="lcyears">Land cover by year (ESA, 300 m)</option><option value="lc10">Land cover by year (Esri, 10 m)</option></select></label>
        {(area.set === "lcyears" || area.set === "lc10") && <label className="small">Year <select value={yearOf(area.set, area.t)} onChange={(e) => setArea({ ...area, t: e.target.value })}>
          {(area.set === "lcyears" ? Array.from({ length: 29 }, (_, i) => 2020 - i) : Array.from({ length: 9 }, (_, i) => 2025 - i)).map((y) => <option key={y} value={String(y)}>{y}</option>)}</select></label>}
        {area.set === "night" && <label className="small">Year <select value={area.t === "-" ? "2016" : area.t} onChange={(e) => setArea({ ...area, t: e.target.value })}>
          <option value="2016">2016</option><option value="2012">2012</option></select></label>}
        {area.set === "aerial"
          ? <label className="small">Place <select value={area.country} onChange={(e) => setArea({ ...area, country: e.target.value })}>
              {Object.keys(NZ_SAVE_PLACES).map((p) => <option key={p}>{p}</option>)}</select></label>
          : <label className="small">Country (ISO code) <input value={area.country} size={5} onChange={(e) => setArea({ ...area, country: e.target.value.toUpperCase().slice(0, 3) })} /></label>}
        <label className="small">Down to zoom <select value={area.maxzoom} onChange={(e) => setArea({ ...area, maxzoom: Number(e.target.value) })}>
          {Array.from({ length: maxz - 3 }, (_, i) => i + 4).map((z) => <option key={z} value={z}>{z}{z === 8 ? " (towns)" : z === 11 ? " (suburbs)" : z === 14 ? " (streets)" : ""}</option>)}</select></label>
        <button onClick={() => post("check", body()).then((j) => j && setChk(j))}>Check size</button>
        <button disabled={!chk?.fits || st?.job.state === "running"} onClick={() => post("save", body()).then(refresh)}>Save</button>
      </div>
      {chk && <p className="small">{chk.tiles.toLocaleString()} tiles, about <b>{chk.size}</b>.{chk.why ? <span className="warn-text"> {chk.why}.</span> : " Fits within the map files limit."}</p>}
      {st?.job.state === "running" && <p className="small"><b>Saving:</b> {st.job.step}{st.job.total ? ` (${(st.job.done ?? 0).toLocaleString()} of ${st.job.total.toLocaleString()})` : ""}. You can leave this page.</p>}
      {st?.job.state === "failed" && <p className="small warn-text"><b>Not saved:</b> {st.job.error}</p>}
      {err && <p className="small warn-text">{err}</p>}
      {!!st?.areas.length && (
        <table className="summary-table" style={{ marginTop: 8 }}>
          <thead><tr><th>Picture</th><th>Area</th><th>Zoom</th><th className="num">Size</th><th>Saved</th><th /></tr></thead>
          <tbody>
            {st.areas.map((a) => (
              <tr key={a.id}>
                <td>{SET_NAME[a.set] ?? a.set}{a.set === "night" ? ` ${a.t}` : ""}</td>
                <td>{a.name}</td>
                <td>{a.minzoom}-{a.maxzoom}</td>
                <td className="num">{a.bytes >= 1e9 ? `${(a.bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(a.bytes / 1e6))} MB`}</td>
                <td className="small">{dayText(a.saved)}{a.missing ? ` (${a.missing} tiles missing)` : ""}</td>
                <td><button className="link" onClick={() => drop(a)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="caption">Saved pictures are kept in the data folder under basemap\tiles and count toward the map files limit ({st?.size ?? "nothing"} saved now).</p>

      </Sec>
      <Sec id="shapes" title="Map shapes and space">
      <Toggle k="map_true_size" label="Map shapes page" hint="True size (drag a country over another), the equal-area map and cartograms, worked out on this PC from the borders the app has. Off: the page is hidden from the menu." on={s.map_true_size} set={(v) => save({ map_true_size: v })} />
      <Toggle k="space_fetch" label="Solar system downloads" hint="When the Solar system page first opens, and every 90 days: about 25,000 asteroids from JPL's Small-Body Database, the paths of about 20 spacecraft from JPL Horizons and the sizes of all known moons from JPL, one request every two seconds (about 15 MB kept). Off: the planets, fact cards and the built-in list of named moons still show; no asteroids, mission paths or unnamed moons." on={s.space_fetch} set={(v) => save({ space_fetch: v })} />
      <Toggle k="space_values" label="Asteroid values" hint="Asterank's guessed dollar values for about 1,000 asteroids, shown as a separate layer. They rest on rough guesses about what each asteroid is made of. Off: no values are fetched or shown." on={s.space_values} set={(v) => save({ space_values: v })} />
      <Toggle k="orbit_approaches" label="Close approaches in orbit" hint="Reads CelesTrak SOCRATES' list of every close approach (within 5 km) in the next 7 days at most once a day (about 20 MB, not kept), keeping a summary, the 40 closest and riskiest, and one line a day so the Earth orbit tab can say whether a week is busier than usual. Off: the Earth orbit tab has no close approaches table or signal; everything else on it still shows." on={s.orbit_approaches} set={(v) => save({ orbit_approaches: v })} />
    </Sec>
    </>
  );
}

// Map detail under the colours, and the local map files (made here from the Protomaps
// planet build: the world to town level, chosen countries to street level).
function MapDetail({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [st, setSt] = useState<BaseMapStatus | null>(null);
  const [est, setEst] = useState<BaseMapEstimate | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const refresh = () => baseMapStatus(true).then(setSt).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { refresh(); api.entities().then((es) => setNames(Object.fromEntries(es.map((e) => [e.entity_id, e.short_name])))).catch(() => {}); }, []);
  useEffect(() => { // while files are being made, check how it is going
    if (st?.job.state !== "running") return;
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  }, [st?.job.state]);
  useEffect(() => { setEst(null); }, [s.basemap_regions, s.basemap_world_zoom, s.basemap_region_zoom]);
  const regions: Place[] = s.basemap_regions.split(",").filter(Boolean)
    .map((r) => ({ id: r.toUpperCase(), name: names[r.toUpperCase()] ?? r.toUpperCase(), group: false }));
  const size = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);
  const check = async () => {
    setBusy("Checking the size (this reads only the build's index, a minute or so)…"); setErr(null);
    try { setEst(await fetch("/api/v1/basemap/estimate", { method: "POST" }).then(async (r) => { if (!r.ok) throw new Error((await r.json()).detail); return r.json(); })); }
    catch (e) { setErr((e as Error).message); }
    setBusy(null);
  };
  const make = async () => {
    setErr(null);
    await fetch("/api/v1/basemap/make", { method: "POST" });
    refresh();
  };
  const drop = async (name: string) => {
    if (!confirm(`Delete the map file ${name}? You can make it again later.`)) return;
    await fetch(`/api/v1/basemap/files/${encodeURIComponent(name)}`, { method: "DELETE" });
    refresh();
  };
  const job = st?.job;
  const have = st?.files ?? [];
  return (
    <Sec id="map-detail" title="Map detail">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        Water, roads, rail, buildings and place names under the country colours. They show faintly at world view and
        more as you zoom in, while the colours fade.
      </p>
      <Field k="map_centre" label="World maps open centred on" hint="You can also drag a map round the globe as far as you like; it wraps.">
        <div className="seg" role="group" aria-label="Map centre">
          {([["pacific", "The Pacific (New Zealand near the middle)"], ["atlantic", "The Atlantic (Europe and Africa)"]] as const).map(([v, t]) => (
            <button key={v} className={s.map_centre === v ? "on" : ""} aria-pressed={s.map_centre === v} onClick={() => save({ map_centre: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Field k="map_worldview" label="Borders as seen by" hint="Redraws every country shape on every map as that country draws the world's borders (Natural Earth's points of view): Kashmir as India or Pakistan sees it, Crimea as Russia or Ukraine does, Taiwan as China does. Only the shapes change: figures stay with the country that reports them. Picking a country downloads its file (about 13 MB) at the next refresh; until then the maps keep Natural Earth's own. Needs Natural Earth extras on (Transport, tourism and networks).">
        <select value={s.map_worldview} onChange={(e) => { save({ map_worldview: e.target.value }); resetCountryShapes(); }} aria-label="Borders as seen by">
          {WORLDVIEW_CHOICES.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
        </select>
      </Field>
      <Field k="roads_world" label="Main roads layer at world zoom" hint="All roads at every zoom makes the map slower to pan when zoomed out.">
        <div className="seg" role="group" aria-label="Main roads at world zoom">
          {([["major", "Main highways only (suggested)"], ["all", "All roads"]] as const).map(([v, t]) => (
            <button key={v} className={s.roads_world === v ? "on" : ""} aria-pressed={s.roads_world === v} onClick={() => save({ roads_world: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <Toggle k="elevation_peaks_fetch" label="Height along a path: peak names from OpenStreetMap" hint="The ruler's Height card names the peaks, volcanoes, passes and saddles near the path you draw. On: one Overpass question per path drawn (kept in var\\basemap\\elevation, so the same path is not asked twice; a server that refuses is left alone for an hour). Off: only Natural Earth's 650 or so big peaks are named, so most hills and passes on a walk go unnamed."
        on={s.elevation_peaks_fetch} set={(v) => save({ elevation_peaks_fetch: v })} />
      <Toggle k="elevation_lidar" label="Height along a path: laser heights in New Zealand" hint="For paths up to 60 km in New Zealand the Height card reads LINZ's 1 m laser ground models where a survey covers the path (a few seconds), sharper than the height tiles (about 30 m). Needs Laser surveys on (Satellite). Off: the height tiles only."
        on={s.elevation_lidar} set={(v) => save({ elevation_lidar: v })} />
      <Field k="base_map" label="Where the detail comes from">
        <div className="seg" role="group" aria-label="Map detail">
          {([["online", "Online (OpenFreeMap)"], ["local", "Map files on this PC"], ["plain", "None (country shapes only)"]] as const).map(([v, t]) => (
            <button key={v} className={s.base_map === v ? "on" : ""} aria-pressed={s.base_map === v} onClick={() => save({ base_map: v })}>{t}</button>
          ))}
        </div>
      </Field>
      <p className="small muted">
        Online needs the internet and stores nothing. Map files work offline and on every PC that opens the app; they are
        made once from OpenStreetMap data (Protomaps build) and remade with Refresh map files whenever you like.
        {s.base_map === "local" && !have.length && " No map files yet: the maps stay plain until you make them below."}
      </p>

      <h3 style={{ marginBottom: 4 }}>Map files</h3>
      <Field label="Countries in full detail (every street)" hint="Everywhere else goes down to the world level below.">
        <div style={{ minWidth: 260 }}>
          <PlacePicker value={regions} placeholder="None" onChange={(ps) => save({ basemap_regions: ps.filter((p) => !p.group).map((p) => p.id.toLowerCase()).join(",") })} />
        </div>
      </Field>
      <Field k="basemap_world_zoom" label="World detail" hint="How far the world file goes. Each step roughly doubles its size; sizes are rough, so use Check size. Past 12, raise the Map files limit under Storage first.">
        <select value={s.basemap_world_zoom} onChange={(e) => save({ basemap_world_zoom: Number(e.target.value) })}>
          {[[6, "6: cities and motorways"], [7, "7: towns and main roads"], [8, "8: towns, main roads and rail (suggested)"],
            [9, "9: small towns and most roads"], [10, "10: villages and local roads (about 4 GB)"],
            [11, "11: suburbs and most streets in towns (about 8 GB)"], [12, "12: suburbs and streets (about 15 GB)"],
            [13, "13: nearly every street (about 30 GB)"], [14, "14: every street (about 60 GB)"],
            [15, "15: every street and building, the whole planet (about 120 GB)"]].map(([z, t]) => <option key={z} value={z}>{t}</option>)}
        </select>
      </Field>
      <Field k="basemap_region_zoom" label="Full-detail countries go to">
        <select value={s.basemap_region_zoom} onChange={(e) => save({ basemap_region_zoom: Number(e.target.value) })}>
          {[[12, "12: suburbs and streets"], [14, "14: every street"], [15, "15: every street and building (suggested)"]].map(([z, t]) =>
            <option key={z} value={z}>{t}</option>)}
        </select>
      </Field>
      <p className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <button onClick={check} disabled={!!busy || job?.state === "running"}>Check size</button>
        <button onClick={make} disabled={!!busy || job?.state === "running" || (!!est && !est.fits)}>
          {have.length ? "Refresh map files" : "Make map files"}
        </button>
        {busy && <span className="muted small">{busy}</span>}
      </p>
      {est && (
        <div className="small">
          <b>{est.size}</b> in all, from the {est.build.slice(0, 4)}-{est.build.slice(4, 6)}-{est.build.slice(6, 8)} build:{" "}
          {est.items.map((i) => `${i.region === "world" ? "world" : names[i.region] ?? i.region} ${i.bytes ? size(i.bytes) : "size unknown"}`).join(", ")}.
          {!est.fits && <span className="warn-text"> {est.why}.</span>}
          {est.fits && " This fits within the map files limit (Storage limits below)."}
        </div>
      )}
      {job?.state === "running" && <p className="small"><b>Working:</b> {job.step}. You can leave this page; it carries on.</p>}
      {job?.state === "failed" && <p className="small warn-text"><b>The map files were not made:</b> {job.error}</p>}
      {job?.state === "done" && <p className="small">Map files ready. Maps use them when “Map files on this PC” is chosen above.</p>}
      {err && <p className="small warn-text">{err}</p>}
      {have.length > 0 && (
        <table className="summary-table" style={{ marginTop: 8 }}>
          <thead><tr><th>File</th><th className="num">Size</th><th>Detail to</th><th>Made</th><th /></tr></thead>
          <tbody>
            {have.map((f) => (
              <tr key={f.name}>
                <td>{f.region === "world" ? "World" : names[f.region] ?? f.region}</td>
                <td className="num">{size(f.bytes)}</td>
                <td>{f.maxzoom ?? "–"}</td>
                <td className="small">{f.made ? dayText(f.made) : "–"}{f.build ? ` (build ${f.build.slice(0, 8)})` : ""}</td>
                <td><button className="link" onClick={() => drop(f.name)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="caption">
        The first time, the app also fetches the small go-pmtiles tool (from GitHub) and the fonts for place names. Making
        the files reads only the needed parts of the 120 GB planet build, so it takes minutes, not hours, on a normal
        connection. Files are kept in the data folder under basemap and count toward its size limit.
      </p>
    </Sec>
  );
}

// Discover: which checks run, how many finds are kept, key countries, ratings, the AI line,
// your own "better when" per figure, and the news sources.
const CHECK_TEXT: [string, string, string][] = [
  ["record", "Records", "highest or lowest on record, or for decades"],
  ["mover", "Big movers", "a year's change far beyond the country's usual swings"],
  ["turning", "Turning points", "a long trend that levelled off or reversed"],
  ["overtake", "Overtakes", "a key country passing a neighbour in a ranking, or big jumps in rank"],
  ["outlier", "Outliers", "highest or lowest in the OECD, EU, G20, ASEAN or APEC by a wide margin"],
  ["disagree", "Sources disagree", "two sources for one figure moving apart"],
  ["forecast", "Forecast changes", "a forecaster's big revision between releases"],
  ["together", "Moving together", "the strongest pairs from the relationship scan (needs the scan on)"],
  ["after", "Before and after", "figures that change after events, from the scan (needs the scan on)"],
  ["revised", "New data", "past figures for key countries revised in a new release"],
  ["opposite", "Opposite trends", "a key country's figure rising steadily for ten years while a neighbour's or another key country's falls"],
];
const NEWS_TEXT: [string, string, string][] = [
  ["wikipedia", "Wikipedia Current events", "one small page a day, the backbone"],
  ["gdelt", "GDELT news counts", "spikes in news about your key countries; slow (5 seconds a request)"],
  ["feeds", "News feeds", "headlines with links from the feeds ticked below"],
  ["reliefweb", "ReliefWeb (UN)", "disasters and crises; only with an approved app name below"],
];
const FEED_TEXT: [string, string][] = [["rnz", "RNZ (NZ)"], ["rnz_world", "RNZ world"], ["stuff", "Stuff (NZ)"], ["abc", "ABC Australia"], ["bbc", "BBC World"], ["guardian", "The Guardian"]];

function DiscoverSettings({ s, save }: { s: Settings; save: (patch: Partial<Settings>) => void }) {
  const [inds, setInds] = useState<Indicator[]>([]);
  const [pick, setPick] = useState("");
  useEffect(() => { api.indicators().then(setInds).catch(() => {}); }, []);
  const list = (v: string) => (v || "").split(",").filter(Boolean);
  const flip = (key: "discover_checks" | "news_sources" | "news_feeds", id: string, on: boolean) => {
    const cur = list(s[key]);
    save({ [key]: (on ? [...cur, id] : cur.filter((x) => x !== id)).join(",") } as Partial<Settings>);
  };
  const better = s.discover_better ?? {};
  const name = (id: string) => inds.find((i) => i.indicator_id === id)?.name ?? id;
  const checks = list(s.discover_checks);
  return (
    <>
    <Sec id="discover" title="Discover">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        After each refresh the app looks through the figures switched on for interesting finds (the <Link href="/discover">Discover</Link> page,
        and a card at the top of each country page). Changes here apply from the next refresh, or press &quot;Look again now&quot; on the page.
      </p>
      <Toggle k="discover_on" label="Look for finds after each refresh" hint="Off: the Discover page keeps the last finds, and the country cards stay as they were. Takes under a minute."
        on={s.discover_on} set={(v) => save({ discover_on: v })} />
      <Field label="Checks" hint="Each check you untick stops that kind of find appearing at all.">
        <div>{CHECK_TEXT.map(([id, label, hint]) => (
          <label key={id} style={{ display: "block" }} title={hint}><input type="checkbox" checked={checks.includes(id)} onChange={(e) => flip("discover_checks", id, e.target.checked)} />
            {" "}{label} <span className="small muted">({hint})</span></label>))}</div>
      </Field>
      <NumberField k="discover_keep" label="Finds kept" unit="per refresh" value={s.discover_keep} min={50} max={5000} step={50}
        note="The best ones are kept. More finds means more weak ones further down." save={(v) => save({ discover_keep: v })} />
      <TextField k="discover_key_countries" label="Key countries" value={s.discover_key_countries} placeholder="NZL,AUS,GBR,USA"
        note="Lifted in the feed, and the only countries checked for overtakes, revisions, forecast changes and news spikes. Others still get records, movers and outliers."
        save={(v) => save({ discover_key_countries: v.toUpperCase() })} />
      <NumberField k="discover_key_boost" label="Lift for key countries" unit="times" value={s.discover_key_boost} min={1} max={5} step={0.1}
        note="1 = no lift: key countries are ranked like any other." save={(v) => save({ discover_key_boost: v })} />
      <Toggle k="discover_merge" label="Group the same find across countries" hint="One card when several countries hit the same record, jump or turn in the same year, with up to four drawn against the world. Off: one card per country, which can fill the feed with repeats. Takes effect on the next look (Discover: Look again now)."
        on={s.discover_merge} set={(v) => save({ discover_merge: v })} />
      <Toggle k="discover_tune" label="Ratings tune the feed" hint="Off: Interesting and Not interesting still keep and hide finds, but no longer move similar ones up or down."
        on={s.discover_tune} set={(v) => save({ discover_tune: v })} />
      <Toggle k="discover_ai" label="'Why might this be?' button" hint="Asks your local AI for likely reasons; its answer is a guess, shown as such. Needs Local AI on; off, the button is not shown."
        on={s.discover_ai} set={(v) => save({ discover_ai: v })} />
      <Field label="Better when (your own)" hint="Sets a figure's tone: rising is good news when higher is better. Without your choice the app guesses from the name, and contested ones are neutral.">
        <div>
          {Object.entries(better).map(([id, b]) => (
            <div key={id} className="small">{name(id)}:{" "}
              <select value={b} onChange={(e) => save({ discover_better: { ...better, [id]: e.target.value as "higher" | "lower" | "neither" } })} aria-label={`Better when for ${name(id)}`}>
                <option value="higher">higher is better</option><option value="lower">lower is better</option><option value="neither">neither (neutral)</option>
              </select>{" "}
              <button className="link" onClick={() => { const rest = { ...better }; delete rest[id]; save({ discover_better: rest }); }}>Back to the app&apos;s guess</button>
            </div>
          ))}
          {inds.length > 0 && <div className="small" style={{ marginTop: 4 }}>
            <IndicatorSelect indicators={inds} value={pick} onChange={(id) => { setPick(""); if (id && !better[id]) save({ discover_better: { ...better, [id]: "higher" } }); }} label="Add a figure" />
          </div>}
        </div>
      </Field>
      </Sec>
      <Sec id="news" title="News">
      <Toggle k="news_on" label="Fetch major news" hint="For Discover's News tab, when it is opened. Off: the tab shows only news already kept, and nothing is fetched."
        on={s.news_on} set={(v) => save({ news_on: v })} />
      <Field k="news_sources" label="News sources" hint="All free and read politely: a few requests each time.">
        <div>{NEWS_TEXT.map(([id, label, hint]) => (
          <label key={id} style={{ display: "block" }}><input type="checkbox" checked={list(s.news_sources).includes(id)} onChange={(e) => flip("news_sources", id, e.target.checked)} />
            {" "}{label} <span className="small muted">({hint})</span></label>))}</div>
      </Field>
      <Field k="news_feeds" label="News feeds" hint="Only read with News feeds ticked above.">
        <div>{FEED_TEXT.map(([id, label]) => (
          <label key={id} style={{ marginRight: 10 }}><input type="checkbox" checked={list(s.news_feeds).includes(id)} onChange={(e) => flip("news_feeds", id, e.target.checked)} /> {label}</label>))}</div>
      </Field>
      <TextField k="news_reliefweb_app" label="ReliefWeb app name" value={s.news_reliefweb_app} placeholder="(blank: ReliefWeb off)"
        note="ReliefWeb only answers app names it has approved; ask for one free at apidoc.reliefweb.int. Blank: no ReliefWeb items, even with it ticked."
        save={(v) => save({ news_reliefweb_app: v })} />
      <NumberField k="news_every_hours" label="Fetch news again after" unit="hours" value={s.news_every_hours} min={1} max={720} step={1} save={(v) => save({ news_every_hours: v })} />
      <div id="keep-news" />
      <NumberField k="news_keep_days" label="Keep news for" unit="days" value={s.news_keep_days} min={7} max={36500} step={1}
        note="Older items are dropped at the next fetch, unless you marked them Interesting." save={(v) => save({ news_keep_days: v })} />
    </Sec>
    </>
  );
}

// What the app is built with, one line each (from data/pyproject.toml, app/api/pyproject.toml,
// contract/pyproject.toml and app/web/package.json).
// Borders as seen by (Natural Earth's points of view): setting value, what the drop-down says.
const WORLDVIEW_CHOICES: [string, string][] = [["default", "Natural Earth's own (who controls the ground; suggested)"],
  ...([["arg", "Argentina"], ["bdg", "Bangladesh"], ["bra", "Brazil"], ["chn", "China"], ["egy", "Egypt"], ["fra", "France"], ["deu", "Germany"],
    ["grc", "Greece"], ["ind", "India"], ["idn", "Indonesia"], ["isr", "Israel"], ["ita", "Italy"], ["jpn", "Japan"], ["mar", "Morocco"],
    ["nep", "Nepal"], ["nld", "Netherlands"], ["pak", "Pakistan"], ["pse", "Palestine"], ["pol", "Poland"], ["prt", "Portugal"],
    ["rus", "Russia"], ["sau", "Saudi Arabia"], ["kor", "South Korea"], ["esp", "Spain"], ["swe", "Sweden"], ["twn", "Taiwan"],
    ["tur", "Turkey"], ["ukr", "Ukraine"], ["gbr", "United Kingdom"], ["usa", "United States"], ["vnm", "Vietnam"]] as [string, string][]),
  ["iso", "The ISO 3166 country list"]];

const LIBRARIES: [string, [string, string][]][] = [
  ["Programs it runs on", [
    ["Python 3.12", "Runs the data side (fetching and building) and the API the pages talk to."],
    ["Node.js 22", "Runs the web pages you are looking at."],
    ["Miniconda (conda)", "Keeps Python and Node.js in their own folder (the worldmodel environment) so nothing else on the PC is touched."],
    ["Ollama (optional)", "Runs the local AI models behind Ask AI; nothing is sent to an online AI."],
  ]],
  ["Data side (fetching, building the database)", [
    ["DuckDB", "The database: every figure is kept in Parquet files and one DuckDB file, which answers the app's questions in a moment."],
    ["dbt (dbt-core, dbt-duckdb)", "Builds the database from the downloaded files in checked steps, with tests that stop a bad build."],
    ["httpx", "Downloads files and reads web services, politely and with clear errors."],
    ["certifi, truststore", "The list of trusted certificates, so secure (https) downloads work behind company networks and on Windows."],
    ["Typer", "The worldmodel-data commands that refresh.bat, load.bat and the other scripts call."],
    ["python-dotenv", "Reads your keys from the .env file."],
    ["PyYAML", "Reads the catalogues: sources, indicators, events and groups written as YAML."],
    ["pydantic", "Checks the shape of the catalogues and settings."],
    ["openpyxl, xlrd", "Read Excel files (new .xlsx and old .xls) that many sources publish."],
    ["pypdf", "Reads PDF files, such as the CrisisWatch archive."],
    ["rdata", "Reads R data files (.rda/.rds) some research datasets come in."],
    ["NumPy", "Fast number crunching: forecasts, climate grids, picture pixels."],
    ["Pillow", "Reads pictures: climate zone maps and land cover tiles."],
    ["pyshp", "Reads shapefiles, such as the protected areas map."],
    ["Shapely", "Works with shapes: city outlines, areas and what falls inside what."],
    ["Playwright", "verify.bat: opens sites with a person check in your own browser so you can pass it."],
  ]],
  ["API (between the database and the pages)", [
    ["FastAPI", "Answers the pages' requests (localhost:8000/api) and writes the API docs page."],
    ["Uvicorn", "The small web server FastAPI runs in."],
    ["websockets", "Live feeds: ships now (AISstream)."],
  ]],
  ["Web pages", [
    ["Next.js", "The framework the pages are built with (on port 3030)."],
    ["React", "Draws the pages and updates them as you click."],
    ["MapLibre GL", "Draws the maps: countries, layers, satellite and relief, 3D."],
    ["maplibre-contour", "Works out the depth lines under the sea from the relief height tiles."],
    ["PMTiles", "Reads the map tiles kept on this PC in one file, for maps that work offline."],
    ["Apache ECharts", "Draws the charts."],
    ["flag-icons", "The country flags (pictures, not emoji)."],
    ["TypeScript", "Checks the page code for mistakes before it runs."],
  ]],
  ["Tests", [["pytest", "Runs the checks on the data, contract and API code."]]],
];

function Libraries() {
  return (
    <Sec id="libraries" title="Libraries this app uses">
      <p className="small ink-2" style={{ marginTop: 0 }}>All free and open source. setup.bat installs them and update.bat keeps them current.</p>
      {LIBRARIES.map(([group, libs]) => (
        <div key={group}>
          <h3>{group}</h3>
          <dl className="lib-list">{libs.map(([n, what]) => <Fragment key={n}><dt>{n}</dt><dd>{what}</dd></Fragment>)}</dl>
        </div>
      ))}
    </Sec>
  );
}

// Fill in a few ships' history from Open Waters now, beside the slow background filling.
// How much disk the kept days of saved positions come to, from the average saved day so far.
function KeepEstimate({ path, keep, limitGb }: { path: string; keep: number; limitGb: number }) {
  const [st, setSt] = useState<{ days: number; bytes: number } | null>(null);
  useEffect(() => { fetch(path).then((r) => (r.ok ? r.json() : null)).then((b) => b && setSt(b)).catch(() => {}); }, [path]);
  if (!st || !st.days || !st.bytes) return null;
  const perDay = st.bytes / st.days;
  const total = perDay * keep;
  const gbOf = (b: number) => (b >= 1024 ** 3 ? `${(b / 1024 ** 3).toFixed(1)} GB` : `${Math.round(b / 1024 ** 2)} MB`);
  const share = limitGb > 0 ? total / (limitGb * 1024 ** 3) : 0;
  return (
    <p className="small" style={{ margin: "-4px 0 10px", color: share >= 0.5 ? "var(--bad)" : share >= 0.2 ? "var(--warn-ink)" : undefined }}>
      <span className={share < 0.2 ? "muted" : undefined}>
        Saved so far: {st.days} days, {gbOf(st.bytes)} (about {gbOf(perDay)} a day). Keeping {keep.toLocaleString()} days comes to about {gbOf(total)}
        {limitGb > 0 && <>, {Math.round(share * 100)}% of the {limitGb} GB storage limit</>}.
        {share >= 0.5 ? " That is a large part of the limit: raise the storage limit or keep fewer days." : ""}
      </span>
    </p>
  );
}

function FillHistoryButton() {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const go = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await fetch("/api/v1/live/ships/fill-history?ships=10", { method: "POST" });
      const b = await r.json();
      setMsg(r.ok ? (b.ships ? `Filled in ${b.ships} ships (${Number(b.positions).toLocaleString()} positions). ${b.today} ships today, ${b.ships_total} in all.` : "No ships due: every cargo ship and tanker heard lately was filled in this week.")
        : String(b.detail ?? `HTTP ${r.status}`));
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    }
    setBusy(false);
  };
  return <p className="small"><button className="small" disabled={busy} onClick={go}>{busy ? "Asking Open Waters…" : "Fill in 10 ships' history now"}</button>{msg && <span className="muted"> {msg}</span>}</p>;
}
