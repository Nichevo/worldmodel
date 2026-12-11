"use client";

// "How to read the scores": every score the Predictions and Forecasts pages show, in plain words, each with a
// worked example. One box, folded by default, used on Track record, Look back, Coming up and Forecast health,
// so the same words explain the same number everywhere. TIPS are the one-line versions for hover text.

export const TIPS = {
  simple: "The simple guess a forecast has to beat: same as last time, the usual for the time of year, or how often it happens (the base rate). A forecast that can't beat it adds nothing.",
  skill: "How much smaller its typical miss is than the simple guess's. 20% better: it misses by a fifth less. 0%: no better, so you might as well use the simple guess. Below 0: worse.",
  miss: "Typical miss: on average, how far the forecast was from what came, in the figure's own units.",
  range: "Inside the 80% range: how often what came fell inside the likely range. About 80% is right. Much less means the ranges were too narrow (too sure); much more, too wide.",
  brier: "Brier score, for chances: the gap between the chance said and what happened (1 if it did, 0 if not), squared and averaged. 0 is perfect; always saying 50% scores 0.25.",
  brierSkill: "Brier skill: how much smaller its Brier score is than the base rate's (or a coin toss's, for people and crowd sites).",
  calibration: "Calibration: of the times it said about 30%, did it happen about 30% of the time? Dots above the line: things happened more often than it said; below: less often.",
  grade: "The grade is about the forecaster's past forecasts, not this one: Good track record (10% or more better than the simple guess over 20 or more checked), Mixed (better, by less), Short record (under 20 checked), Poor (no better).",
  backtest: "Back-test: the forecast made again from the past, using only the figures there were then, and checked against what came. Running record: forecasts actually saved at the time, checked as figures come in.",
  team: "Team call: one best guess from the voices that answer the same question, using only those with a good record so far, each weighted by it.",
  surprise: "Surprise: how far off a call was for how sure it was. A 90% call that didn't happen scores 3.2; a 55% one 1.2; a number at the edge of its range 1.",
  held: "Held: a forecast the guard checks stopped before it was kept, such as a figure 10 times its latest (a units slip) or one made from stale figures.",
  corrected: "Corrected: the model's chances run too sure (or not sure enough) on its own back-test, so they are adjusted the way that would have helped. Chances are always kept between 2% and 98% until a correction is learned.",
};

const ROWS: [string, string, string][] = [
  ["The simple guess", TIPS.simple, "NZ's population next year: \"last value carries on\" says 5.3 million. A forecast of 5.36 million is only worth something if, over many years, it lands nearer than that."],
  ["Skill (better or worse)", TIPS.skill, "The app's forecast missed GDP growth by 1.2 points on average; \"last value carries on\" missed by 1.5. Skill: 1 − 1.2/1.5 = 20% better."],
  ["Typical miss", TIPS.miss, "Said 2.4% inflation, it came in at 3.0%: a miss of 0.6 points. The typical miss is the average of all of them."],
  ["Inside the 80% range", TIPS.range, "Of 100 forecasts with a range, 79 landed inside: about right. 55 inside means its ranges were drawn too narrow."],
  ["Brier score (chances)", TIPS.brier, "Said 80% and it happened: (0.8 − 1)² = 0.04. Said 80% and it didn't: (0.8 − 0)² = 0.64. Lower is better; 0.25 is a coin toss."],
  ["Brier skill", TIPS.brierSkill, "Recessions start in about 1 month in 15. Always saying 7% scores 0.062. A model scoring 0.050 is 19% better than that base rate."],
  ["Calibration", TIPS.calibration, "Of the 40 times it said 20–30%, 11 happened (28%): well calibrated. If 20 had happened (50%), its 25% calls were too low."],
  ["Grades", TIPS.grade, "Good track record means its past forecasts beat the simple guess by 10% or more over at least 20 checked. It does not mean this forecast will be right."],
  ["Back-test and running record", TIPS.backtest, "Back-tests can flatter a model if the method is picked on the same years it is scored on, so here the method is picked on the older half of the years and scored only on the newer half."],
  ["Team call", TIPS.team, "The app says 2.1% growth, the IMF 2.5%, the OECD 1.6%. The app and IMF have good records (skill 20% and 10%); the OECD's is no better than the simple guess, so it is left out: (2×2.1 + 1×2.5)/3 = 2.23%."],
  ["Surprise", TIPS.surprise, "Look back puts the most surprising misses first: a confident wrong call teaches more than a coin-toss one."],
  ["Held by the guard checks", TIPS.held, "A GDP forecast 1,000 times last year's figure is held, not kept, so a slip in the figures can't sink a model's grade."],
  ["Corrected chances", TIPS.corrected, "On its back-test, when the coup model said 30% it happened 18% of the time, so its chances are pulled in a little (the correction is used only if it helped the newer years)."],
];

export default function ScoreHelp({ open = false, only }: { open?: boolean; only?: string[] }) {
  const rows = only ? ROWS.filter((r) => only.includes(r[0])) : ROWS;
  return (
    <details className="card score-help" open={open} id="how-to-read">
      <summary><b>How to read these scores</b> <span className="muted small">what each number means, with an example</span></summary>
      <dl>
        {rows.map(([name, what, eg]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{what}<div className="small muted">For example: {eg}</div></dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
