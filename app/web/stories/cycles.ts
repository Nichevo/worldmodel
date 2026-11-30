// Six cycle stories, made like "Weight, drugs and health": something rose, harm followed, something
// changed, and the turn has come (or is still to come). Each step carries a chip saying how sure it
// is: measured, first signs only, or projected. Sentences are worked out from the figures when the
// page opens; milestones and the arguments on each side are typed in here.

import type { Named, SeriesData, Story } from "@/lib/story";

const NZ = { id: "NZL", name: "New Zealand" }, AU = { id: "AUS", name: "Australia" }, UK = { id: "GBR", name: "United Kingdom" },
  US = { id: "USA", name: "United States" }, WORLD = { id: "world", name: "World" };
const e = (id: string, name: string): Named => ({ id, name });
const KEY: Named[] = [NZ, AU, UK, US];
const CN = e("CHN", "China"), IN = e("IND", "India"), KR = e("KOR", "South Korea"), JP = e("JPN", "Japan"), HU = e("HUN", "Hungary");

const missing = (what: string) => `${what} are not loaded yet.`;
// "the United States" in the middle of a sentence.
const the = (name: string) => (/^United /.test(name) ? `the ${name}` : name === "World" ? "the world" : name);
const top3 = (rows: { name: string; value: number }[], fmt: (v: number) => string) => rows.slice(0, 3).map((r) => `${the(r.name)} (${fmt(r.value)})`).join(", ");
const list = (xs: string[]) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const whole = (v: number) => Math.round(v).toLocaleString("en");

// A place's estimates in order, in one layer.
function series(d: SeriesData, id: string, layer = 0) {
  return (d.rows[layer] ?? []).filter((x) => x.entity_id === id && x.status === "E").sort((a, b) => +a.period - +b.period)
    .map((x) => ({ year: +x.period, value: x.value }));
}
// The highest (or lowest) estimate on record, and the latest.
function peakAndLast(d: SeriesData, id: string, layer = 0, low = false) {
  const rs = series(d, id, layer);
  if (!rs.length) return null;
  const peak = rs.reduce((a, b) => ((low ? b.value < a.value : b.value > a.value) ? b : a));
  return { first: rs[0], peak, last: rs.at(-1)! };
}
const fallPct = (from: number, to: number) => { const f = (1 - to / from) * 100; return f >= 99 && f < 100 ? f.toFixed(1) : String(Math.round(f)); };
const moving = (perYear: number, unit: string) => `${perYear < 0 ? "falling" : "rising"} ${Math.abs(perYear).toFixed(2)} ${unit} a year`;

