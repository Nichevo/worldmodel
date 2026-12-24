import "./globals.css";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Metadata } from "next";
import AIHost from "@/components/AIHost";
import SourceHost from "@/components/analysis/SourceCard";
import Nav from "@/components/Nav";
import { ProblemBanner } from "@/components/Problems";
import SampleBanner from "@/components/SampleBanner";
import StorageBanner from "@/components/StorageBanner";
import PastCopyBanner from "@/components/PastCopyBanner";
import CommandPalette from "@/components/CommandPalette";
import TabTitle from "@/components/TabTitle";
import TourBar from "@/components/TourBar";
import HistoryHost from "@/components/HistoryHostLazy";
import { PlaceDialogsHost } from "@/components/whatsnew/Dialogs";
import SpeedWatch from "@/components/SpeedWatch";
import { WidthHost } from "@/components/PageWidth";
import { WIDTH_SCRIPT } from "@/lib/pagewidth";

// The title is TabTitle's: it names the open page.
export const metadata: Metadata = {
  description: "Explore, compare and map data about every country, region and bloc.",
};

const LOOK_SCRIPT = `try{var l=JSON.parse(localStorage.getItem("worldmodel-look")||"{}");var r=document.documentElement;if(l.c)r.dataset.colours=l.c;if(l.t)r.dataset.text=l.t;}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {/* Colour-blind colours and text size from the last visit, before the first paint (settings load after). */}
        <script dangerouslySetInnerHTML={{ __html: LOOK_SCRIPT }} />
        {/* Page width (Settings > Look and feel) for this page from the last visit, so it does not jump. */}
        <script dangerouslySetInnerHTML={{ __html: WIDTH_SCRIPT }} />
      </head>
      <body>
        <TabTitle />
        <Nav />
        <SampleBanner />
        <StorageBanner />
        <PastCopyBanner />
        <ProblemBanner />
        <main>{children}</main>
        <AIHost />
        <SourceHost />
        <TourBar />
        <CommandPalette />
        <HistoryHost />
        <PlaceDialogsHost />
        <SpeedWatch />
        <WidthHost />
      </body>
    </html>
  );
}
