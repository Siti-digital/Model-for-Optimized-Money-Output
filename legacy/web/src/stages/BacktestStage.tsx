import { clsx } from "clsx";
import { AlertTriangle, History, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Badge, Card, CardTitle, StageHeader, Stat } from "../components/ui";
import { pct, signed, usd } from "../lib/format";
import type { Backtest, Trace } from "../lib/types";

const ORDER = ["1y", "3y", "5y", "10y", "since_2018_formation"];
const NAME: Record<string, string> = { since_2018_formation: "Since 2018 (CI formed from data to 2017)" };

export function BacktestStage({ trace }: { trace: Trace }) {
  const keys = Object.keys(trace.backtest ?? {});
  const [which, setWhich] = useState(keys.includes("proposed") ? "proposed" : keys[0]);
  if (!trace.backtest || keys.length === 0) {
    return (
      <div>
        <StageHeader step={6} title="Historical back-test">
          Same historical periods for the current and proposed portfolio, net of fees, taxes and switching costs.
        </StageHeader>
        <Card><p className="text-sm text-ink-300">Turn on <b>Full analysis</b> and run again to back-test.</p></Card>
      </div>
    );
  }
  const bt: Backtest = trace.backtest[which];
  const windows = ORDER.filter((k) => bt.windows?.[k]);
  return (
    <div>
      <StageHeader step={6} title="Historical back-test">
        The current holdings, a normal firm's mean-variance portfolio (built only from data before each start date) and the
        proposed portfolio, on actual monthly returns of each product's market proxy. Costs to switch are paid on day one.
      </StageHeader>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {keys.map((k) => (
          <button key={k} onClick={() => setWhich(k)}
                  className={clsx("rounded-lg border px-3 py-1.5 text-xs transition",
                    which === k ? "border-eq/60 bg-eq/10 text-ink-100" : "border-white/10 text-ink-300 hover:border-white/25")}>
            {k === "best" ? "Recommended plan" : "Client's proposal"}
          </button>
        ))}
      </div>

      <div className="mb-5 flex items-start gap-2 rounded-xl border border-ci/25 bg-ci/[0.06] px-4 py-3 text-xs leading-relaxed text-ci">
        <ShieldAlert size={14} className="mt-0.5 shrink-0" />
        <span>{bt.guardrail} {bt.data_window && <>Data coverage {bt.data_window[0]} to {bt.data_window[1]}.</>}</span>
      </div>

      {bt.error ? (
        <Card><p className="flex items-center gap-2 text-sm text-bad"><AlertTriangle size={14} /> {bt.error}</p></Card>
      ) : (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-4">
            <Stat label="Switching cost" value={usd(bt.transition_cost.total)} sub={`${pct(bt.transition_cost.fraction_of_portfolio, 1)} of the portfolio tested`} />
            <Stat label="Exit / surrender" value={usd(bt.transition_cost.exit)} />
            <Stat label="Tax on gains sold" value={usd(bt.transition_cost.tax)} />
            <Stat label="Trading costs" value={usd(bt.transition_cost.transaction)} />
          </div>
          <Card className="mb-5">
            <CardTitle icon={<History size={15} />} title="Results by test period"
                       hint="Annualised return, volatility and worst fall net of every cost; break-even = months for the proposal to recover its switching cost." />
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="label text-left">
                    <th className="py-2 pr-3">Period</th><th className="pr-3">Strategy</th>
                    <th className="pr-3 text-right">Annualised</th><th className="pr-3 text-right">Cumulative</th>
                    <th className="pr-3 text-right">Volatility</th><th className="pr-3 text-right">Max drawdown</th>
                    <th className="pr-3 text-right">Sharpe ± SE</th><th className="pr-3 text-right">Ending value</th>
                    <th className="text-right">Break-even</th>
                  </tr>
                </thead>
                <tbody>
                  {windows.map((wk) => {
                    const w = bt.windows[wk];
                    if (w.skipped) return (
                      <tr key={wk} className="border-t border-white/[0.04] text-ink-400"><td className="py-2">{NAME[wk] ?? wk}</td><td colSpan={8}>{w.skipped}</td></tr>
                    );
                    return Object.entries(w.strategies).map(([name, s], i) => (
                      <tr key={wk + name} className={clsx("border-t border-white/[0.04]", name.startsWith("PI") && "text-ink-100", !name.startsWith("PI") && "text-ink-300")}>
                        <td className="py-2 pr-3 align-top text-ink-200">{i === 0 && <>{NAME[wk] ?? wk}<div className="num text-[10px] text-ink-500">{w.test_period[0]} – {w.test_period[1]}</div></>}</td>
                        <td className="pr-3">{name}</td>
                        <td className="num pr-3 text-right">{pct(s.annualised_return, 1)}</td>
                        <td className="num pr-3 text-right">{signed(s.cumulative_return, (x) => pct(x, 1))}</td>
                        <td className="num pr-3 text-right">{pct(s.volatility, 1)}</td>
                        <td className="num pr-3 text-right text-bad">{pct(s.max_drawdown, 1)}</td>
                        <td className="num pr-3 text-right">{s.sharpe.sharpe.toFixed(2)} ± {s.sharpe.std_error.toFixed(2)}</td>
                        <td className="num pr-3 text-right">{usd(s.ending_value)}</td>
                        <td className="num text-right">{name.startsWith("PI") ? (w.breakeven_months === null ? "not reached" : `${w.breakeven_months} mo`) : ""}</td>
                      </tr>
                    ));
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle title="Data coverage" hint="Which market series stands in for each product." />
          <ul className="space-y-1 text-xs">
            {Object.entries(bt.coverage).map(([p, c]) => (
              <li key={p} className="flex items-center justify-between gap-3">
                <span className="text-ink-200">{p}</span>
                <span className="num text-ink-400">
                  {c.excluded ? <Badge tone="bad">no history</Badge> : typeof c.proxy === "string" ? c.proxy : Object.keys(c.proxy ?? {}).join(" + ")}
                  {c.first && ` · ${c.first} – ${c.last}`}
                </span>
              </li>
            ))}
          </ul>
          {bt.held_aside?.note && <p className="mt-3 text-[11px] text-ci">{Object.keys(bt.held_aside.weights).join(", ")}: {bt.held_aside.note}</p>}
        </Card>
        <Card>
          <CardTitle title="Method and assumptions" />
          <p className="text-xs leading-relaxed text-ink-300">{bt.methodology}</p>
          {bt.assumptions_used && bt.assumptions_used.length > 0 && (
            <p className="mt-2 text-[11px] text-ink-400">Assumptions used: {bt.assumptions_used.join(", ")}</p>
          )}
        </Card>
      </div>
    </div>
  );
}
