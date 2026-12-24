"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import Grid from "@/components/Grid";
import ResultTable from "@/components/query/ResultTable";
import { fileName, saveText } from "@/lib/download";
import { decodeSpec, queryApi, queryHref, type Result } from "@/lib/query";

// A query's rows on a page of their own: every shown row, a filter box on each column, CSV of all.
function FullTable() {
  const params = useSearchParams();
  const spec = decodeSpec(params.get("q"));
  const text = params.get("t") || "";
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!spec) return;
    queryApi.run(spec, text, false).then(setResult).catch((e) => setError(String(e.message || e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);
  if (!spec) return <Grid><h1>Query table</h1><p>No query here. <Link href="/query">Start one on the Query page</Link>.</p></Grid>;
  return (
    <Grid>
      <div className="title-row">
        <h1>{result?.title || "Query table"}</h1>
        <div className="chips-row">
          <Link href={queryHref(spec, text)}>Back to the query</Link>
          <button onClick={async () => saveText(await queryApi.csv(spec), fileName("query", result?.title || "results") + ".csv")}>CSV of every row</button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {!result && !error && <p className="ink-3">Running…</p>}
      {result && (
        <div className="card">
          <p className="small ink-2">{result.total.toLocaleString()} {result.what.many}
            {result.shown < result.total && ` (the first ${result.shown.toLocaleString()} here; the CSV has them all)`}.
            {" "}Filter boxes take words, or a test like &gt; 100 or &lt;= 5m.</p>
          <ResultTable result={result} max={5000} filters />
          {result.sources.length > 0 && <p className="caption">Sources: {result.sources.join("; ")}</p>}
        </div>
      )}
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="ink-3">Loading…</p>}><FullTable /></Suspense>;
}