// ================================================================ smoking
const SMOKING: Story = {
  id: "smoking-rise-fall", group: "people", title: "Smoking: the long fall", colour: "#795548",
  blurb: "Cigarettes took over the twentieth century and lung cancer followed twenty years behind. Then the evidence, the taxes and the bans pushed smoking down. Now vaping, and the first laws aimed at a whole generation.",
  sources: "Cigarette sales: Lee and Forey, the International Smoking Statistics and national figures, via Our World in Data; lung cancer deaths: WHO Mortality "
    + "Database via Our World in Data; adults who smoke: WHO; deaths linked to smoking: IHME Global Burden of Disease via Our World in Data; US students: "
    + "CDC/FDA National Youth Tobacco Survey. Chips on each step: Observed is measured, Early signs is first readings only, Projected is a what-if.",
  steps: [
    { kind: "lines", indicator: "cigarettes_per_adult_day", entities: [US, UK, AU, NZ], from: 1900, kicker: "A century of cigarettes", phase: "observed",
      about: "cigarette sales per adult",
      bands: [{ from: 1950, to: 1950, label: "Smoking linked to lung cancer" }, { from: 1964, to: 1964, label: "US Surgeon General's report" }],
      say: (d) => {
        const rows = [US, UK, AU, NZ].map((x) => ({ x, p: peakAndLast(d, x.id) })).filter((r) => r.p);
        if (!rows.length) return missing("Cigarette sales");
        return `Cigarettes sold per adult per day peaked at ${list(rows.map((r) => `${r.p!.peak.value.toFixed(1)} in ${the(r.x.name)} (${r.p!.peak.year})`))}.`
          + ` By ${Math.max(...rows.map((r) => r.p!.last.year))} sales were down to ${list(rows.map((r) => `${r.p!.last.value.toFixed(1)} in ${the(r.x.name)}`))}.`;
      } },
    { kind: "lines", indicator: "lung_cancer_death_rate_men", entities: KEY, from: 1950, kicker: "Lung cancer followed, decades behind", phase: "observed",
      about: "lung cancer deaths among men",
      say: (d) => {
        const rows = KEY.map((x) => ({ x, p: peakAndLast(d, x.id) })).filter((r) => r.p);
        if (!rows.length) return missing("Lung cancer figures");
        return `Lung cancer deaths among men, age-standardised, peaked in ${list(rows.map((r) => `${the(r.x.name)} in ${r.p!.peak.year}`))}: about twenty to thirty years after cigarette sales did, the time the disease takes to show.`
          + ` They have fallen since, ${list(rows.map((r) => `by ${fallPct(r.p!.peak.value, r.p!.last.value)}% in ${the(r.x.name)}`))}.`;
      } },
    { kind: "lines", indicator: "lung_cancer_death_rate_men", indicators: ["lung_cancer_death_rate_men", "lung_cancer_death_rate_women"], labels: ["Men", "Women"],
      colors: ["#1f4fbf", "#b0186a"], sameAxis: true, entities: [UK], from: 1950, kicker: "Women started later", phase: "observed",
      about: "lung cancer deaths by sex",
      say: (d) => {
        const m = peakAndLast(d, "GBR", 0), w = peakAndLast(d, "GBR", 1);
        if (!m || !w) return missing("Lung cancer figures by sex");
        return `In the United Kingdom men's lung cancer death rate peaked in ${m.peak.year} at ${d.fmt(m.peak.value, 0)} per 100,000. Women took up smoking later, `
          + `so their rate kept rising until ${w.peak.year} (${d.fmt(w.peak.value, 1)}); by ${w.last.year} the two were ${d.fmt(m.last.value, 0)} and ${d.fmt(w.last.value, 1)}.`;
      } },
    { kind: "timeline", kicker: "The evidence, then the rules", phase: "observed",
      say: "Once the link to cancer was proven, governments moved slowly at first and then faster: warnings, advertising bans, taxes, smoke-free bars, plain packs. New Zealand went furthest with a law to stop anyone born from 2009 ever buying cigarettes, then repealed it before it began.",
      items: [
        { year: 1950, label: "Smoking linked to lung cancer", note: "Doll and Hill in Britain and Wynder and Graham in the US publish the first big studies." },
        { year: 1964, label: "US Surgeon General's report", note: "The US government says smoking causes lung cancer; Britain's Royal College of Physicians had said so in 1962." },
        { year: 1990, label: "New Zealand's Smoke-free Environments Act", note: "Tobacco advertising banned and smoking limited in workplaces." },
        { year: 2004, label: "Ireland, then New Zealand, ban smoking in bars and restaurants" },
        { year: 2005, label: "WHO Framework Convention on Tobacco Control comes into force", note: "The first global health treaty." },
        { year: 2012, label: "Australia brings in plain packaging", note: "The first country to do so; New Zealand and the UK followed." },
        { year: 2020, label: "New Zealand regulates vapes", note: "Vapes allowed and sold widely as a way off cigarettes." },
        { year: 2022, label: "New Zealand's smokefree generation law", note: "No sales ever to anyone born on or after 1 January 2009, far fewer shops, and low-nicotine cigarettes only." },
        { year: 2024, label: "New Zealand repeals it; the UK proposes the same idea; Australia moves vapes to pharmacies",
          note: "The repeal came in February 2024, before the law took effect. The UK's Tobacco and Vapes Bill was introduced the same year." },
      ] },
    { kind: "lines", indicator: "smoking_share_adults", entities: [...KEY, WORLD], from: 2000, kicker: "Fewer adults smoke", phase: "observed",
      about: "the share of adults who use tobacco (WHO)",
      say: (d) => {
        const rows = [...KEY, WORLD].map((x) => ({ x, a: d.at(x.id, 2000), l: d.last(x.id) })).filter((r) => r.l);
        if (!rows.length) return missing("WHO tobacco figures");
        const nz = rows.find((r) => r.x.id === "NZL"), w = rows.find((r) => r.x.id === "world");
        return `Adults who use tobacco, age-standardised:` + (w ? ` ${d.fmt(w.a)} of the world's adults in 2000, ${d.fmt(w.l!.value)} in ${w.l!.year}.` : "")
          + (nz ? ` New Zealand ${d.fmt(nz.a)} to ${d.fmt(nz.l!.value)}.` : "")
          + ` The lowest of the four now is ${the(rows.filter((r) => r.x.id !== "world").sort((a, b) => a.l!.value - b.l!.value)[0].x.name)}.`;
      } },
    { kind: "lines", indicator: "smoking_death_rate", entities: [...KEY, WORLD], from: 1990, kicker: "Deaths are falling too", phase: "observed",
      about: "deaths linked to smoking (Global Burden of Disease)",
      say: (d) => {
        const w0 = d.at("world", 1990), w = d.last("world"), n0 = d.at("NZL", 1990), n = d.last("NZL");
        if (!w) return missing("Figures on deaths linked to smoking");
        return `Deaths linked to smoking, age-standardised, per 100,000 people: the world ${d.fmt(w0)} in 1990 and ${d.fmt(w.value)} in ${w.year}`
          + (n ? `; New Zealand ${d.fmt(n0)} and ${d.fmt(n.value)}` : "") + ". Smoking still kills more people than any other habit.";
      } },
    { kind: "lines", indicator: "nyts_vaping_hs_us", indicators: ["nyts_vaping_hs_us", "nyts_smoking_hs_us"], labels: ["Vaped in the last 30 days", "Smoked a cigarette in the last 30 days"],
      colors: ["#8a3ffc", "#795548"], sameAxis: true, entities: [US], from: 2011, kicker: "Then vaping", phase: "observed",
      about: "the US National Youth Tobacco Survey",
      say: (d) => {
        const v = peakAndLast(d, "USA", 0), s = peakAndLast(d, "USA", 1);
        if (!v || !s) return missing("US youth tobacco figures");
        return `Among US high school students, vaping went from ${d.fmt(v.first.value)} in ${v.first.year} to ${d.fmt(v.peak.value)} in ${v.peak.year}, then fell back to ${d.fmt(v.last.value)} in ${v.last.year}`
          + ` after flavour limits and a minimum age of 21. Cigarette smoking fell from ${d.fmt(s.first.value)} to ${d.fmt(s.last.value)}. Whether vaping leads young people to cigarettes or away from them is still argued over; so far smoking has kept falling.`;
      } },
    { kind: "whatif", indicator: "smoking_share_adults", entities: KEY, trendFrom: 2010, trendTo: 2022, to: 2045, kicker: "How soon smoke-free?", phase: "projected",
      sliders: [{ id: "extra", label: "Extra fall each year from new rules", min: 0, max: 15, step: 1, value: 5, unit: "%" }],
      model: (base, years, v) => base * (1 - v.extra / 100) ** years,
      tiles: (d) => {
        const free = (pts: [number, number][]) => pts.find(([, x]) => x < 5)?.[0];
        const a = free(d.without), b = free(d.with);
        return [
          { value: d.fmt(d.without.at(-1)?.[1]), label: `adults using tobacco in ${d.to}, trend carried on` },
          { value: d.fmt(d.with.at(-1)?.[1]), label: `in ${d.to} with the new rules` },
          { value: b ? String(b) : `after ${d.to}`, label: `under 5% (smoke-free) with the rules${a ? `; ${a} without` : ""}` },
        ];
      },
      say: (d) => `${d.entity.name}: ${d.fmt(d.last.value)} of adults used tobacco in ${d.last.year}, ${moving(d.trend, "points")}. `
        + `If new rules (a generation ban, fewer shops, less nicotine) cut that by a further ${d.v.extra}% each year, it would be ${d.fmt(d.with.at(-1)?.[1])} by ${d.to}, against ${d.fmt(d.without.at(-1)?.[1])} on the trend alone.` },
  ],
};

