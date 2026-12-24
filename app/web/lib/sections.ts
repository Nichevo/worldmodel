// The parts of a country's page, and which of them a figure's chart belongs in: by its subject in the catalogue, then by
// words in its id for the few subjects that cover more than one.
import type { Indicator } from "./api";

export type SectionId = "people" | "money" | "places" | "energy" | "climate" | "world" | "laws" | "history";

const DOMAIN: [RegExp, SectionId][] = [
  [/^sectors: energy/, "energy"], [/^(sectors|kinds of goods)/, "money"],
  [/^(population|migration|education|health|poverty|religion|languages?|demograph\w*|society|disease)$/, "people"],
  [/^(economy|debt|finance|prices|housing|trade|business|labour|aid|science|money|markets|technology)$/, "money"],
  [/^(cities|infrastructure|geography|transport|tourism|internet|places)$/, "places"],
  [/^energy$/, "energy"], [/^(environment|climate|pollution|nature|agriculture|land|water|weather)$/, "climate"],
  [/^(crime|law|laws|justice)$/, "laws"], [/^(military|conflict|government|governance|politics|democracy|elections|security)$/, "world"],
];
const WORDS: [RegExp, SectionId][] = [
  [/unemploy|labou?r_force|_share_exports|_share_imports/, "money"],
  [/homicide|prison|crime|police/, "laws"], [/tourist|tourism|airport|internet|broadband|railway|port_calls/, "places"], [/pm25|co2|ghg|forest|temperature|emission/, "climate"],
  [/electric|energy|renewable|oil_|coal|gas_prod/, "energy"], [/military|parliament|democra|corruption|governance/, "world"],
  [/population|^pop_|birth|death|life_exp|school|health|obesity|tobacco|suicide|migra/, "people"], [/gdp|debt|price|rate|trade|export|import|wage|income/, "money"],
];

export function sectionOf(i: Pick<Indicator, "indicator_id" | "domain">): SectionId {
  const d = (i.domain ?? "").toLowerCase(), id = i.indicator_id.toLowerCase();
  const sure = WORDS.slice(0, 4).find(([re]) => re.test(id) && !/^(energy|economy|population)$/.test(d));
  return sure?.[1] ?? DOMAIN.find(([re]) => re.test(d))?.[1] ?? WORDS.find(([re]) => re.test(id))?.[1] ?? "world";
}
