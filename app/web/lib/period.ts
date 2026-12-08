// Periods on a chart's x axis. The API labels periods "2024", "2024-Q2", "2024-05" or
// "2024-05-17"; charts place them on one number line counted in years, so a monthly figure
// sits between the yearly ones (May 2024 is 2024 + 4/12) and yearly charts are unchanged.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A period label as a position in years: "2024" -> 2024, "2024-05" -> 2024.333. */
export function px(period: string | number): number {
  if (typeof period === "number") return period;
  const s = String(period ?? "").trim();
  let m = /^(-?\d{1,4})$/.exec(s);
  if (m) return +m[1];
  m = /^(\d{4})-Q([1-4])$/.exec(s);
  if (m) return +m[1] + (3 * +m[2] - 3) / 12;
  m = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(s);
  if (m) return +m[1] + (+m[2] - 1) / 12 + (m[3] ? (+m[3] - 1) / 366 : 0);
  return +s;
}

/** The year a period falls in. */
export function pyear(period: string | number): number {
  return Math.floor(px(period) + 1e-9);
}

/** True when the period is shorter than a year (a month, quarter, week or day). */
export function subYear(period: string): boolean {
  return /^\d{4}-/.test(String(period ?? ""));
}

/** A position on the x axis back as words: 2024 -> "2024", 2024.333 -> "May 2024". */
export function xLabel(v: number): string {
  const y = Math.floor(v + 1e-9);
  const m = Math.round((v - y) * 12);
  if (m <= 0 || m >= 12) return String(y);
  return `${MONTHS[m]} ${y}`;
}

/** Axis tick text: whole years as the year, other ticks as a month name only when the
 * tick lands on a month (zoomed in), otherwise nothing. */
export function xTick(v: number): string {
  const y = Math.floor(v + 1e-9);
  const f = (v - y) * 12;
  if (Math.abs(f) < 1e-6) return String(y);
  return Math.abs(f - Math.round(f)) < 1e-6 ? MONTHS[Math.round(f)] : "";
}

/** "2024-05" -> "May 2024", "2024-Q2" -> "Q2 2024", "2024" stays. */
export function periodWords(period: string): string {
  const s = String(period ?? "");
  let m = /^(\d{4})-Q([1-4])$/.exec(s);
  if (m) return `Q${m[2]} ${m[1]}`;
  m = /^(\d{4})-(\d{2})$/.exec(s);
  if (m) return `${MONTHS[+m[2] - 1]} ${m[1]}`;
  m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (m) return `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}`;
  return s;
}