// ================================================================ opioids
const OPIOIDS: Story = {
  id: "opioids", group: "people", title: "Opioids: three waves and a turn", colour: "#7b1f3a",
  blurb: "In the United States, pain pills, then heroin, then fentanyl drove overdose deaths up for twenty years. In 2024 they fell by about a quarter, the biggest fall on record. Why, and will it last?",
  sources: "CDC National Center for Health Statistics (overdose deaths; 2024 provisional) and CDC WONDER via Our World in Data (death rates by drug); IHME Global Burden of Disease "
    + "via Our World in Data (deaths from opioid use, every country). Chips on each step: Observed is measured, Early signs is first readings only.",
  steps: [
    { kind: "lines", indicator: "us_overdose_deaths", entities: [US], from: 1999, kicker: "Twenty years of rising deaths", phase: "observed",
      about: "US overdose deaths",
      say: (d) => {
        const p = peakAndLast(d, "USA");
        if (!p) return missing("US overdose figures");
        return `Drug overdoses killed ${whole(p.first.value)} Americans in ${p.first.year} and ${whole(p.peak.value)} in ${p.peak.year}, more than car crashes and guns killed together that year.`
          + (p.last.year > p.peak.year ? ` In ${p.last.year} the count was ${whole(p.last.value)}, ${fallPct(p.peak.value, p.last.value)}% below the peak.` : "");
      } },
    { kind: "lines", indicator: "us_prescription_opioid_rate", indicators: ["us_prescription_opioid_rate", "us_heroin_overdose_rate", "us_synthetic_opioid_rate"],
      labels: ["Prescription opioids", "Heroin", "Fentanyl and other synthetic opioids"], colors: ["#d4580c", "#5b3a6b", "#b0186a"], sameAxis: true, entities: [US], from: 1999,
      kicker: "Three waves", phase: "observed", about: "US overdose death rates by drug",
      say: (d) => {
        const rx = peakAndLast(d, "USA", 0), h = peakAndLast(d, "USA", 1), f = peakAndLast(d, "USA", 2);
        if (!rx || !h || !f) return missing("US overdose death rates by drug");
        return `Deaths per 100,000 people: prescription opioids rose to ${rx.peak.value.toFixed(1)} by ${rx.peak.year}; heroin, which people turned to when pills got harder to get, peaked at ${h.peak.value.toFixed(1)} in ${h.peak.year};`
          + ` fentanyl and other synthetic opioids reached ${f.peak.value.toFixed(1)} in ${f.peak.year}, far above the first two waves.`;
      } },
    { kind: "timeline", kicker: "How it happened", phase: "observed",
      say: "A strong painkiller sold as hard to get hooked on, then a crackdown on pills that pushed people to heroin, then fentanyl, cheap and so strong that a tiny mistake kills. Naloxone, which reverses an overdose, became easy to get only late on.",
      items: [
        { year: 1996, label: "OxyContin launched", note: "Marketed as having little risk of addiction." },
        { year: 2007, label: "Purdue Pharma pleads guilty", note: "To misleading doctors about addiction; it later pleaded guilty again in 2020." },
        { year: 2010, label: "OxyContin reformulated", note: "Harder to crush and inject; many users moved to heroin." },
        { year: 2013, label: "Fentanyl spreads in the illegal supply", note: "Made cheaply, mostly from chemicals shipped from China, and mixed into heroin and fake pills." },
        { year: 2016, label: "CDC guideline on prescribing opioids" },
        { year: 2017, label: "US declares a public health emergency" },
        { year: 2020, label: "The pandemic year", note: "Deaths jump by about 30%." },
        { year: 2023, label: "Naloxone sold over the counter", note: "Narcan nasal spray approved without a prescription." },
        { year: 2024, label: "Deaths fall by about a quarter", note: "The biggest one-year fall on record, in almost every state." },
      ] },
    { kind: "lines", indicator: "us_overdose_deaths", entities: [US], from: 2015, kicker: "The turn", phase: "early",
      about: "US overdose deaths",
      say: (d) => {
        const p = peakAndLast(d, "USA");
        if (!p) return missing("US overdose figures");
        return `${whole(p.last.value)} deaths in ${p.last.year}, against ${whole(p.peak.value)} at the peak. The reasons are argued over: naloxone everywhere, more people on treatment such as buprenorphine, a weaker fentanyl supply,`
          + ` and, grimly, fewer people left at the highest risk. Deaths are still ${(p.last.value / p.first.value).toFixed(1)} times the ${p.first.year} level, and provisional monthly figures will show whether the fall holds.`;
      } },
    { kind: "lines", indicator: "opioid_death_rate", entities: [...KEY, e("CAN", "Canada"), WORLD], from: 1990, kicker: "Elsewhere", phase: "observed",
      about: "deaths from opioid use (Global Burden of Disease)",
      say: (d) => {
        const rows = [...KEY, e("CAN", "Canada"), WORLD].map((x) => ({ x, l: d.last(x.id) })).filter((r) => r.l).sort((a, b) => b.l!.value - a.l!.value);
        if (!rows.length) return missing("Figures on deaths from opioid use");
        return `Deaths from opioid use per 100,000 people, age-standardised, ${rows[0].l!.year}: ${list(rows.map((r) => `${the(r.x.name)} ${d.fmt(r.l!.value)}`))}.`
          + " North America's crisis is mostly fentanyl; elsewhere, heroin and prescription opioids. New Zealand and Australia have so far kept fentanyl mostly out.";
      } },
    { kind: "map", indicator: "opioid_death_rate", kicker: "The world map", phase: "observed",
      say: (d) => `Deaths from opioid use, ${d.ranking.year}: highest in ${top3(d.ranking.rows, d.fmt)}. Countries at 5 or more per 100,000: ${d.count((v) => v >= 5)} of ${d.ranking.rows.length}.` },
  ],
};

