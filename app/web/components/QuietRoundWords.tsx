// One line for a big background round (farming regions, projects being built): when it last ran, and when the next
// one may start. These rounds wait for quiet hours (Settings > How the web app runs) so the pages stay quick; on a
// PC that is off at night they run at the first quiet moment once a day has passed since the last one.
import type { QuietRound } from "@/lib/watches";

const hour = (h: number) => (h === 0 ? "midnight" : h === 12 ? "noon" : h < 12 ? `${h} am` : `${h - 12} pm`);

function ago(iso: string): string {
  const mins = (Date.now() - new Date(iso).getTime()) / 60000;
  if (mins < 90) return `${Math.max(1, Math.round(mins))} minutes ago`;
  if (mins < 48 * 60) return `${Math.round(mins / 60)} hours ago`;
  return `${Math.round(mins / 1440)} days ago`;
}

export default function QuietRoundWords({ r, what = "Rounds" }: { r?: QuietRound; what?: string }) {
  if (!r) return null;
  const when = r.quiet_on
    ? `${what} run in quiet hours (${hour(r.quiet_from)} to ${hour(r.quiet_to)}), or, if the app is not open then, at the first moment nobody is using it once ${r.cap_hours} hours have passed since the last one.`
    : `${what} run whenever nobody is using the app.`;
  return <>
    {when} {r.last ? `Last started ${ago(r.last)}.` : "None has run yet."}{r.waiting ? " Waiting for its turn now." : ""}{" "}
  </>;
}
