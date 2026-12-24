"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { news } from "@/lib/whatsnew";
import { useSettings } from "@/lib/settings";
import { dayText } from "@/lib/format";

// On this day: events from the events list that started on today's date in past years (Settings > Briefing).
export default function OnThisDay() {
  const s = useSettings();
  const [items, setItems] = useState<{ year: number; title: string; entity_id: string | null; name: string | null }[] | null>(null);
  useEffect(() => {
    if (s.on_this_day === false) return;
    news.onThisDay().then((d) => setItems(d.items)).catch(() => setItems([]));
  }, [s.on_this_day]);
  if (s.on_this_day === false || !items?.length) return null;
  const day = dayText(new Date(), { year: false });
  return (
    <div className="on-this-day">
      <h3 className="brief-group-head">On this day, {day}</h3>
      <ul className="since-list small">
        {items.map((e, i) => (
          <li key={i}><b>{e.year}</b>: {e.entity_id ? <Link href={`/entity/${e.entity_id}`}>{e.title}</Link> : e.title}</li>
        ))}
      </ul>
    </div>
  );
}