// ================================================================ teenagers and phones
const PHONES: Story = {
  id: "teens-and-phones", group: "people", title: "Teenagers, phones and mental health", colour: "#2b6cb0",
  blurb: "Around 2012 most teenagers got a smartphone, and soon after, reports of depression and anxiety among them rose. Is the phone the cause? Researchers disagree, and schools and governments have started to act anyway.",
  sources: "Pew Research Center (US teens online); SAMHSA National Survey on Drug Use and Health (US teen depression); IHME Global Burden of Disease via Our World in Data "
    + "(depression and anxiety by age, modelled); published studies named in the steps. Chips on each step: Observed is measured, Early signs is first readings only, Projected is still to come.",
  steps: [
    { kind: "lines", indicator: "pew_teens_online_constantly_us", indicators: ["pew_teens_online_constantly_us", "nsduh_teen_depression_us"],
      labels: ["Online almost constantly (13-17, Pew)", "Major depression in the last year (12-17, NSDUH)"], colors: ["#2b6cb0", "#b0186a"], sameAxis: true,
      entities: [US], from: 2005, bands: [{ from: 2012, to: 2015, label: "Most teens get a smartphone" }], kicker: "The great rewiring?", phase: "observed",
      about: "US surveys of teenagers",
      say: (d) => {
        const o = peakAndLast(d, "USA", 0), m = peakAndLast(d, "USA", 1);
        if (!m) return missing("US teen surveys");
        const m11 = d.at("USA", 2010, 1);
        return `US teenagers with a major depressive episode in the last year: ${d.fmt(m11, 1)} in 2010, ${d.fmt(m.peak.value, 1)} in ${m.peak.year} and ${d.fmt(m.last.value, 1)} in ${m.last.year}.`
          + (o ? ` Those online almost constantly went from ${d.fmt(o.first.value, 0)} in ${o.first.year} to ${d.fmt(o.last.value, 0)} in ${o.last.year}.` : "")
          + " The rise began around 2012, when smartphones and social media apps became normal for teenagers.";
      } },
    { kind: "lines", indicator: "depression_share_15_19", entities: [...KEY, WORLD], from: 1990, kicker: "In the four countries", phase: "observed",
      about: "depression among 15 to 19 year olds (Global Burden of Disease)",
      say: (d) => {
        const rows = [...KEY, WORLD].map((x) => ({ x, a: d.at(x.id, 2010), l: d.last(x.id) })).filter((r) => r.l && r.a);
        if (!rows.length) return missing("Figures on depression by age");
        return `Share of 15 to 19 year olds with depression, ${rows[0].l!.year} against 2010: ${list(rows.map((r) => `${the(r.x.name)} ${d.fmt(r.l!.value)} (${d.fmt(r.a)})`))}.`
          + " These are modelled estimates that change slowly; surveys that ask teenagers directly show bigger rises, especially among girls.";
      } },
    { kind: "lines", indicator: "anxiety_share_15_19", entities: [...KEY, WORLD], from: 1990, kicker: "And anxiety", phase: "observed",
      about: "anxiety disorders among 15 to 19 year olds (Global Burden of Disease)",
      say: (d) => {
        const rows = [...KEY, WORLD].map((x) => ({ x, a: d.at(x.id, 2010), l: d.last(x.id) })).filter((r) => r.l && r.a);
        if (!rows.length) return missing("Figures on anxiety by age");
        const up = rows.filter((r) => r.l!.value > r.a! * 1.05);
        return `Anxiety disorders among 15 to 19 year olds rose by more than 5% since 2010 in ${up.length ? list(up.map((r) => the(r.x.name))) : "none of these"}; `
          + `in ${rows[0].l!.year}, ${list(rows.map((r) => `${the(r.x.name)} ${d.fmt(r.l!.value)}`))}.`;
      } },
    { kind: "timeline", kicker: "The argument", phase: "early",
      say: "One side says phones and social media rewired childhood, crowding out sleep, play and friends. The other says the studies find small effects, that the rise has other causes (more willingness to report, worry about money and the climate, the pandemic), and that cause and effect can run both ways.",
      items: [
        { year: 2017, label: "Twenge: \"Have smartphones destroyed a generation?\"", note: "Teen loneliness and depression jump just as smartphone ownership passes half." },
        { year: 2019, label: "Orben and Przybylski", note: "Across 355,000 teenagers, screen time explains under 1% of the differences in well-being." },
        { year: 2023, label: "US Surgeon General's advisory on social media", note: "Not enough evidence that it is safe for children; calls for limits." },
        { year: 2024, label: "Haidt, The Anxious Generation; Odgers' reply in Nature", note: "Haidt argues phone-based childhood is the main cause; Odgers says the evidence does not show that." },
        { year: 2025, label: "Studies of school bans disagree", note: "A Norwegian study found better grades and mental health for girls after bans; a study of English schools found no difference in well-being between strict and relaxed rules." },
      ] },
    { kind: "timeline", kicker: "Acting anyway", phase: ["observed", "projected"],
      say: "Without waiting for the argument to settle, schools and governments have moved. New Zealand banned phones in school hours in 2024; Australia went further in December 2025, making social media companies keep under-16s off their apps. Whether teenagers' mental health improves will show in surveys over the next few years.",
      items: [
        { year: 2018, label: "France bans phones in schools up to age 15" },
        { year: 2023, label: "UNESCO urges limits on phones in schools", note: "Its Global Education Monitoring report." },
        { year: 2024, label: "New Zealand bans phones in school hours", note: "From the start of Term 2 (April 2024); England issues guidance to the same effect." },
        { year: 2025, label: "Many US states pass bell-to-bell phone bans; Australia's under-16 social media ban starts",
          note: "From 10 December 2025, platforms must take reasonable steps to keep under-16s from having accounts." },
        { year: 2027, label: "First fuller results expected", note: "Survey rounds after the bans, in New Zealand, Australia and the US, will show whether anything changed." },
      ] },
  ],
};

