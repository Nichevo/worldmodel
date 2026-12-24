import { newCount, whenText } from "@/lib/bigevents";

type Got = Awaited<ReturnType<typeof newCount>>;
const SEEN_KEY = "worldmodel.bigevents.notified";

// One notice per event, ever (kept in this browser); asks for permission the first time.
export function notifyNew(got: Got) {
  if (typeof window === "undefined" || !("Notification" in window)) return;
  const kept = localStorage.getItem(SEEN_KEY);
  if (kept == null) { // the first time: the events already open (the back-fill) are not news
    localStorage.setItem(SEEN_KEY, JSON.stringify(got.events.map((e) => e.id)));
    if (Notification.permission === "default") Notification.requestPermission().catch(() => undefined);
    return;
  }
  let seen: string[] = [];
  try { seen = JSON.parse(kept); } catch { seen = []; }
  const fresh = got.events.filter((e) => !seen.includes(e.id));
  if (!fresh.length) return;
  const show = () => {
    for (const e of fresh.slice(0, 3)) new Notification(`New event: ${e.name}`, { body: `${e.kind_name} · ${whenText(e.time).ago}`, tag: e.id });
    localStorage.setItem(SEEN_KEY, JSON.stringify([...seen, ...fresh.map((e) => e.id)].slice(-200)));
  };
  if (Notification.permission === "granted") show();
  else if (Notification.permission === "default") Notification.requestPermission().then((p) => p === "granted" && show());
}
