// "What comes before fighting": what studies say about drought, prices and other pressures as causes of fighting, then
// the app's own check on the warehouse's figures (Wars > What comes before fighting). Sentences are worked out from the
// figures when the page opens; the research milestones are typed in here (contract catalogues/research.yaml has more).

import type { PressureStepData, Story } from "@/lib/story";
import type { CheckRow } from "@/lib/pressures";

const x = (v: number | null | undefined) => (v == null ? "–" : `${v.toFixed(v >= 10 ? 0 : 1)} times`);
const row = (d: PressureStepData, id: string): CheckRow | undefined => d.check?.rows.find((r) => r.id === id);
const missing = "Pressures are not worked out yet: run a refresh (drought and heat need a free Copernicus key).";

export const FIGHTING_STORY: Story = {
  id: "what-comes-before-fighting", group: "power", title: "What comes before fighting", colour: "#b5541c",
  blurb: "Droughts, food prices and fighting next door are often blamed for wars. Studies disagree on how much. Here is what they found, and what the app's own figures show.",
  sources: "Studies as linked (contract research list); UCDP and ACLED (deaths in fighting); Copernicus ERA5 (drought, heat); WFP, FAO and the World Bank (prices); "
    + "EM-DAT and USGS (disasters, quakes); UNHCR (refugees); Powell and Thyne (coups); ETH Ethnic Power Relations (groups shut out of power). "
    + "Each pressure is scored against the country's own usual, month by month. Lining up is not proof of cause.",
  steps: [
    { kind: "timeline", kicker: "Twenty years of argument", phase: "observed",
      items: [
        { year: 2004, label: "Poor rains, more civil war in Africa", note: "Miguel, Satyanath and Sergenti", url: "https://doi.org/10.1086/421174" },
        { year: 2009, label: "Warmer years, more civil war", note: "Burke and others", url: "https://www.pnas.org/doi/10.1073/pnas.0907998106" },
        { year: 2010, label: "Not when measured other ways", note: "Buhaug", url: "https://www.pnas.org/doi/10.1073/pnas.1005739107" },
        { year: 2013, label: "Sixty studies pooled: hotter means more conflict", note: "Hsiang, Burke and Miguel", url: "https://www.science.org/doi/10.1126/science.1235367" },
        { year: 2015, label: "Syria's drought helped set the scene", note: "Kelley and others", url: "https://www.pnas.org/doi/10.1073/pnas.1421533112" },
        { year: 2016, label: "Drought matters where farmers are shut out of power", note: "von Uexkull and others", url: "https://www.pnas.org/doi/10.1073/pnas.1607542113" },
        { year: 2017, label: "Syria: little sound evidence for the drought story", note: "Selby and others", url: "https://doi.org/10.1016/j.polgeo.2017.05.007" },
        { year: 2019, label: "Experts: climate a small part next to poverty and weak states", note: "Mach and others", url: "https://eprints.lancs.ac.uk/id/eprint/134710" },
      ],
      say: "Since 2004 studies have gone back and forth. Where most now agree: weather shocks add to the risk of fighting, mostly where many people farm, are poor, and some groups are shut out of power; they matter far less than poverty and weak government." },
    { kind: "pressures", view: "map", kicker: "Pressures now", phase: "observed",
      say: (d) => {
        const rows = d.map?.rows ?? [];
        if (!rows.length) return missing;
        const many = rows.filter((r) => r.value >= 3).sort((a, b) => b.value - a.value);
        return `In ${d.map!.month}, ${rows.filter((r) => r.value >= 1).length} of ${rows.length} countries had at least one pressure well above their usual, and ${many.length} had three or more`
          + (many.length ? `, led by ${many.slice(0, 3).map((r) => `${r.name} (${r.value})`).join(", ")}.` : ".");
      } },
    { kind: "pressures", view: "check", kicker: "What came before fighting", phase: "observed",
      say: (d) => {
        const rs = d.check?.rows ?? [];
        if (!rs.length) return missing;
        const clear = rs.filter((r) => r.clear && r.ratio > 1 && r.id !== "count3");
        const top = clear[0], dr = row(d, "drought"), c3 = row(d, "count3");
        return (top ? `Of the pressures, ${top.label.toLowerCase()} came before the most fighting: ${x(top.ratio)} the usual deaths in the 6 months after a high month.` : "No pressure came before clearly more fighting.")
          + (dr ? ` Drought: ${x(dr.ratio)} (${x(dr.lo)} to ${x(dr.hi)}).` : "")
          + (c3 ? ` Three or more at once: ${x(c3.ratio)}.` : "") + ` ${clear.length} of ${rs.length} are clear of 1.`;
      } },
    { kind: "pressures", view: "check", kicker: "Which way round?", phase: "observed", pick: ["next_door", "refugees", "staple_prices", "drought", "elections", "protests"],
      say: (d) => {
        const rs = (d.check?.rows ?? []).filter((r) => r.before);
        if (!rs.length) return missing;
        const flip = rs.filter((r) => r.before!.ratio >= r.ratio && r.id !== "count3").map((r) => r.label.toLowerCase());
        return "Fighting also raises food prices, sends refugees across borders and stirs protest, so the table also shows fighting in the 6 months before a high month."
          + (flip.length ? ` For ${flip.slice(0, 3).join(", ")} the fighting before is as big as after: more likely an effect than a cause.` : " Here, the fighting after is bigger than before for each.");
      } },
    { kind: "pressures", view: "check", where: "farm_jobs", side: "yes", kicker: "Where people farm", phase: "observed", pick: ["drought", "heat", "staple_prices", "food_index", "count3"],
      say: (d) => {
        const dr = row(d, "drought");
        if (!d.check?.rows.length) return missing;
        return `Only countries where 40% or more work on farms: ${dr ? `drought comes before ${x(dr.ratio)} the usual fighting (${x(dr.lo)} to ${x(dr.hi)})` : "too few drought months to say"}. `
          + "The studies expect the effect here, not in richer countries; the Countries picker on the Wars tab shows the other side.";
      } },
    { kind: "pressures", view: "country", entity: "SOM", kicker: "Somalia", phase: "observed",
      say: (d) => {
        const c = d.country;
        if (!c?.strips.length) return missing;
        return `Somalia had droughts in 2011 and 2017. ${c.own ? c.own.text : "Too few months with three or more pressures to compare."}`
          + (c.now.length ? ` High now: ${c.now.map((p) => p.label.toLowerCase()).join(", ")}.` : "");
      } },
    { kind: "pressures", view: "watch", kicker: "To watch", phase: "projected",
      say: (d) => {
        const rs = d.watch?.rows ?? [];
        if (!rs.length) return missing;
        const quiet = rs.filter((r) => r.quiet && r.count >= 2);
        return `${rs.length} countries have a pressure high now; ${rs.filter((r) => r.count >= 3).length} have three or more.`
          + (quiet.length ? ` Without fighting so far, with two or more: ${quiet.slice(0, 4).map((r) => r.name).join(", ")}.` : "")
          + " The app's forecasts of fighting take the pressures in only where they made past forecasts better.";
      } },
  ],
};