// ================================================================ cheap solar
const SOLAR: Story = {
  id: "cheap-solar", group: "energy", title: "Cheap sun: solar, coal and the peak", colour: "#e0a800",
  blurb: "Solar panels cost 99% less than in the 1970s. They are now the fastest-growing source of electricity, coal's share is falling, and the open question is whether the world's emissions have peaked.",
  sources: "Solar module prices: IRENA, Nemet and Farmer and Lafond via Our World in Data; electricity mix and coal use: Our World in Data energy dataset (Ember, Energy Institute); "
    + "CO2: Global Carbon Project. Chips on each step: Observed is measured, Early signs is first readings only, Projected is a what-if.",
  steps: [
    { kind: "lines", indicator: "solar_module_price", entities: [WORLD], from: 1975, kicker: "The price collapse", phase: "observed",
      about: "solar module prices",
      say: (d) => {
        const p = peakAndLast(d, "world");
        if (!p) return missing("Solar price figures");
        return `A watt of solar panel cost $${p.first.value.toFixed(2)} in ${p.first.year} (in today's dollars) and $${p.last.value.toFixed(2)} in ${p.last.year}: ${fallPct(p.first.value, p.last.value)}% cheaper.`
          + " Each time the world's installed solar doubled, the price fell by about a fifth.";
      } },
    { kind: "lines", indicator: "solar_share_elec", entities: [WORLD, CN, AU, UK, US, NZ], from: 2005, kicker: "Panels everywhere", phase: "observed",
      about: "solar's share of electricity",
      say: (d) => {
        const w = d.last("world"), a = d.last("AUS"), c = d.last("CHN"), n = d.last("NZL");
        if (!w) return missing("Electricity mix figures");
        return `Solar made ${d.fmt(w.value)} of the world's electricity in ${w.year}, from ${d.fmt(d.at("world", 2015))} in 2015.`
          + (a ? ` Australia, with rooftop panels on a third of houses, is at ${d.fmt(a.value)}` : "") + (c ? `; China ${d.fmt(c.value)}` : "") + (n ? `; New Zealand, mostly hydro, ${d.fmt(n.value)}.` : ".");
      } },
    { kind: "map", indicator: "solar_share_elec", kicker: "Who leads", phase: "observed",
      say: (d) => `Solar's share of electricity, ${d.ranking.year}: ${d.count((v) => v >= 20)} countries get a fifth or more from the sun, led by ${top3(d.ranking.rows, d.fmt)}.` },
    { kind: "lines", indicator: "coal_share_elec", entities: [WORLD, CN, IN, US, UK], from: 1985, kicker: "Coal's share falls", phase: "observed",
      about: "coal's share of electricity",
      say: (d) => {
        const w = peakAndLast(d, "world"), u = peakAndLast(d, "GBR");
        if (!w) return missing("Electricity mix figures");
        return `Coal made ${d.fmt(w.peak.value)} of the world's electricity at its peak share in ${w.peak.year}, and ${d.fmt(w.last.value)} in ${w.last.year}.`
          + (u ? ` The United Kingdom, where coal power began, went from ${d.fmt(u.first.value)} in ${u.first.year} to ${d.fmt(u.last.value)}; its last coal plant closed in September 2024.` : "");
      } },
    { kind: "lines", indicator: "coal_consumption", entities: [WORLD, CN, IN, US], from: 1990, kicker: "But not coal itself, yet", phase: ["observed", "early"],
      about: "coal use",
      say: (d) => {
        const w = peakAndLast(d, "world"), c = peakAndLast(d, "CHN"), u = peakAndLast(d, "USA");
        if (!w) return missing("Coal use figures");
        const atPeak = w.last.year === w.peak.year;
        return `World coal use ${atPeak ? `was at a record in ${w.last.year}` : `peaked in ${w.peak.year}`}: electricity demand grew faster than solar and wind could cover it, above all in China and India.`
          + (c ? ` China burns ${Math.round((c.last.value / w.last.value) * 100)}% of the world's coal.` : "")
          + (u ? ` US coal use is down ${fallPct(u.peak.value, u.last.value)}% from its ${u.peak.year} peak.` : "");
      } },
    { kind: "lines", indicator: "co2_gcp", entities: [WORLD, CN, US, IN], from: 1990, kicker: "Has CO2 peaked?", phase: "early",
      about: "CO2 emissions (Global Carbon Project)",
      say: (d) => {
        const w = peakAndLast(d, "world"), c = peakAndLast(d, "CHN");
        if (!w) return missing("CO2 figures");
        return `The world's CO2 from fossil fuels ${w.last.year === w.peak.year ? `was at a record in ${w.last.year}` : `peaked in ${w.peak.year} so far`}.`
          + (c ? ` China, about a third of the total, ${c.last.year === c.peak.year ? `was also at a record in ${c.last.year}` : `peaked in ${c.peak.year}`};` : "")
          + " analyses of China's monthly figures suggest its emissions have been flat or falling since early 2024, as solar and wind cover new demand. If that holds, the world's peak may be close.";
      } },
    { kind: "whatif", indicator: "coal_share_elec", entities: [WORLD, CN, IN, US], trendFrom: 2014, trendTo: 2024, to: 2040, kicker: "How fast could coal go?", phase: "projected",
      sliders: [{ id: "extra", label: "Extra solar and wind a year (points of the mix)", min: 0, max: 3, step: 0.25, value: 1, unit: "" }],
      model: (base, years, v) => base - v.extra * years,
      tiles: (d) => [
        { value: d.fmt(d.without.find(([y]) => y === 2035)?.[1]), label: "coal's share in 2035, trend carried on" },
        { value: d.fmt(d.with.find(([y]) => y === 2035)?.[1]), label: "in 2035 with the extra solar and wind" },
        { value: String(d.with.find(([, x]) => x <= 0)?.[0] ?? `after ${d.to}`), label: "coal gone from electricity" },
      ],
      say: (d) => `${d.entity.name}: coal made ${d.fmt(d.last.value)} of electricity in ${d.last.year}, ${moving(d.trend, "points")} since 2014. `
        + `If solar and wind (with batteries) took a further ${d.v.extra} ${d.v.extra === 1 ? "point" : "points"} of the mix from coal each year, coal would be at ${d.fmt(d.with.at(-1)?.[1])} by ${d.to}.` },
  ],
};

