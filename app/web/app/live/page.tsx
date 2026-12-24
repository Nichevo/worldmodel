"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import Grid from "@/components/Grid";
import PlaneEmergencies from "@/components/PlaneEmergencies";
import { Counts, Planes, ShipCard, Ships, Sweeps } from "@/components/LiveTables";
import PortHistory from "@/components/PortHistory";
import { SchedulesBoard } from "@/components/ShipSchedule";
import { ServicesTab } from "@/components/ShipServices";
import SideTabs from "@/components/SideTabs";
import { useTab } from "@/lib/tab";
import { LIVE_VIEWS, viewIds } from "@/lib/views";

function LivePage() {
  const sp = useSearchParams();
  const router = useRouter();
  const [tab] = useTab(viewIds(LIVE_VIEWS), "ships");
  const init = (k: string) => sp.get(k) ?? "";
  // A counts row opens the list with that filter (the list keeps it until changed).
  const drill = (t: "ships" | "planes", f: Record<string, string>) => {
    const q = new URLSearchParams({ tab: t, ...f });
    router.push(`/live?${q.toString()}`, { scroll: false });
  };
  const key = ["group", "q", "to", "came", "airline", "from", "ontime"].map(init).join("|");
  const open = sp.get("id");
  const setParams = (p: Record<string, string | null>) => {
    const q = new URLSearchParams(sp.toString());
    for (const [k, v] of Object.entries(p)) { if (v === null) q.delete(k); else q.set(k, v); }
    router.replace(`/live?${q.toString()}`, { scroll: false });
  };
  return (
    <Grid>
      <div className="title-row"><h1>Ships and planes</h1></div>
      <SideTabs page={LIVE_VIEWS} tab={tab}>
      {tab === "ships" && <><Ships key={key} init={init} open={open} setOpen={(id) => setParams({ id })} /><Sweeps /></>}
      {tab === "planes" && <Planes key={key} init={init} open={open} setOpen={(id) => setParams({ id })} />}
      {tab === "ship-counts" && <Counts what="ships" drill={drill} />}
      {tab === "schedules" && <><SchedulesBoard openShip={(id) => setParams({ id })} />{open && <ShipCard id={open} onClose={() => setParams({ id: null })} />}</>}
      {tab === "ports" && <><PortHistory initial={sp.get("port") ?? ""} openShip={(id) => setParams({ id })} />{open && <ShipCard id={open} onClose={() => setParams({ id: null })} />}</>}
      {tab === "services" && <><ServicesTab initial={sp.get("service") ?? ""} openShip={(id) => setParams({ id })} />{open && <ShipCard id={open} onClose={() => setParams({ id: null })} />}</>}
      {tab === "plane-counts" && <Counts what="planes" drill={drill} />}
      {tab === "emergencies" && <PlaneEmergencies />}
      </SideTabs>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><LivePage /></Suspense>;
}
