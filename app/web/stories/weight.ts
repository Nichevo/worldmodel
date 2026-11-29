// "Weight, drugs and health": obesity rose for fifty years, diabetes and early deaths followed,
// the GLP-1 drugs arrived, and in the US obesity has begun to fall. Each step carries a chip saying
// how sure it is: measured, first signs only, or projected. The sentences are worked out from the
// figures when the page opens; the drug milestones and trial results are typed in here.

import type { Named, SeriesData, Story } from "@/lib/story";

const NZ = { id: "NZL", name: "New Zealand" }, AU = { id: "AUS", name: "Australia" }, UK = { id: "GBR", name: "United Kingdom" },
  US = { id: "USA", name: "United States" }, WORLD = { id: "world", name: "World" };
const KEY: Named[] = [NZ, AU, UK, US];

const missing = (what: string) => `${what} are not loaded yet.`;
// The first year a place's estimate reached a level.
function reached(d: SeriesData, id: string, level: number): number | null {
  const r = (d.rows[0] ?? []).filter((x) => x.entity_id === id && x.status === "E").sort((a, b) => +a.period - +b.period).find((x) => x.value >= level);
  return r ? +r.period : null;
}
// The highest estimate on record, and the latest.
function peakAndLast(d: SeriesData, id: string, layer = 0) {
  const rs = (d.rows[layer] ?? []).filter((x) => x.entity_id === id && x.status === "E").sort((a, b) => +a.period - +b.period);
  if (!rs.length) return null;
  const peak = rs.reduce((a, b) => (b.value > a.value ? b : a));
  const last = rs.at(-1)!;
  return { peak: { year: +peak.period, value: peak.value }, last: { year: +last.period, value: last.value } };
}
// "the United States", "the United Kingdom" in the middle of a sentence.
const the = (name: string) => (/^United /.test(name) ? `the ${name}` : name);
const millions = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v / 1e6)} million`);
const list = (xs: string[]) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);

// What-if: the share of adults with obesity who take the drugs grows evenly over RAMP years to the slider's
// level; of those, the share who fall below a body mass index of 30 grows with the weight they lose (about a
// quarter at 5%, two thirds at 20%, in the trials), capped at 80%.
const RAMP = 10;
const belowThirty = (lossPct: number) => Math.min(0.8, Math.max(0, (lossPct - 3) / 22));
const SELECT_CUT = 0.2; // SELECT: a fifth fewer heart attacks, strokes and heart deaths among people treated

export const WEIGHT_STORY: Story = {
  id: "weight-drugs-health", group: "people", title: "Weight, drugs and health", colour: "#8a3ffc",
  blurb: "Waistlines grew for fifty years and diabetes grew with them. Then a new kind of drug arrived. In the United States obesity has started to fall; whether health follows is still to come.",
  sources: "NCD Risk Factor Collaboration via the WHO Global Health Observatory (obesity, diabetes); IHME Global Burden of Disease via Our World in Data "
    + "(deaths linked to obesity); IDF Diabetes Atlas; NHS Business Services Authority (England prescriptions); Gallup National Health and Well-Being Index "
    + "and CDC NHANES (US); published trial results (STEP 1, SURMOUNT-1, SELECT, FLOW). Chips on each step: Observed is measured, Early signs is first "
    + "readings only, Projected is a forecast or what-if.",
  steps: [
    { kind: "lines", indicator: "obesity_adult", entities: [...KEY, WORLD], from: 1980, kicker: "Fifty years of rising weight", phase: "observed",
      about: "adult obesity (NCD-RisC)",
      say: (d) => {
        const n0 = d.at("NZL", 1980), n = d.last("NZL"), u = d.last("USA"), w = d.last("world");
        if (!n) return missing("Obesity figures");
        const thirty = KEY.map((e) => ({ e, y: reached(d, e.id, 30) })).filter((x) => x.y).sort((a, b) => a.y! - b.y!);
        return `In 1980 ${d.fmt(n0)} of New Zealand adults had obesity; by ${n.year}, ${d.fmt(n.value)}.`
          + (u ? ` The United States is highest of the four at ${d.fmt(u.value)}` : "") + (w ? `, and the world as a whole is at ${d.fmt(w.value)}.` : ".")
          + (thirty.length ? ` ${list(thirty.map((x, i) => `${i ? the(x.e.name) : the(x.e.name).replace(/^the/, "The")} passed 30% in ${x.y}`))}.` : "");
      } },
    { kind: "map", indicator: "obesity_adult", kicker: "Everywhere", phase: "observed",
      say: (d) => {
        const top = d.ranking.rows.slice(0, 3).map((r) => `${r.name} (${d.fmt(r.value)})`).join(", ");
        return `Adults with obesity, ${d.ranking.year}: ${d.count((v) => v >= 30)} of ${d.ranking.rows.length} countries are at 30% or more, led by ${top}.`;
      } },
    { kind: "lines", indicator: "diabetes_adult", entities: [...KEY, WORLD], from: 1990, kicker: "Diabetes followed", phase: "observed",
      about: "adult diabetes (NCD-RisC)",
      say: (d) => {
        const w0 = d.at("world", 1990), w = d.last("world"), n0 = d.at("NZL", 1990), n = d.last("NZL");
        if (!w) return missing("Diabetes figures");
        return `The share of the world's adults with diabetes went from ${d.fmt(w0)} in 1990 to ${d.fmt(w.value)} in ${w.year}`
          + (n ? `; in New Zealand from ${d.fmt(n0)} to ${d.fmt(n.value)}` : "") + ". Most of it is type 2, which excess weight makes far more likely.";
      } },
    { kind: "lines", indicator: "idf_diabetes_adults", entities: [WORLD], kicker: "Before the drugs, the forecast", phase: ["observed", "projected"],
      about: "the IDF Diabetes Atlas count",
      say: (d) => {
        const rs = (d.rows[0] ?? []).filter((x) => x.entity_id === "world" && x.status === "E").sort((a, b) => +a.period - +b.period);
        const first = rs[0], last = d.last("world"), end = d.end("world");
        if (!first || !last) return missing("IDF figures");
        return `Adults with diabetes, counted by each edition of the IDF Diabetes Atlas: ${millions(first.value)} in ${first.period}, ${millions(last.value)} in ${last.year}.`
          + (end && end.year > last.year ? ` Its forecast, made from the trend before the new drugs, is ${millions(end.value)} by ${end.year}: the line the drugs would have to bend.` : "");
      } },
    { kind: "lines", indicator: "obesity_death_rate", entities: [...KEY, WORLD], from: 1990, kicker: "The cost in lives", phase: "observed",
      about: "deaths linked to obesity (Global Burden of Disease)",
      say: (d) => {
        const w = d.last("world"), u = d.last("USA"), n = d.last("NZL");
        if (!w) return missing("Figures on deaths linked to obesity");
        return `Deaths linked to obesity (heart disease, strokes, diabetes, kidney disease and some cancers): ${d.fmt(w.value)} per 100,000 people in the world in ${w.year}`
          + (u && n ? `, ${d.fmt(u.value)} in the US and ${d.fmt(n.value)} in New Zealand` : "")
          + ", age-standardised. Better heart care has kept the rate from rising as fast as weight did.";
      } },
    { kind: "timeline", kicker: "A new kind of drug", phase: "observed",
      say: "GLP-1 drugs copy a gut hormone that slows the stomach and quietens hunger. They began as diabetes treatments in 2005; the weight-loss doses, and tirzepatide, which also copies a second hormone, made them some of the best-selling medicines in the world.",
      items: [
        { year: 2005, label: "Exenatide (Byetta)", note: "The first GLP-1 drug, approved in the US for type 2 diabetes; injected twice a day." },
        { year: 2010, label: "Liraglutide (Victoza)", note: "Once a day, for type 2 diabetes." },
        { year: 2014, label: "Liraglutide (Saxenda) for weight loss", note: "A higher dose approved in the US to treat obesity; about 5% to 8% of weight lost." },
        { year: 2017, label: "Semaglutide (Ozempic)", note: "Once a week, for type 2 diabetes." },
        { year: 2021, label: "Semaglutide (Wegovy) for weight loss", note: "The STEP 1 trial: about 15% of weight lost. Demand soon ran ahead of supply." },
        { year: 2022, label: "Tirzepatide (Mounjaro)", note: "Copies GLP-1 and a second gut hormone (GIP); about 21% of weight lost in SURMOUNT-1." },
        { year: 2023, label: "SELECT trial; tirzepatide (Zepbound) for weight loss", note: "Semaglutide cut heart attacks, strokes and heart deaths by a fifth in people with heart disease." },
        { year: 2025, label: "England's GPs start prescribing Mounjaro for weight loss; a semaglutide pill approved in the US",
          note: "The NHS roll-out begins with the people with the most to gain." },
        { year: 2026, label: "Semaglutide's patents end in Canada, India, China and Brazil", note: "Cheaper copies follow, the first step to the price falling for everyone." },
      ] },
    { kind: "monthly", kicker: "Prescriptions take off (England)", phase: "observed", from: 2016,
      series: [
        { indicator: "glp1_items_tirzepatide_eng", entity: "GBR", label: "Tirzepatide", color: "#8a3ffc" },
        { indicator: "glp1_items_semaglutide_eng", entity: "GBR", label: "Semaglutide", color: "#1f77b4" },
        { indicator: "glp1_items_older_eng", entity: "GBR", label: "Older GLP-1 drugs", color: "#8c8c8c" },
      ],
      say: (d) => {
        const [t, s, o] = d.series;
        const all = (k: string) => d.series.reduce((a, x) => a + (x.pts.find((q) => q[0] === k)?.[1] ?? 0), 0);
        const last = s.last ?? t.last;
        if (!last) return missing("NHS prescription figures");
        const ym = last[0].slice(0, 7), yAgo = `${+ym.slice(0, 4) - 1}${ym.slice(4)}-01`;
        const now = all(`${ym}-01`), before = all(yAgo);
        const month = new Date(`${ym}-01T00:00:00`).toLocaleString("en", { month: "long", year: "numeric" });
        return `NHS prescriptions of GLP-1 drugs in England: ${Math.round(now).toLocaleString("en")} in ${month}`
          + (before ? `, against ${Math.round(before).toLocaleString("en")} a year before` : "")
          + (t.last && t.last[1] > (s.last?.[1] ?? 0) ? ". Tirzepatide is now the most prescribed" : "")
          + (o.max ? `; the older drugs peaked at ${Math.round(o.max[1]).toLocaleString("en")} a month` : "")
          + ". Most people taking them for weight loss buy them privately, so the real number is several times this.";
      } },
    { kind: "lines", indicator: "gallup_obesity_us", indicators: ["gallup_obesity_us", "nhanes_obesity_us", "gallup_diabetes_us", "gallup_glp1_weight_us"],
      labels: ["Obesity (Gallup survey)", "Obesity (measured, NHANES)", "Diabetes (Gallup survey)", "On a GLP-1 drug for weight loss"],
      colors: ["#d4580c", "#1f4fbf", "#b0186a", "#8a3ffc"], sameAxis: true, entities: [US], from: 2008,
      bands: [{ from: 2021, to: 2025, label: "Wegovy and Zepbound" }], kicker: "The first fall, in one country", phase: "early",
      say: (d) => {
        const pl = peakAndLast(d, "USA", 0), g = d.last("USA", 3), g0 = (d.rows[3] ?? []).find((x) => x.entity_id === "USA"),
          nh = (d.rows[1] ?? []).filter((x) => x.entity_id === "USA").sort((a, b) => +a.period - +b.period), di = d.last("USA", 2);
        if (!pl) return missing("Gallup's US figures");
        const fell = pl.last.value < pl.peak.value;
        return `Gallup's survey of US adults found obesity at ${d.fmt(pl.peak.value)} in ${pl.peak.year}`
          + (fell ? ` and ${d.fmt(pl.last.value)} in ${pl.last.year}, the first fall in the years it has asked` : `, still rising in ${pl.last.year}`)
          + (g && g0 ? `, while the share taking a GLP-1 drug to lose weight went from ${d.fmt(g0.value)} in ${g0.period} to ${d.fmt(g.value)} in ${g.year}` : "") + "."
          + (nh.length > 1 ? ` The measured survey (NHANES) moved from ${d.fmt(nh.at(-2)!.value)} to ${d.fmt(nh.at(-1)!.value)}, a change too small to be sure of.` : "")
          + (di ? ` Diabetes has not turned yet: ${d.fmt(di.value)} in ${di.year}.` : "");
      } },
    { kind: "lines", indicator: "obesity_adult", entities: KEY, from: 2010, kicker: "Anywhere else yet?", phase: "early",
      about: "adult obesity (NCD-RisC)",
      say: (d) => {
        const rows = KEY.map((e) => ({ e, pl: peakAndLast(d, e.id) })).filter((x) => x.pl);
        if (!rows.length) return missing("Obesity figures");
        const down = rows.filter((x) => x.pl!.last.value < x.pl!.peak.value - 0.2);
        const yr = Math.max(...rows.map((x) => x.pl!.last.year));
        return down.length
          ? `In the WHO's estimates to ${yr}, adult obesity is below its peak in ${list(down.map((x) => `${the(x.e.name)} (${d.fmt(x.pl!.peak.value)} in ${x.pl!.peak.year}, ${d.fmt(x.pl!.last.value)} now)`))}.`
          : `In the WHO's estimates to ${yr}, adult obesity has not yet turned down in any of the four: ${list(rows.map((x) => `${the(x.e.name)} ${d.fmt(x.pl!.last.value)}`))}.`
            + " These are modelled from surveys that take years to come in, so a fall would show here late.";
      } },
    { kind: "figures", unit: "%", kicker: "Health gains, so far in trials", phase: "early",
      say: "Big trials show more than weight loss. In people with heart disease and excess weight, semaglutide cut heart attacks, strokes and heart deaths by a fifth; in people with prediabetes, tirzepatide almost stopped type 2 diabetes from starting. None of this shows in countries' death and diabetes figures yet, which run two to four years behind.",
      caption: "Weight bars are the average change in body weight on the drug; the others are the change in risk against a placebo group.",
      bars: [
        { label: "Body weight, semaglutide (STEP 1, 68 weeks)", value: -14.9, group: "weight", note: "the placebo group lost 2.4%", url: "https://doi.org/10.1056/NEJMoa2032183" },
        { label: "Body weight, tirzepatide (SURMOUNT-1, 72 weeks)", value: -20.9, group: "weight", note: "highest dose; the placebo group lost 3.1%", url: "https://doi.org/10.1056/NEJMoa2206038" },
        { label: "Heart attack, stroke or heart death (SELECT)", value: -20, group: "health", note: "17,604 people with heart disease and overweight, followed for about three years", url: "https://doi.org/10.1056/NEJMoa2307563" },
        { label: "Death from any cause (SELECT)", value: -19, group: "health", note: "a secondary result of the same trial", url: "https://doi.org/10.1056/NEJMoa2307563" },
        { label: "Serious kidney events (FLOW)", value: -24, group: "health", note: "people with type 2 diabetes and kidney disease", url: "https://doi.org/10.1056/NEJMoa2403347" },
        { label: "Prediabetes turning into diabetes (SURMOUNT-1, 3 years)", value: -94, group: "health", note: "people with prediabetes on tirzepatide", url: "https://doi.org/10.1056/NEJMoa2410819" },
      ] },
    { kind: "whatif", indicator: "obesity_adult", entities: [US, NZ, AU, UK, WORLD], trendFrom: 2010, trendTo: 2019, to: 2040,
      kicker: "What happens next", phase: "projected",
      sliders: [
        { id: "share", label: "Adults with obesity taking the drugs, in ten years", min: 0, max: 60, step: 5, value: 25, unit: "%" },
        { id: "loss", label: "Average weight they lose", min: 5, max: 22, step: 1, value: 12, unit: "%" },
      ],
      model: (base, years, v) => base * (1 - (v.share / 100) * Math.min(1, years / RAMP) * belowThirty(v.loss)),
      tiles: (d) => {
        const a = d.without.at(-1)![1], b = d.with.at(-1)![1];
        return [
          { value: `${(a - b).toFixed(1)} points`, label: `less adult obesity in ${d.to} than the trend before the drugs (${d.fmt(a)} against ${d.fmt(b)})` },
          { value: `${Math.round(d.v.share * SELECT_CUT)}%`, label: "fewer heart attacks and strokes among adults with obesity, if the SELECT result holds for everyone treated" },
          { value: `${Math.round(100 * belowThirty(d.v.loss))}%`, label: "of those taking the drugs end up below obesity at this weight loss (from the trials)" },
        ];
      },
      say: (d) => {
        const a = d.without.at(-1)![1], b = d.with.at(-1)![1];
        return `${d.entity.name}: adult obesity was ${d.fmt(d.last.value)} in ${d.last.year} and rising ${d.trend.toFixed(2)} points a year before the drugs. `
          + `Carried on, that is ${d.fmt(a)} by ${d.to}; if ${d.v.share}% of adults with obesity take the drugs and lose ${d.v.loss}% of their weight, ${d.fmt(b)}. `
          + "Move the sliders: this is a what-if worked out here, not a forecast.";
      } },
  ],
};
