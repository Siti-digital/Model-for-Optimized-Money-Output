import { clsx } from "clsx";
import { Award, Scale } from "lucide-react";
import { usd } from "../lib/format";
import type { Trace } from "../lib/types";
import { planName } from "../lib/plan";
import { Badge, Card, CardTitle } from "./ui";

interface Margin {
  point: number;
  lo: number;
  hi: number;
}
interface Verdict {
  verdict: "switch" | "retain" | "no_plan_meets_target";
  winner_id: string;
  runner_up_id: string | null;
  ci_id: string;
  reason: string;
  evaluation_age: number;
  success_target: number;
  ci_success: number;
  margin_vs_runner_up: Margin | null;
  margin_vs_ci: Margin | null;
  bands: Record<string, [number, number]>;
  p10: Record<string, number>;
  ces: Record<string, number>;
  ces_gain_vs_ci: number;
  hurdle: number;
  n_survivors: number;
  n_dominated: number;
  n_tied: number;
  config: { bootstrap: number; band: number; hurdle: number; crra: number; tie_test?: string; tie_break?: string };
  scope?: "none" | "retirement_choices" | "investments" | "both";
  investments_change?: number;
  gain_split?: { total: number; from_retirement_choices: number | null; from_investments: number | null } | null;
  risk_fit?: { target_volatility: number; range: [number, number] } | null;
}

const VERDICT = {
  switch: { text: "Switch", tone: "good" as const },
  retain: { text: "Retain current portfolio", tone: "accent" as const },
  no_plan_meets_target: { text: "No plan meets the target", tone: "bad" as const },
};

const signed = (x: number) => (x >= 0 ? "+" : "−") + usd(Math.abs(x));