// ================================================================ fewer babies
const BABIES: Story = {
  id: "fewer-babies", group: "people", title: "Fewer babies: what comes next", colour: "#b23a48",
  blurb: "Families shrank, then populations started to age, and now there are fewer workers for every retiree. Governments are paying people to have children. It has not worked much yet.",
  sources: "UN World Population Prospects (estimates to the latest year, projections after); government announcements named in the steps. Chips on each step: Observed is measured, "
    + "Early signs is first readings only, Projected is the UN's middle path.",
  steps: [
    { kind: "lines", indicator: "tfr", entities: [KR, JP, e("ITA", "Italy"), NZ, US, WORLD], from: 1950, to: 2100, kicker: "Smaller families", phase: ["observed", "projected"],
      about: "children per woman (UN)",
      say: (d) => {
        const k = d.last("KOR"), w = d.last("world"), we = d.end("world"), n = d.last("NZL");
        if (!w) return missing("Fertility figures");
        return `Children per woman: the world ${d.fmt(d.at("world", 1965))} in 1965 and ${d.fmt(w.value)} in ${w.year}` + (k ? `; South Korea ${d.fmt(k.value)}, the lowest anywhere` : "")
          + (n ? `; New Zealand ${d.fmt(n.value)}` : "") + `. About 2.1 keeps a population steady without migration.`
          + (we && we.year > w.year ? ` The UN expects the world to fall below that around the 2050s and reach ${d.fmt(we.value)} by ${we.year}.` : "");
      } },
    { kind: "lines", indicator: "median_age", entities: [KR, JP, NZ, US, WORLD], from: 1950, to: 2100, kicker: "Then populations age", phase: ["observed", "projected"],
      about: "median age (UN)",
      say: (d) => {
        const k = d.last("KOR"), ke = d.end("KOR"), n = d.last("NZL"), ne = d.end("NZL");
        if (!k) return missing("Median age figures");
        return `Half of South Koreans are older than ${d.fmt(k.value)} (${k.year})${ke && ke.year > k.year ? `; by ${ke.year}, on the UN's middle path, ${d.fmt(ke.value)}` : ""}.`
          + (n ? ` New Zealand: ${d.fmt(n.value)}${ne && ne.year > n.year ? `, rising to ${d.fmt(ne.value)}` : ""}, kept younger by migration.` : "");
      } },
    { kind: "lines", indicator: "old_age_dependency_ratio", entities: [KR, JP, NZ, AU, UK, US], from: 1960, to: 2075, kicker: "Fewer workers for every retiree", phase: ["observed", "projected"],
      about: "people 65 and over per 100 of working age (UN)",
      say: (d) => {
        const per = (v: number | null | undefined) => (v ? (100 / v).toFixed(1) : "–");
        const k = d.last("KOR"), ke = d.end("KOR"), n = d.last("NZL"), ne = d.end("NZL"), k60 = d.at("KOR", 1960);
        if (!k) return missing("Dependency figures");
        const kAhead = ke && ke.year > k.year ? ke : null, nAhead = n && ne && ne.year > n.year ? ne : null;
        return `In 1960 South Korea had ${per(k60)} people of working age for each person over 65; in ${k.year}, ${per(k.value)}${kAhead ? `; by ${kAhead.year} the UN expects ${per(kAhead.value)}` : ""}.`
          + (n ? ` New Zealand: ${per(n.value)} now${nAhead ? ` and ${per(nAhead.value)} in ${nAhead.year}` : ""}.` : "")
          + " Fewer workers for each retiree means more tax on each for pensions and health care, or later retirement.";
      } },
    { kind: "timeline", kicker: "Paying for babies", phase: "observed",
      say: "Governments have tried cash, tax breaks, cheap loans, free childcare and longer parental leave. South Korea has spent the most for the least so far; Hungary's rise was real but has partly faded.",
      items: [
        { year: 1980, label: "China's one-child policy", note: "Eased to two children in 2016 and three in 2021, with little effect on births." },
        { year: 2006, label: "South Korea's first plan for low fertility", note: "Over the next 17 years it spent more than 380 trillion won (about US$280 billion)." },
        { year: 2010, label: "Hungary's family policy begins", note: "Tax breaks for parents, then loans written off after a third child (2019) and no income tax for mothers of four." },
        { year: 2023, label: "Japan's \"unprecedented\" child plan", note: "About 3.6 trillion yen a year more for families." },
        { year: 2024, label: "South Korea declares a demographic national emergency", note: "A new ministry for population strategy is planned." },
      ] },
    { kind: "lines", indicator: "tfr", entities: [KR, HU, JP, e("FRA", "France")], from: 2000, kicker: "Has it worked?", phase: "early",
      about: "children per woman (UN)",
      say: (d) => {
        const h = series(d, "HUN"), low = h.filter((x) => x.year >= 2005 && x.year <= 2014).sort((a, b) => a.value - b.value)[0],
          high = h.filter((x) => x.year >= 2015).sort((a, b) => b.value - a.value)[0], hl = h.at(-1);
        const k = series(d, "KOR"), kl = k.at(-1), kp = k.at(-2);
        if (!hl || !kl) return missing("Fertility figures");
        return (low && high ? `Hungary rose from ${d.fmt(low.value)} in ${low.year} to ${d.fmt(high.value)} in ${high.year}, then slipped to ${d.fmt(hl.value)} by ${hl.year}.` : "")
          + ` South Korea: ${d.fmt(kl.value)} in ${kl.year}${kp ? (kl.value > kp.value ? `, its first rise in years (from ${d.fmt(kp.value)})` : `, from ${d.fmt(kp.value)}`) : ""}.`
          + " France, with long-standing support for families, is among the highest in Europe. Money seems to help a little; it has not brought any rich country back to 2.1.";
      } },
  ],
};

