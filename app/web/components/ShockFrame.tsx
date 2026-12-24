"use client";

import type { ReactNode } from "react";
import Grid from "@/components/Grid";
import Tabs from "@/components/Tabs";
import { SHOCK_VIEWS } from "@/lib/views";

// Big shocks (/shocks), Episodes (/episodes) and Financial crises (/crises) read as one page called Shocks and crises:
// the same heading and tabs over each. Each keeps its own address, so old links and favourites still open.
export default function ShockFrame({ view, children }: { view: "shocks" | "episodes" | "crises"; children: ReactNode }) {
  return (
    <Grid className="sector-page">
      <h1 style={{ marginBottom: 0 }}>Shocks and crises</h1>
      <Tabs page={SHOCK_VIEWS} tab={view} />
      {children}
    </Grid>
  );
}
