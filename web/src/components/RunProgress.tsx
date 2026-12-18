import { clsx } from "clsx";
import { Check, Cpu, Loader2 } from "lucide-react";

/* Live progress of an analysis (start-then-poll): queue, stage list, plans simulated, elapsed time, machine load. */

export interface RunStatus {
  status: string;
  elapsed?: number;
  queued_ahead?: number;
  progress?: { stage: string; label: string; step: number; of: number; done?: number; total?: number } | null;
  machine?: { load: number | null; cores: number | null; busy: boolean };
}

const STAGES: [string, string][] = [
  ["profile", "Client profile and risk limits"],
  ["candidates", "Candidate portfolios"],
  ["plans", "Mixes × retirement choices"],
  ["costs", "Switching cost, lot by lot"],
  ["simulate", "Simulating every plan"],
  ["evaluate", "Ranking the plans"],
  ["confirm", "Re-check on fresh futures"],
  ["stability", "Other forecasts"],
  ["risk", "Risk and sustainable spending"],
  ["validation", "Market models, sensitivity, crises"],
  ["stress", "2008 stress test"],
  ["ledger", "Holding-by-holding transition"],
  ["backtest", "Back-test on real history"],
  ["report", "Recommendation and client report"],
];

// typical share of a run per stage (seconds measured on the reference couple)
const WEIGHTS = [0, 30, 1, 2, 20, 3, 2, 4, 1, 30, 1, 1, 1, 1];
const TOTAL_W = WEIGHTS.reduce((a, b) => a + b, 0);

const fmt = (s: number) => (s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, "0")}s`);

/** Share of the run done (0-99), weighting each stage by its typical share of a run's time (measured). */
export function runPct(s: RunStatus | null): number {
  const p = s?.progress;
  const cur = p ? STAGES.findIndex(([k]) => k === p.stage) : -1;
  const before = WEIGHTS.slice(0, Math.max(cur, 0)).reduce((a, b) => a + b, 0);
  const within = p?.stage === "simulate" && p.total ? ((p.done ?? 0) / p.total) * WEIGHTS[cur] : 0;
  return p && cur >= 0 ? Math.min(99, Math.round(((before + within) / TOTAL_W) * 100)) : 0;
}

export function RunProgress({ s, sentAt, nPaths }: { s: RunStatus | null; sentAt: number; nPaths?: number }) {
  const elapsed = s?.elapsed ?? (Date.now() - sentAt) / 1000;
  const p = s?.progress;
  const cur = p ? STAGES.findIndex(([k]) => k === p.stage) : -1;
  const pct = runPct(s);
  const queued = !s || s.status === "queued";
  return (
    <div className="card mb-5 p-4 sm:p-5" role="status" aria-live="polite">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[15px] font-semibold text-ink-100">
          <Loader2 size={16} className="animate-spin text-accent" />
          {queued
            ? s?.queued_ahead
              ? `Waiting: ${s.queued_ahead} analysis ahead of yours`
              : "Sending the analysis to the engine…"
            : p
              ? `Step ${p.step} of ${p.of}: ${p.label}`
              : "Starting…"}
        </div>
        <div className="num text-[13px] text-ink-400">
          {fmt(elapsed)} elapsed{p ? ` · ${pct}%` : ""}
        </div>
      </div>
      <p className="mb-3 text-[13px] text-ink-400">
        The engine is building and testing every plan{nPaths ? ` on ${nPaths.toLocaleString()} simulated futures` : ""}. A full analysis usually takes 1.5 to 4
        minutes; you can keep browsing the client profile meanwhile.
      </p>
      <div className="mb-4 h-2 rounded-full bg-ink-700">
        <div className="h-2 rounded-full bg-accent transition-all duration-700" style={{ width: `${Math.max(2, pct)}%` }} />
      </div>
      {p?.stage === "simulate" && p.total ? (
        <p className="num mb-3 text-xs text-ink-300">
          {(p.done ?? 0).toLocaleString()} of {p.total.toLocaleString()} plans simulated
        </p>
      ) : null}
      <ol className="grid gap-x-6 gap-y-1.5 text-[12.5px] sm:grid-cols-2 @4xl:grid-cols-3">
        {STAGES.map(([k, label], i) => (
          <li key={k} className={clsx("flex items-center gap-2", i < cur ? "text-ink-400" : i === cur ? "font-medium text-ink-100" : "text-ink-500")}>
            {i < cur ? <Check size={12} className="text-best" /> : i === cur ? <Loader2 size={12} className="animate-spin text-accent" /> : <span className="inline-block h-3 w-3 rounded-full border border-line/20" />}
            {label}
          </li>
        ))}
      </ol>
      {s?.machine?.busy && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-ci">
          <Cpu size={12} /> The engine machine is busy with other work (load {s.machine.load?.toFixed(0)} on {s.machine.cores} cores), so
          this run will take longer than the usual minute and a half.
        </p>
      )}
    </div>
  );
}