// ================================================================ lead and crime
const LEAD: Story = {
  id: "lead-and-crime", group: "people", title: "Lead in petrol, and the crime wave", colour: "#5d6d7e",
  blurb: "For seventy years petrol carried lead into the air children breathed. Crime rose, and about twenty years after lead was taken out, crime fell. Coincidence, or cause? Both sides of the argument.",
  sources: "CDC NHANES (US children's blood lead); FBI Uniform Crime Reports (US violent crime, as published); IHME Global Burden of Disease via Our World in Data (deaths from "
    + "violence); UNEP (dates leaded petrol ended); published studies named in the steps. Chips on each step: Observed is measured, Projected is a prediction still to be tested.",
  steps: [
    { kind: "timeline", kicker: "Lead in, lead out", phase: "observed",
      say: "Lead added to petrol stopped engines knocking. It also came out of exhausts as dust that children breathed and swallowed. Rich countries took it out from the 1970s on; the last country stopped selling it in 2021.",
      items: [
        { year: 1921, label: "Tetraethyl lead found to stop engine knock", note: "Leaded petrol goes on sale in the US in 1923." },
        { year: 1965, label: "Clair Patterson warns lead is everywhere", note: "Lead in people was hundreds of times natural levels." },
        { year: 1975, label: "US cars need unleaded petrol", note: "Catalytic converters, which lead ruins, become standard; lead in US petrol is cut sharply by 1986." },
        { year: 1996, label: "US bans leaded petrol for cars; New Zealand ends it too" },
        { year: 2000, label: "European Union and United Kingdom ban it" },
        { year: 2002, label: "Australia ends it" },
        { year: 2006, label: "Most of sub-Saharan Africa stops" },
        { year: 2021, label: "Algeria, the last country, stops selling it", note: "UNEP declares leaded petrol over worldwide." },
      ] },
    { kind: "lines", indicator: "child_blood_lead_us", entities: [US], kicker: "Lead in children's blood", phase: "observed",
      about: "US children's blood lead (NHANES)",
      say: (d) => {
        const p = peakAndLast(d, "USA");
        if (!p) return missing("Blood lead figures");
        return `The typical US child aged 1 to 5 had ${d.fmt(p.first.value)} micrograms of lead per decilitre of blood in ${p.first.year} and ${d.fmt(p.last.value)} in ${p.last.year}, a fall of ${fallPct(p.first.value, p.last.value)}%. No level is known to be safe; lead harms the developing brain, including self-control.`;
      } },
    { kind: "lines", indicator: "us_violent_crime_rate", entities: [US], from: 1960, kicker: "Crime rose, then fell", phase: "observed",
      bands: [{ from: 1975, to: 1986, label: "Lead taken out of US petrol" }], about: "US violent crime (FBI)",
      say: (d) => {
        const p = peakAndLast(d, "USA");
        if (!p) return missing("US crime figures");
        return `US violent crime per 100,000 people rose from ${d.fmt(p.first.value, 0)} in ${p.first.year} to ${d.fmt(p.peak.value, 0)} in ${p.peak.year}, then fell to ${d.fmt(p.last.value, 0)} by ${p.last.year}.`
          + ` The peak came about twenty years after lead in petrol peaked in the early 1970s: the age at which the children who breathed the most would be at their most likely to offend.`;
      } },
    { kind: "lines", indicator: "homicide_death_rate_gbd", entities: [...KEY, WORLD], from: 1980, kicker: "Other countries fell too", phase: "observed",
      about: "deaths from violence (Global Burden of Disease)",
      say: (d) => {
        const rows = [...KEY, WORLD].map((x) => ({ x, p: peakAndLast(d, x.id) })).filter((r) => r.p);
        if (!rows.length) return missing("Figures on deaths from violence");
        return `Deaths from violence per 100,000 people fell from their highest since 1980 in ${list(rows.map((r) => `${the(r.x.name)} (${d.fmt(r.p!.peak.value)} in ${r.p!.peak.year}, ${d.fmt(r.p!.last.value)} in ${r.p!.last.year})`))}.`
          + " Countries that took lead out later tended to see their crime fall later, which is the strongest point for the theory.";
      } },
    { kind: "timeline", kicker: "The argument", phase: "early",
      say: "For: the timing matches in many countries, US states and cities that cut lead earlier saw crime fall earlier, and children exposed to more lead are more often in trouble later. Against: many other things changed (policing, prisons, the crack market ending, abortion laws, the economy), and a careful review found the published effect is inflated by studies with striking results being more likely to get printed. Most researchers now think lead played a part, but not most of it.",
      items: [
        { year: 2000, label: "Nevin", note: "Lead in petrol tracks US violent crime about 23 years later." },
        { year: 2001, label: "Donohue and Levitt", note: "A rival explanation: legal abortion from the 1970s." },
        { year: 2007, label: "Reyes", note: "Lead's removal could explain about half of the 1990s fall in US violent crime." },
        { year: 2019, label: "Aizer and Currie", note: "Rhode Island children with more lead were more often suspended from school and held in juvenile detention." },
        { year: 2022, label: "Higney, Hanley and Moro: a review of the studies", note: "Signs that big effects were more likely to be published; the true effect is probably real but too small to explain most of the fall." },
      ] },
    { kind: "map", indicator: "homicide_death_rate_gbd", kicker: "The test still to come", phase: "projected",
      say: (d) => `Deaths from violence, ${d.ranking.year}: highest in ${top3(d.ranking.rows, d.fmt)}.`
        + " Much of Africa, the Middle East and Asia took lead out of petrol only in the 2000s. If the theory is right, violence there should fall over the 2020s and 2030s more than other causes would explain: a test that is still running." },
  ],
};

export const CYCLE_STORIES: Story[] = [SMOKING, OPIOIDS, PHONES, SOLAR, BABIES, LEAD];
