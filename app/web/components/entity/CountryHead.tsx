"use client";

// The top of a country's page: its flag and name, one line on who leads it, its capital and its groups, and the buttons.
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import EntityName from "@/components/EntityName";
import Flag from "@/components/Flag";
import { api, type EntityDetail, type TextField } from "@/lib/api";
import { dayText } from "@/lib/format";
import { termsOf, type Term } from "@/lib/parties";

export const TYPE_LABEL: Record<string, string> = {
  country: "Country or area", historical_country: "Former state", world: "World", continent: "Continent",
  subregion: "UN sub-region", intermediate_region: "UN region", bloc: "Bloc", alliance: "Alliance", group: "Group", income_group: "Income group",
  zone: "Beyond borders", organisation: "International organisation", armed_group: "Armed group", subnational: "Region within a country",
};
const SUB_LABEL: Record<string, string> = { state: "State", county: "County", region: "Region" };

export default function CountryHead({ entity, facts, children }: { entity: EntityDetail; facts: TextField[]; children: ReactNode }) {
  const [lead, setLead] = useState<Term | null>(null);
  const [groups, setGroups] = useState(false);
  const id = entity.entity_id, country = entity.type === "country";
  useEffect(() => {
    setLead(null); setGroups(false);
    if (!country) return;
    let live = true;
    api.events({ entities: [id], kinds: ["leader"] }).then((r) => { const t = termsOf(r, "government"), last = t[t.length - 1]; if (live && last && !last.to) setLead(last); }).catch(() => undefined);
    return () => { live = false; };
  }, [id, country]);
  const fact = (key: string) => facts.find((f) => f.field_key === key)?.content.split("; ")[0];
  const leader = lead?.leader ?? fact("P6"), capital = fact("P36"), n = entity.groups.length;
  return (
    <header className="country-head">
      <h1><Flag id={id} size={30} />{entity.short_name}</h1>
      <div className="country-line">
        {entity.subdivision ? <>{SUB_LABEL[entity.subdivision.level] ?? "Region"} of <Link href={`/entity/${entity.subdivision.parent_id}`}>{entity.subdivision.parent_name}</Link>. </>
          : !country || !leader && !capital ? <>{TYPE_LABEL[entity.type] ?? entity.type}. </> : null}
        {entity.name !== entity.short_name && <>{entity.name}. </>}
        {entity.valid_to && <>Existed until {dayText(entity.valid_to)}. </>}
        {country && leader && <>Led by {leader}{lead ? <>{lead.party && lead.party !== "No party" ? ` (${lead.party})` : ""} since {lead.from.slice(0, 4)}</> : null}. </>}
        {country && capital && <>Capital {capital}. </>}
        {n > 0 && <>In <button className="link" aria-expanded={groups} onClick={() => setGroups(!groups)}>{n} group{n === 1 ? "" : "s"}</button>.</>}
      </div>
      <div className="country-buttons">{children}</div>
      {groups && <div className="country-more">{entity.groups.map((g) => (
        <Link key={g.entity_id} href={`/entity/${g.entity_id}`} className="chip"><Flag id={g.entity_id} size={12} />{g.short_name}</Link>))}</div>}
      {entity.description && <p className="country-more ink-2 small">{entity.description}</p>}
      {entity.successions.length > 0 && (
        <p className="country-more small ink-2">
          {entity.successions.map((s, i) => (
            <span key={i}>
              {s.predecessor_id === id
                ? <>Succeeded by <Link href={`/entity/${s.successor_id}`}><EntityName id={s.successor_id} /></Link></>
                : <>Formed from <Link href={`/entity/${s.predecessor_id}`}><EntityName id={s.predecessor_id} /></Link></>}
              {` (${s.kind}, ${dayText(s.date)})`}{i < entity.successions.length - 1 ? "; " : ""}
            </span>
          ))}
        </p>
      )}
    </header>
  );
}