/** The evaluator's verdict: winner, runner-up and the current portfolio, with 90% bootstrap bands. */
export function VerdictPanel({ trace }: { trace: Trace }) {
  const v = (trace.evaluator as unknown as { verdict?: Verdict }).verdict;
  if (!v) return null;
  const name = (id: string | null) => (id ? planName(trace, id) : "–");
  const rows = [
    { id: v.winner_id, role: v.verdict === "retain" ? "Keep (winner)" : "Winner" },
    ...(v.runner_up_id ? [{ id: v.runner_up_id, role: "Runner-up" }] : []),
    ...(v.ci_id !== v.winner_id && v.ci_id !== v.runner_up_id ? [{ id: v.ci_id, role: "Current portfolio" }] : []),
  ];
  const lo = Math.min(...rows.map((r) => v.bands[r.id]?.[0] ?? v.p10[r.id] ?? 0));
  const hi = Math.max(...rows.map((r) => v.bands[r.id]?.[1] ?? v.p10[r.id] ?? 0));
  const span = Math.max(hi - lo, 1);
  const x = (val: number) => `${((val - lo) / span) * 100}%`;
  const vd =
    v.verdict === "switch" && v.scope === "retirement_choices"
      ? { text: "Change retirement choices only", tone: "good" as const }
      : VERDICT[v.verdict];
  const gs = v.gain_split;
  const showSplit = v.verdict !== "retain" && gs && gs.from_retirement_choices != null && gs.from_investments != null;
  const bandPct = Math.round(v.config.band * 100);

  return (
    <Card>
      <CardTitle
        icon={<Scale size={16} />}
        title="Verdict"
        hint={`The bars show bad-case (10th percentile) after-tax wealth at ${v.evaluation_age}, with ${bandPct}% bootstrap bands from ${v.config.bootstrap} resamples.`}
        right={<Badge tone={vd.tone}>{vd.text}</Badge>}
      />
      <p className="mb-4 text-sm leading-relaxed text-ink-200">{v.reason}</p>
      {showSplit && (
        <div className="mb-4 grid gap-2 sm:grid-cols-3">
          <div className="inset px-3 py-2">
            <div className="text-xs text-ink-400">Gain in risk-adjusted spending</div>
            <div className="num text-sm font-semibold text-ink-100">{signed(gs!.total)}/yr</div>
          </div>
          <div className="inset px-3 py-2">
            <div className="text-xs text-ink-400">From the retirement choices</div>
            <div className="num text-sm font-semibold text-ink-100">{signed(gs!.from_retirement_choices!)}/yr</div>
          </div>
          <div className="inset px-3 py-2">
            <div className="text-xs text-ink-400">
              From changing the investments{v.investments_change != null ? ` (${Math.round(v.investments_change * 100)}% traded)` : ""}
            </div>
            <div className="num text-sm font-semibold text-ink-100">{signed(gs!.from_investments!)}/yr</div>
          </div>
        </div>
      )}
      {v.risk_fit && v.verdict !== "retain" && (
        <p className="mb-4 text-xs leading-relaxed text-ink-400">
          This client's risk-adjusted spending peaks at {(v.risk_fit.target_volatility * 100).toFixed(1)}% volatility on the efficient frontier
          (range offered {(v.risk_fit.range[0] * 100).toFixed(1)}–{(v.risk_fit.range[1] * 100).toFixed(1)}%). Among statistically tied plans, the one
          closest to that level is chosen, so extra risk is taken only where it pays this client.
        </p>
      )}

      <div className="space-y-3">
        {rows.map((r, i) => {
          const b = v.bands[r.id];
          const p = v.p10[r.id];
          return (
            <div key={r.id} className="grid grid-cols-1 gap-2 @xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] @xl:items-center">
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-xs">
                  {i === 0 && <Award size={13} className="text-best" />}
                  <span className={clsx("font-medium", i === 0 ? "text-best" : "text-ink-300")}>{r.role}</span>
                  <span className="num text-ink-500">{r.id}</span>
                </div>
                <div className="truncate text-[12px] text-ink-400" title={name(r.id)}>
                  {name(r.id)}
                </div>
              </div>
              <div>
                <div className="relative h-5 rounded bg-ink-850">
                  {b && (
                    <div
                      className={clsx("absolute top-1.5 h-2 rounded", i === 0 ? "bg-best/50" : "bg-ink-500/50")}
                      style={{ left: x(b[0]), width: `calc(${x(b[1])} - ${x(b[0])})` }}
                    />
                  )}
                  {p !== undefined && (
                    <div className={clsx("absolute top-0.5 h-4 w-0.5", i === 0 ? "bg-best" : "bg-ink-200")} style={{ left: x(p) }} />
                  )}
                </div>
                <div className="num mt-0.5 flex justify-between text-[11px] text-ink-500">
                  <span>{b ? usd(b[0]) : ""}</span>
                  <span className="text-ink-300">{p !== undefined ? usd(p) : ""}</span>
                  <span>{b ? usd(b[1]) : ""}</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-2 text-xs sm:grid-cols-3">
        {v.margin_vs_runner_up && (
          <div className="rounded-lg border border-line/[0.06] bg-ink-850 px-3 py-2">
            <div className="text-[11px] text-ink-500">Winner vs runner-up</div>
            <div className="num text-ink-100">{signed(v.margin_vs_runner_up.point)}</div>
            <div className="num text-[11px] text-ink-500">
              {bandPct}% band {signed(v.margin_vs_runner_up.lo)} to {signed(v.margin_vs_runner_up.hi)}
            </div>
          </div>
        )}
        {v.margin_vs_ci && (
          <div className="rounded-lg border border-line/[0.06] bg-ink-850 px-3 py-2">
            <div className="text-[11px] text-ink-500">Winner vs current</div>
            <div className="num text-ink-100">{signed(v.margin_vs_ci.point)}</div>
            <div className="num text-[11px] text-ink-500">
              {bandPct}% band {signed(v.margin_vs_ci.lo)} to {signed(v.margin_vs_ci.hi)}
            </div>
          </div>
        )}
        <div className="rounded-lg border border-line/[0.06] bg-ink-850 px-3 py-2">
          <div className="text-[11px] text-ink-500">Certainty-equivalent spending</div>
          <div className="num text-ink-100">{signed(v.ces_gain_vs_ci)}/yr vs current</div>
          <div className="num text-[11px] text-ink-500">retain unless &gt; {Math.round(v.hurdle * 100)}% of current</div>
        </div>
      </div>
      <p className="mt-3 text-[11px] text-ink-500">
        {v.n_survivors} plans pass the filter (success to {v.evaluation_age} ≥ {Math.round(v.success_target * 100)}%, and not
        significantly less safe than the current {Math.round(v.ci_success * 1000) / 10}%) · {v.n_dominated} dominated · {v.n_tied}{" "}
        statistically tied with the leader{v.config.tie_test === "paired" ? " (paired test)" : " (bands overlap)"};{" "}
        {v.config.tie_break === "switching_cost" ? "ties go to the lowest switching cost." : "the leader wins ties."}
      </p>
    </Card>
  );
}
