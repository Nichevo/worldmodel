"use client";

import Link from "next/link";
import { type ReactNode } from "react";
import Grid from "@/components/Grid";
import SideTabs from "@/components/SideTabs";
import { FORECAST_VIEWS } from "@/lib/views";

// The forecast pages (/predictions, /outlook, /crowd and /forecasts) read as one page called Forecasts: the same
// heading and one list of all their views down the left side. Each page draws its own views inside it.
export default function ForecastFrame({ tab, intro, ask, settings = "predictions", children }: {
  tab: string; intro: ReactNode; ask?: ReactNode; settings?: string; children: ReactNode;
}) {
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Forecasts</h1>{ask}<Link href={`/settings#${settings}`} className="small muted">Settings</Link></div>
      <SideTabs page={FORECAST_VIEWS} tab={tab} intro={intro}>{children}</SideTabs>
    </Grid>
  );
}
