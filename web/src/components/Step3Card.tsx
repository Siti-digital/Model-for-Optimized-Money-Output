import { Gauge, Route, Shuffle, TrendingDown } from "lucide-react";
import { pct } from "../lib/format";
import type { Trace } from "../lib/types";
import { Badge, Card, CardTitle } from "./ui";

/* Step 3's robustness work, read from trace.optimizer.frontier (src/candidates.py build_candidates info):
   B the resampled frontier, C the stability test, A the transition-aware mixes. */

interface StabSide {
  mean_turnover: number;
  worst_turnover: number;
  holdings_per_mix?: number;
  largest_weight?: number;
  positions_at_cap_per_mix?: number;
}
interface Step3Info {
  method?: "plain" | "resampled";
  robust?: { n_draws: number; noise?: { median_sd_of_mu: number; max_sd_of_mu: number; source: string } } | null;
  stability?: { plain: StabSide; resampled: StabSide; improvement: number | null; n_perturbations: number; metric: string };
  transition?: {
    error?: string;
    cheapest_compliant_cost?: Record<string, number | null>;
    surrogate_max_rel_error?: number;
    rows?: { budget: number; extra_budget: number | null; weights: Record<string, number> | null; note?: string }[];
  };
}
interface RecStability {
  n_perturbations?: number;
  winner_stays_best?: number;
  winner_beats_current?: number;
  winner_mean_rank?: number | null;
  winner_fails_target?: number;
  plans_compared?: string[];
  skipped?: string;
  error?: string;
}
interface TRow {
  id: string;
  type: string;
  label?: string;
  target_volatility?: number;
  glide?: { from: string; to: string; years: number; end_expected_return: number; end_volatility: number };
  expected_return: number | null;
  volatility: number | null;
  extra_budget?: number | null;
  exact_cost?: number;
  turnover?: number;
  duplicate_of?: string;
  note?: string;
}

const usd = (x: number) => `$${Math.round(x).toLocaleString("en-US")}`;

