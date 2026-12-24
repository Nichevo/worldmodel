"use client";

import { useEffect, useId, useState } from "react";
import { api, type Entity } from "@/lib/api";

// One country: a box you can type in, with the whole list to pick from. optional: emptying the box means no country.
let cache: Promise<Entity[]> | null = null;
const countries = () => (cache ??= api.entities().then((l) => l.filter((e) => e.type === "country")
  .sort((a, b) => a.short_name.localeCompare(b.short_name))).catch(() => { cache = null; return []; }));

export default function CountryChoice({ value, onChange, label = "Country", placeholder, optional = false }: { value: string; onChange: (id: string) => void; label?: string; placeholder?: string; optional?: boolean }) {
  const [list, setList] = useState<Entity[]>([]);
  const [text, setText] = useState("");
  const options = useId();
  useEffect(() => { countries().then(setList); }, []);
  useEffect(() => { setText(list.find((e) => e.entity_id === value)?.short_name ?? value); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (t: string) => {
    setText(t);
    if (optional && !t.trim()) { if (value) onChange(""); return; }
    const hit = list.find((e) => e.short_name.toLowerCase() === t.trim().toLowerCase() || e.entity_id === t.trim().toUpperCase());
    if (hit && hit.entity_id !== value) onChange(hit.entity_id);
  };
  // The list has come: name the country chosen, or take the one typed while it was on its way.
  useEffect(() => { if (list.length) { if (value) setText(list.find((e) => e.entity_id === value)?.short_name ?? value); else if (text) pick(text); } }, [list]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <label>{label}{" "}
      <input list={options} value={text} onChange={(e) => pick(e.target.value)} onFocus={(e) => e.target.select()}
        placeholder={placeholder} style={{ width: 170 }} aria-label={label} />
      <datalist id={options}>{list.map((e) => <option key={e.entity_id} value={e.short_name} />)}</datalist>
    </label>
  );
}
