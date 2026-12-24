"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import CountryChoice from "@/components/CountryChoice";
import { useKeys } from "@/components/PageLook";

// Climate, Transport, Pollution and Tourism are about the world; one country's figures are on its own page, on the card
// named here. This box, at the end of the page's title row, takes you there. (Each of these pages once had a "One country"
// view with the same card, so an old address with ?tab=country goes there too.)
export default function OneCountry({ about, section, card }: { about: string; section: string; card: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const home = useKeys().split(",")[0] || "NZL";
  const old = params.get("tab") === "country" ? params.get("country") || home : null;
  const href = (id: string) => `/entity/${id}?tab=${section}#card-${card}`;
  useEffect(() => { if (old) router.replace(href(old)); }, [old]); // eslint-disable-line react-hooks/exhaustive-deps
  return <><span className="spacer" /><span className="small" title={`Open a country's own page at its ${about} card`}>
    <CountryChoice value="" label={`One country's ${about}`} placeholder="Type or pick" onChange={(id) => router.push(href(id))} /></span></>;
}