export function Step3Card({ trace }: { trace: Trace }) {
  const opt = trace.optimizer as unknown as { frontier?: Step3Info; candidates_table?: TRow[] };
  const f = opt.frontier;
  if (!f) return null;
  const tRows = (opt.candidates_table ?? []).filter((r) => r.type === "transition");
  const target = (opt.candidates_table ?? []).find((r) => r.type === "frontier" && tRows.some((t) => t.duplicate_of === r.id));
  const floors = Object.values(f.transition?.cheapest_compliant_cost ?? {}).filter((x): x is number => x != null);
  const floor = floors.length ? Math.min(...floors) : null;
  const st = f.stability;
  const gRows = (opt.candidates_table ?? []).filter((r) => r.type === "glide");
  const rs = (trace.evaluator as unknown as { recommendation_stability?: RecStability }).recommendation_stability;

  return (
    <Card>
      <CardTitle
        icon={<Shuffle size={16} />}
        title="How the mixes were made robust"
        hint="Forecasts are estimates. These checks keep the mixes from chasing small forecast differences, and price the move from today's holdings."
        right={<Badge tone={f.method === "resampled" ? "good" : "muted"}>{f.method === "resampled" ? "resampled frontier" : "plain frontier"}</Badge>}
      />

      <div className="grid gap-4 @2xl:grid-cols-2">
        <div className="min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
          <div className="label mb-2 flex items-center gap-1.5">
            <Shuffle size={12} /> Averaged over forecast uncertainty
          </div>
          {f.method === "resampled" && f.robust ? (
            <p className="text-xs leading-relaxed text-ink-300">
              Each frontier mix is the average of {f.robust.n_draws} mixes, one per set of forecasts drawn from how much the 11 firms disagree
              {f.robust.noise ? ` (typical spread ±${pct(f.robust.noise.median_sd_of_mu, 1)} a year, up to ±${pct(f.robust.noise.max_sd_of_mu, 1)})` : ""}
              , then put back inside every policy rule. A plain optimizer picks whatever looks slightly best on one forecast; the average
              keeps what wins across many.
            </p>
          ) : (
            <p className="text-xs leading-relaxed text-ink-300">
              Plain frontier: one forecast, one optimum per risk level. Turn on resampling to average over the firms' disagreement.
            </p>
          )}
        </div>

        <div className="min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
          <div className="label mb-2 flex items-center gap-1.5">
            <Gauge size={12} /> Stability test
          </div>
          {st ? (
            <>
              <p className="mb-3 text-xs leading-relaxed text-ink-300">
                Share of the portfolio that changes when the forecasts move within the firms' disagreement ({st.n_perturbations} tries).
                Lower is more stable.
              </p>
              {(["plain", "resampled"] as const).map((k) => (
                <div key={k} className="mb-2">
                  <div className="num mb-1 flex justify-between text-[11px] text-ink-300">
                    <span>{k === "plain" ? "Plain frontier" : "Resampled frontier"}</span>
                    <span>
                      {pct(st[k].mean_turnover, 0)} average · {pct(st[k].worst_turnover, 0)} worst
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-line/[0.05]">
                    <div
                      className={`h-2 rounded-full ${k === "plain" ? "bg-ci/70" : "bg-best/70"}`}
                      style={{ width: `${Math.min(100, st[k].mean_turnover * 100)}%` }}
                    />
                  </div>
                  {st[k].positions_at_cap_per_mix != null && (
                    <div className="num mt-1 text-[11px] text-ink-500">
                      {st[k].holdings_per_mix?.toFixed(1)} holdings per mix · {st[k].positions_at_cap_per_mix?.toFixed(1)} at a policy cap · largest{" "}
                      {pct(st[k].largest_weight ?? 0, 0)}
                    </div>
                  )}
                </div>
              ))}
              {st.improvement != null && (
                <div className="mt-2 text-xs text-best">Resampling makes the mixes {pct(st.improvement, 0)} more stable.</div>
              )}
            </>
          ) : (
            <p className="text-xs leading-relaxed text-ink-400">
              Not run for this plan (it takes about a minute). Run it with the stability option, or from the command line with
              <span className="num"> --stability</span>.
            </p>
          )}
        </div>
      </div>

      <div className="mt-4 min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
        <div className="label mb-2 flex items-center gap-1.5">
          <Route size={12} /> Transition-aware mixes: how much moving is worth paying for
        </div>
        {f.transition?.error ? (
          <p className="text-xs text-bad">Could not build them: {f.transition.error}</p>
        ) : tRows.length === 0 ? (
          <p className="text-xs text-ink-400">Switched off for this plan.</p>
        ) : (
          <>
            <p className="mb-3 text-xs leading-relaxed text-ink-300">
              At three risk levels, the mix closest to the frontier mix at that risk
              {target ? ` (for example ${target.label ?? target.id})` : ""} that can be reached from today's holdings for each budget of
              tax and surrender charges. Holdings that would cost something to move stay where they are.
              {floor != null && ` The cheapest move that meets every policy rule costs ${usd(floor)}; budgets are extra spend on top of that.`}
              {f.transition?.surrogate_max_rel_error != null &&
                ` The quick cost model agrees with the exact lot-level tax calculation within ${pct(f.transition.surrogate_max_rel_error, 1)}.`}
            </p>
            <div className="overflow-x-auto">
              <table className="num w-full text-[11.5px]">
                <thead>
                  <tr className="text-left text-ink-500">
                    <th className="py-1 pr-3 font-medium">Mix</th>
                    <th className="py-1 pr-3 font-medium">Risk</th>
                    <th className="py-1 pr-3 font-medium">Extra spend</th>
                    <th className="py-1 pr-3 font-medium">Tax + exit (exact)</th>
                    <th className="py-1 pr-3 font-medium">Portfolio traded</th>
                    <th className="py-1 pr-3 font-medium">Return (net)</th>
                    <th className="py-1 font-medium">Distance to target</th>
                  </tr>
                </thead>
                <tbody>
                  {tRows.map((r) => {
                    const te = r.note?.match(/tracking error ([\d.]+%)/)?.[1];
                    return (
                      <tr key={r.id} className="border-t border-line/[0.05] text-ink-200">
                        <td className="py-1.5 pr-3 font-semibold">{r.id}</td>
                        <td className="py-1.5 pr-3">{r.volatility != null ? pct(r.volatility, 1) : "-"}</td>
                        <td className="py-1.5 pr-3">{r.extra_budget != null ? `+${pct(r.extra_budget, 2)}` : "-"}</td>
                        <td className="py-1.5 pr-3">{r.exact_cost != null ? usd(r.exact_cost) : "-"}</td>
                        <td className="py-1.5 pr-3">{r.turnover != null ? pct(r.turnover, 0) : "-"}</td>
                        <td className="py-1.5 pr-3">{r.expected_return != null ? pct(r.expected_return, 2) : "-"}</td>
                        <td className="py-1.5">
                          {te ?? "-"}
                          {r.duplicate_of && <span className="ml-2 text-best">= {r.duplicate_of}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-[11px] text-ink-500">
              Rows marked "=" are identical to that mix: spending more buys nothing, so they are simulated once.
            </p>
          </>
        )}
      </div>

      <div className="mt-4 grid gap-4 @2xl:grid-cols-2">
        <div className="min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
          <div className="label mb-2 flex items-center gap-1.5">
            <TrendingDown size={12} /> Glide paths
          </div>
          {gRows.length === 0 ? (
            <p className="text-xs text-ink-400">Switched off for this plan.</p>
          ) : (
            <ul className="space-y-2 text-xs text-ink-300">
              {gRows.map((g) => (
                <li key={g.id}>
                  <span className="font-semibold text-ink-100">{g.id}</span> starts as {g.glide?.from} (volatility{" "}
                  {g.volatility != null ? pct(g.volatility, 1) : "-"}) and moves in a straight line to {g.glide?.to} (volatility{" "}
                  {g.glide ? pct(g.glide.end_volatility, 1) : "-"}) over {g.glide?.years} years, then stays: more growth while there is time,
                  less risk when withdrawals start.
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
          <div className="label mb-2 flex items-center gap-1.5">
            <Gauge size={12} /> Does the recommendation survive forecast error?
          </div>
          {!rs || rs.error ? (
            <p className="text-xs text-ink-400">{rs?.error ? `Not available: ${rs.error}` : "Not available for this plan."}</p>
          ) : rs.skipped ? (
            <p className="text-xs text-ink-400">Not needed: {rs.skipped}.</p>
          ) : (
            <>
              <p className="mb-2 text-xs leading-relaxed text-ink-300">
                The recommended plan, the runner-up, the current portfolio and the next best plans were re-simulated under{" "}
                {rs.n_perturbations} other sets of forecasts drawn from the firms' disagreement, on the same market paths.
              </p>
              <div className="num grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg bg-line/[0.03] p-2">
                  <div className="text-base text-ink-100">{pct(rs.winner_beats_current ?? 0, 0)}</div>
                  <div className="text-[11px] text-ink-400">still beats the current portfolio</div>
                </div>
                <div className="rounded-lg bg-line/[0.03] p-2">
                  <div className="text-base text-ink-100">{pct(rs.winner_stays_best ?? 0, 0)}</div>
                  <div className="text-[11px] text-ink-400">still the single best plan</div>
                </div>
                <div className="rounded-lg bg-line/[0.03] p-2">
                  <div className="text-base text-ink-100">{rs.winner_mean_rank != null ? rs.winner_mean_rank.toFixed(1) : "-"}</div>
                  <div className="text-[11px] text-ink-400">average rank of {rs.plans_compared?.length ?? "?"}</div>
                </div>
              </div>
              <p className="mt-2 text-[11px] text-ink-500">
                The decision to switch is robust when the first number is high; many plans are statistically tied, so which one
                ranks first can change.
              </p>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}
