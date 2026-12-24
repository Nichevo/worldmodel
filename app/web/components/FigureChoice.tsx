"use client";

import { useEffect, useState } from "react";
import { api, type Indicator } from "@/lib/api";
import IndicatorSelect from "@/components/IndicatorSelect";

// One figure, for a form: the drop-down of every indicator, which fetches its own list.
let cache: Promise<Indicator[]> | null = null;
const figures = () => (cache ??= api.indicators().catch(() => { cache = null; return []; }));

export default function FigureChoice({ value, onChange, label = "Figure" }: { value: string; onChange: (id: string) => void; label?: string }) {
  const [list, setList] = useState<Indicator[]>([]);
  useEffect(() => { figures().then(setList); }, []);
  return <span className="figure-choice">{label}<IndicatorSelect indicators={list} value={value} onChange={onChange} label="" /></span>;
}
