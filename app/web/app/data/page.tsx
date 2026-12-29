"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { BuildsCard } from "@/components/Builds";
import Addresses from "@/components/data/Addresses";
import ChecksCard from "@/components/data/Checks";
import Datasets from "@/components/data/Datasets";
import FetchMethodsCard from "@/components/FetchMethods";
import Grid from "@/components/Grid";
import KeysCard from "@/components/KeysCard";
import MemoryCard, { MemoryNote } from "@/components/MemoryRuns";
import ManualFilesCard from "@/components/ManualFiles";
import { ProblemReportButton } from "@/components/ProblemReport";
import ProblemsCard from "@/components/Problems";
import QualityTab from "@/components/QualityTab";
import { RefreshHistoryCard, StorageCard } from "@/components/RefreshHistory";
import ScrapersCard from "@/components/ScrapersCard";
import SideTabs from "@/components/SideTabs";
import { ChangesCard } from "@/components/SourceChanges";
import SureTab from "@/components/SureTab";
import { InboxCard, JobPanel, SourceHealthCard, useJob } from "@/components/Upkeep";
import { api, type Meta } from "@/lib/api";
import { follow, useHash } from "@/lib/follow";
import { timeText } from "@/lib/format";
import { useView } from "@/lib/tab";
import { DATA_VIEWS } from "@/lib/views";

type DataTab = "status" | "refreshes" | "builds" | "datasets" | "quality" | "disagree" | "storage" | "sources" | "fetch" | "files" | "keys";

// The cards that links name after a # (/data#keys), with the view each one is on.
const CARDS: Record<string, DataTab> = {
  problems: "status", "source-changes": "status", memory: "refreshes", addresses: "status", builds: "builds", storage: "storage",
  "sources-health": "sources", "fetch-methods": "fetch", scrapers: "fetch", manual: "files", inbox: "files", keys: "keys",
};
const LOWER = ["memory", "source-changes", "addresses", "scrapers", "inbox"]; // not at the top of their view: scrolled to

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><DataPage /></Suspense>;
}

function DataPage() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [asked] = useView<DataTab>(DATA_VIEWS);
  const hash = useHash();
  const tab = CARDS[hash] ?? asked;
  const { job, start } = useJob();
  const busy = !!job?.running;
  useEffect(() => { api.meta().then(setMeta).catch(() => {}); }, []);
  useEffect(() => (LOWER.includes(hash) ? follow(() => document.getElementById(hash)) : undefined), [hash]);

  return (
    <Grid>
      <div>
        <h1>Data status</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          {meta && <>The data in use was built {timeText(meta.built_at)}{meta.is_sample ? " (the sample that ships with the app)" : ""}. </>}
          What needs you is gathered on the <Link href="/todo">To do</Link> page. Something not working? <Link href="/selfcheck">Run a self check</Link> of
          every page, map layer, API call and collector, or <ProblemReportButton label="copy a problem report" /> to send for help.
        </p>
      </div>
      <SideTabs page={DATA_VIEWS} tab={tab}>
        <JobPanel job={job} />
        {tab === "status" && <><MemoryNote /><ProblemsCard /><ChangesCard busy={busy} refresh={(sid) => start("refresh", [sid])} /><Addresses /></>}
        {tab === "refreshes" && <><RefreshHistoryCard /><MemoryCard /></>}
        {tab === "builds" && <><BuildsCard /><ChecksCard /></>}
        {tab === "datasets" && <Datasets meta={meta} />}
        {tab === "quality" && <QualityTab />}
        {tab === "disagree" && <SureTab />}
        {tab === "storage" && <StorageCard />}
        {tab === "sources" && <SourceHealthCard start={start} busy={busy} />}
        {tab === "fetch" && <><FetchMethodsCard /><ScrapersCard /></>}
        {tab === "files" && <><InboxCard start={() => start("inbox")} busy={busy} /><ManualFilesCard /></>}
        {tab === "keys" && <KeysCard />}
      </SideTabs>
    </Grid>
  );
}
