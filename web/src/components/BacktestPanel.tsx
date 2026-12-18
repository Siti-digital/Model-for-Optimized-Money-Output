import { clsx } from "clsx";
import { CalendarRange, Database, History, Layers, Repeat, Scale } from "lucide-react";
import { useMemo, useState } from "react";
import { pct, signed, usd } from "../lib/format";
import { Pager, usePaged } from "./Pager";
import { Badge, Callout, Card, CardTitle, EmptyState, Segmented, Stat } from "./ui";

/* The back-test on real market history (src/backtest): every mix the engine considered, run month by month over the
   funds' actual returns after fund fees, the advisory fee, the one-time switching cost and tax on the taxable share,
   rebalanced on the configured schedule. Today's portfolio is the benchmark. */

type Num = number | null | undefined;
interface FullMetrics {
  cumulative_return?: Num;
  annualised_return?: Num;
  volatility?: Num;
  downside_deviation?: Num;
  max_drawdown?: Num;
  recovery_periods?: Num;
  ulcer_index?: Num;
  var95_parametric?: Num;
  var95_cornish_fisher?: Num;
  var95_historical?: Num;
  cvar95?: Num;
  sharpe?: { sharpe: Num; std_error?: Num; ci90?: Num[]; years?: Num } | null;
  sortino?: Num;
  calmar?: Num;
  tracking_error?: Num;
  tracking_difference?: Num;
  information_ratio?: Num;
  beta?: Num;
  capture?: { up: Num; down: Num } | null;
}
interface Trailing {
  plan_id: string;
  window_years: number;
  available: boolean;
  note?: string;
  start?: string;
  end?: string;
  cumulative_return?: number;
  annualised_return?: number;
  volatility?: number;
  max_drawdown?: number;
  downside_deviation?: number;
  ending_wealth?: number;
  net_result?: number;
  break_even_month?: number | null;
  vs_ci_ending_wealth?: number;
}
interface Rolling {
  plan_id: string;
  window_years: number;
  n_windows: number;
  first_start: string;
  last_start: string;
  annualised_median: number;
  annualised_worst: number;
  annualised_best: number;
  max_drawdown_worst: number;
  volatility_median: number;
  downside_deviation_median: number;
  ending_wealth_median: number;
  share_beating_ci: number | null;
  break_even_month_median: number | null;
  share_breaking_even: number | null;
}
interface BtPlan {
  id: string;
  label: string;
  type: string;
  weights: Record<string, number>;
  t0_cost: number;
  expense_ratio: number;
}
interface Coverage {
  product_id: string;
  source: string;
  proxy: string | null;
  proxy_reason: string | null;
  first: string;
  last: string;
  proxied_months_in_test: number;
  months_in_test: number;
}
export interface Backtest {
  error?: string;
  label?: string;
  generated?: string;
  start_value?: number;
  test_period?: { first_month: string; last_month: string; months: number };
  config?: { advisory_fee: number; advisory_applies_to: string[]; rebalance_months: number; windows: number[]; taxes: boolean };
  tax?: { taxable_share: number; ordinary_rate: number; qualified_rate: number };
  plans?: BtPlan[];
  coverage?: Coverage[];
  trailing?: Trailing[];
  rolling?: Rolling[];
  full_period?: {
    start?: string;
    end?: string;
    months?: number;
    plans?: Record<string, FullMetrics>;
    sharpe_test?: { sharpe_recommended: number; sharpe_current: number; difference: number; ci90: number[]; p_value: number; significant_at_10pct: boolean; months: number };
  };
}

const TYPE: Record<string, string> = {
  CI: "Today's portfolio",
  recommended: "Recommended",
  frontier: "Efficient frontier",
  transition: "Transition",
  house: "House model",
  cvar: "Tail-risk (CVaR)",
  glide: "Glide path",
};

const f = (x: Num, d = 1) => (x == null ? "–" : pct(x, d));
const n2 = (x: Num) => (x == null ? "–" : x.toFixed(2));
const months = (x: Num) => (x == null ? "–" : `${Math.round(x)} mo`);
const ym = (s?: string) => {
  if (!s) return "–";
  const [y, m] = s.split("-");
  return new Date(Number(y), Number(m) - 1, 1).toLocaleString("en-US", { month: "short", year: "numeric" });
};

const th = "px-2.5 py-2 font-medium whitespace-nowrap";
const td = "px-2.5 py-1.5 whitespace-nowrap";

export function BacktestPanel({ bt }: { bt?: Backtest | null }) {
  const fp = bt?.full_period;
  const plans = bt?.plans ?? [];
  const ci = plans.find((p) => p.type === "CI");
  const rec = plans.find((p) => p.type === "recommended");
  const windows = bt?.config?.windows ?? [1, 3, 5, 10];
  const [win, setWin] = useState(String(windows[windows.length - 1] ?? 10));
  const [sortKey, setSortKey] = useState<"annualised_return" | "volatility" | "max_drawdown" | "sharpe" | "sortino">("annualised_return");

  const allRows = useMemo(() => {
    const rows = plans.map((p) => ({ p, m: fp?.plans?.[p.id] ?? {} }));
    const val = (m: FullMetrics) => (sortKey === "sharpe" ? m.sharpe?.sharpe : m[sortKey]) ?? -Infinity;
    return rows.sort((a, b) => (sortKey === "volatility" ? (val(a.m) as number) - (val(b.m) as number) : (val(b.m) as number) - (val(a.m) as number)));
  }, [plans, fp, sortKey]);
  const allPage = usePaged(allRows, { size: 25, id: "bt-plans", sizes: [25, 50, 100], reset: sortKey });
  const cov = usePaged(bt?.coverage ?? [], { size: 15, id: "bt-coverage", sizes: [15, 30, 60] });

  if (!bt) return <EmptyState icon={<History size={20} />} title="No back-test in this run">This analysis was made without the back-test step.</EmptyState>;
  if (bt.error) return <EmptyState icon={<History size={20} />} title="The back-test did not run">{bt.error}</EmptyState>;
  if (!ci || !rec) return <EmptyState icon={<History size={20} />} title="No back-test plans in this run">The back-test returned no plans to compare.</EmptyState>;

  const r = fp?.plans?.[rec.id] ?? {};
  const c = fp?.plans?.[ci.id] ?? {};
  const start = bt.start_value ?? 0;
  const endR = r.cumulative_return != null ? start * (1 + r.cumulative_return) : null;
  const endC = c.cumulative_return != null ? start * (1 + c.cumulative_return) : null;
  const st = fp?.sharpe_test;
  const cfg = bt.config;

  const fullRows: [string, (m: FullMetrics) => string, string?][] = [
    ["Total return over the period", (m) => f(m.cumulative_return, 1)],
    ["Annualised return", (m) => f(m.annualised_return, 2)],
    ["Volatility (yearly)", (m) => f(m.volatility, 1)],
    ["Downside deviation (yearly)", (m) => f(m.downside_deviation, 1)],
    ["Largest fall from a peak", (m) => f(m.max_drawdown, 1)],
    ["Months to recover from it", (m) => months(m.recovery_periods), "Months from the bottom back to the previous peak; – if it never recovered in the period."],
    ["Ulcer index (depth and length of falls)", (m) => (m.ulcer_index == null ? "–" : m.ulcer_index.toFixed(3))],
    ["Value at risk, 1 month in 20 (historical)", (m) => f(m.var95_historical, 1)],
    ["Value at risk, normal", (m) => f(m.var95_parametric, 1)],
    ["Value at risk, skew/fat-tail adjusted", (m) => f(m.var95_cornish_fisher, 1)],
    ["Expected loss in the worst 1 month in 20 (CVaR)", (m) => f(m.cvar95, 1)],
    ["Sharpe ratio", (m) => (m.sharpe?.sharpe == null ? "–" : `${n2(m.sharpe.sharpe)}${m.sharpe.ci90 ? ` (${n2(m.sharpe.ci90[0])} to ${n2(m.sharpe.ci90[1])})` : ""}`), "With its 90% range."],
    ["Sortino ratio", (m) => n2(m.sortino)],
    ["Calmar ratio (return ÷ largest fall)", (m) => n2(m.calmar)],
    ["Tracking error vs today's", (m) => f(m.tracking_error, 1)],
    ["Return difference vs today's (yearly)", (m) => (m.tracking_difference == null ? "–" : signed(m.tracking_difference, (x) => pct(x, 2)))],
    ["Information ratio vs today's", (m) => n2(m.information_ratio)],
    ["Beta to today's portfolio", (m) => n2(m.beta)],
    ["Share of today's rises captured", (m) => f(m.capture?.up, 0)],
    ["Share of today's falls captured", (m) => f(m.capture?.down, 0)],
  ];

  const trailingFor = (id: string, y: number) => bt.trailing?.find((t) => t.plan_id === id && t.window_years === y);
  const rollingFor = (id: string, y: number) => bt.rolling?.find((t) => t.plan_id === id && t.window_years === y);
  const wy = Number(win);

  return (
    <div className="space-y-5">
      <Callout tone="muted" icon={<History size={16} />} title={bt.label ?? "Historical evidence, not a guarantee of future results."}>
        Every mix run month by month over the funds' real returns, {ym(bt.test_period?.first_month)} to {ym(bt.test_period?.last_month)} ({bt.test_period?.months} months,
        the longest stretch every fund in the plans has history or a stated stand-in), starting from {usd(start)}. After fund fees
        {cfg?.advisory_fee ? `, a ${pct(cfg.advisory_fee, 2)} advisory fee` : ""}, the one-time cost of switching
        {cfg?.taxes && bt.tax ? `, and tax on the taxable ${pct(bt.tax.taxable_share, 0)} of the money (${pct(bt.tax.ordinary_rate, 0)} on income, ${pct(bt.tax.qualified_rate, 0)} on qualified dividends and gains)` : ""}; rebalanced every {cfg?.rebalance_months ?? 12} months.
        The investment mix only: spending, income and retirement choices are tested in the simulation.
      </Callout>

      <div className="grid grid-cols-2 gap-3 @2xl:grid-cols-4">
        <Stat
          label="Annualised return, recommended mix"
          value={f(r.annualised_return, 2)}
          tone={(r.annualised_return ?? 0) >= (c.annualised_return ?? 0) ? "good" : "default"}
          sub={`today's ${f(c.annualised_return, 2)} · ${ym(fp?.start)}–${ym(fp?.end)}`}
        />
        <Stat label="Largest fall from a peak" value={f(r.max_drawdown, 1)} tone={(r.max_drawdown ?? 0) >= (c.max_drawdown ?? 0) ? "good" : "warn"} sub={`today's ${f(c.max_drawdown, 1)}`} />
        <Stat
          label={`${usd(start)} grew to`}
          value={endR != null ? usd(endR) : "–"}
          tone={endR != null && endC != null && endR >= endC ? "good" : "default"}
          sub={endC != null ? `today's ${usd(endC)}${endR != null ? ` · ${signed(endR - endC, usd)}` : ""}` : undefined}
        />
        <Stat
          label="Sharpe ratio"
          value={n2(r.sharpe?.sharpe)}
          sub={st ? `today's ${n2(st.sharpe_current)} · ${st.significant_at_10pct ? "difference significant" : "difference not significant"} (p ${st.p_value.toFixed(2)})` : `today's ${n2(c.sharpe?.sharpe)}`}
        />
      </div>

      <div className="grid gap-5 @6xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Card>
          <CardTitle icon={<Scale size={16} />} title="Whole period, recommended vs today's" hint={`${ym(fp?.start)} to ${ym(fp?.end)}, monthly returns after costs and tax. Today's portfolio is the benchmark for the comparison rows.`} />
          <div className="overflow-x-auto">
            <table className="num w-full text-[13px]">
              <thead className="font-sans text-xs text-ink-500">
                <tr className="border-b border-line/[0.06] text-left">
                  <th className="py-1.5 pr-3 font-medium">Measure</th>
                  <th className="py-1.5 pr-3 text-right font-medium text-best">Recommended</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Today's</th>
                </tr>
              </thead>
              <tbody>
                {fullRows.map(([label, get, hint]) => (
                  <tr key={label} className="border-b border-line/[0.03]">
                    <td className="py-1.5 pr-3 font-sans text-ink-300" title={hint}>
                      {label}
                    </td>
                    <td className="py-1.5 pr-3 text-right text-ink-100">{get(r)}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-300">{label.includes("today's") && !label.startsWith("Share") ? "benchmark" : get(c)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardTitle icon={<CalendarRange size={16} />} title="Recent periods" hint="The last 1, 3, 5 and 10 years up to the latest month, as if the switch had been made at the start of each." />
            <div className="overflow-x-auto">
              <table className="num w-full text-[13px]">
                <thead className="font-sans text-xs text-ink-500">
                  <tr className="border-b border-line/[0.06] text-left">
                    <th className="py-1.5 pr-3 font-medium">Last</th>
                    <th className="py-1.5 pr-3 text-right font-medium">Return / yr</th>
                    <th className="py-1.5 pr-3 text-right font-medium">Largest fall</th>
                    <th className="py-1.5 pr-3 text-right font-medium">Ends with</th>
                  </tr>
                </thead>
                <tbody>
                  {windows.map((y) => {
                    const a = trailingFor(rec.id, y);
                    const b = trailingFor(ci.id, y);
                    if (!a?.available)
                      return (
                        <tr key={y} className="border-b border-line/[0.03]">
                          <td className="py-1.5 pr-3 font-sans text-ink-300">{y} yr</td>
                          <td colSpan={3} className="py-1.5 pr-3 text-right font-sans text-xs text-ink-500">
                            {a?.note ?? "not enough history"}
                          </td>
                        </tr>
                      );
                    return (
                      <tr key={y} className="border-b border-line/[0.03] align-top">
                        <td className="py-1.5 pr-3 font-sans text-ink-300">
                          {y} yr<span className="block text-[11px] text-ink-500">{ym(a.start)} – {ym(a.end)}</span>
                        </td>
                        <td className="py-1.5 pr-3 text-right">
                          <span className="text-ink-100">{f(a.annualised_return, 1)}</span>
                          <span className="block text-[11px] text-ink-500">today's {f(b?.annualised_return, 1)}</span>
                        </td>
                        <td className="py-1.5 pr-3 text-right">
                          <span className="text-ink-100">{f(a.max_drawdown, 1)}</span>
                          <span className="block text-[11px] text-ink-500">today's {f(b?.max_drawdown, 1)}</span>
                        </td>
                        <td className="py-1.5 pr-3 text-right">
                          <span className="text-ink-100">{a.ending_wealth != null ? usd(a.ending_wealth) : "–"}</span>
                          <span className={clsx("block text-[11px]", (a.vs_ci_ending_wealth ?? 0) >= 0 ? "text-good" : "text-bad")}>
                            {a.vs_ci_ending_wealth != null ? `${signed(a.vs_ci_ending_wealth, usd)} vs today's` : ""}
                            {a.break_even_month != null && a.break_even_month > 0 ? ` · level by month ${a.break_even_month}` : ""}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>

          {st && (
            <Card>
              <CardTitle
                icon={<Scale size={16} />}
                title="Is the difference more than luck?"
                hint={`Block-bootstrap test of the Sharpe ratio, recommended against today's, over ${st.months} months.`}
                right={<Badge tone={st.significant_at_10pct ? (st.difference < 0 ? "warn" : "good") : "muted"}>{st.significant_at_10pct ? "significant" : "not significant"}</Badge>}
              />
              <p className="text-[13px] leading-relaxed text-ink-300">
                Sharpe ratio {n2(st.sharpe_recommended)} for the recommended mix against {n2(st.sharpe_current)} for today's (difference {signed(st.difference, (x) => x.toFixed(2))}, 90%
                range {n2(st.ci90[0])} to {n2(st.ci90[1])}, p = {st.p_value.toFixed(3)}).{" "}
                {st.significant_at_10pct
                  ? st.difference < 0
                    ? "On this history today's portfolio was rewarded better for its risk; the recommendation rests on the forward-looking simulation, not on this window."
                    : "On this history the recommended mix was rewarded better for its risk, beyond what luck explains."
                  : "Thirteen years of history cannot tell the two apart; the recommendation rests on the forward-looking simulation."}
              </p>
            </Card>
          )}
        </div>
      </div>

      <Card>
        <CardTitle
          icon={<Repeat size={16} />}
          title="Every start date"
          hint="Rolling windows: the same test started in every month of the history that leaves a full window, so one lucky or unlucky start date cannot decide it."
          right={<Segmented label="Window" value={win} onChange={setWin} options={windows.map((y) => ({ value: String(y), label: `${y} yr` }))} />}
        />
        {(() => {
          const a = rollingFor(rec.id, wy);
          const b = rollingFor(ci.id, wy);
          if (!a || !b) return <p className="text-sm text-ink-400">Not enough history for {wy}-year windows.</p>;
          const rows: [string, (x: Rolling) => string][] = [
            ["Return a year, typical start", (x) => f(x.annualised_median, 2)],
            ["Return a year, worst start", (x) => f(x.annualised_worst, 2)],
            ["Return a year, best start", (x) => f(x.annualised_best, 2)],
            ["Largest fall, worst start", (x) => f(x.max_drawdown_worst, 1)],
            ["Volatility, typical start", (x) => f(x.volatility_median, 1)],
            ["Downside deviation, typical start", (x) => f(x.downside_deviation_median, 1)],
            [`${usd(start)} ends with, typical start`, (x) => usd(x.ending_wealth_median)],
          ];
          return (
            <>
              <p className="mb-3 text-[13px] text-ink-300">
                {a.n_windows} start dates, {ym(a.first_start)} to {ym(a.last_start)}.{" "}
                {a.share_beating_ci != null && (
                  <>
                    The recommended mix ended ahead of today's in <span className="font-semibold text-ink-100">{pct(a.share_beating_ci, 0)}</span> of them
                    {a.share_breaking_even != null && <>, drew level at some point in {pct(a.share_breaking_even, 0)}</>}
                    {a.break_even_month_median != null && a.break_even_month_median > 0 && <>, typically by month {Math.round(a.break_even_month_median)}</>}.
                  </>
                )}
              </p>
              <div className="overflow-x-auto">
                <table className="num w-full text-[13px]">
                  <thead className="font-sans text-xs text-ink-500">
                    <tr className="border-b border-line/[0.06] text-left">
                      <th className="py-1.5 pr-3 font-medium">{wy}-year windows</th>
                      <th className="py-1.5 pr-3 text-right font-medium text-best">Recommended</th>
                      <th className="py-1.5 pr-3 text-right font-medium">Today's</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map(([label, get]) => (
                      <tr key={label} className="border-b border-line/[0.03]">
                        <td className="py-1.5 pr-3 font-sans text-ink-300">{label}</td>
                        <td className="py-1.5 pr-3 text-right text-ink-100">{get(a)}</td>
                        <td className="py-1.5 pr-3 text-right text-ink-300">{get(b)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          );
        })()}
      </Card>

      <Card>
        <CardTitle
          icon={<Layers size={16} />}
          title={`Every mix tested (${plans.length})`}
          hint="The efficient-frontier mixes, house models, transition, tail-risk and glide-path mixes the engine built, today's portfolio and the recommendation, over the whole period."
          right={
            <Segmented
              label="Sort by"
              value={sortKey}
              onChange={setSortKey}
              options={[
                { value: "annualised_return", label: "Return" },
                { value: "volatility", label: "Volatility" },
                { value: "max_drawdown", label: "Fall" },
                { value: "sharpe", label: "Sharpe" },
                { value: "sortino", label: "Sortino" },
              ]}
            />
          }
        />
        <div className="overflow-x-auto rounded-xl border border-line/[0.06]">
          <table className="num w-full min-w-[720px] text-[13px]">
            <thead className="bg-line/[0.03] font-sans text-xs text-ink-500">
              <tr className="text-left">
                <th className={th}>Mix</th>
                <th className={clsx(th, "text-right")}>Return / yr</th>
                <th className={clsx(th, "text-right")}>Volatility</th>
                <th className={clsx(th, "text-right")}>Largest fall</th>
                <th className={clsx(th, "text-right")}>Sharpe</th>
                <th className={clsx(th, "hidden text-right @4xl:table-cell")}>Sortino</th>
                <th className={clsx(th, "hidden text-right @5xl:table-cell")}>Fund fees</th>
                <th className={clsx(th, "text-right")}>Switch cost</th>
              </tr>
            </thead>
            <tbody>
              {(allPage.pageItems ?? []).map(({ p, m }) => (
                <tr key={p.id} className={clsx("border-t border-line/[0.04]", p.type === "recommended" && "bg-best/5", p.type === "CI" && "bg-line/[0.03]")}>
                  <td className={clsx(td, "max-w-[280px] font-sans")}>
                    <span className="block truncate font-medium text-ink-100" title={Object.entries(p.weights).filter(([, w]) => w >= 0.005).sort((a, b) => b[1] - a[1]).map(([k, w]) => `${k} ${pct(w, 0)}`).join(" · ")}>
                      {p.type === "recommended" ? "Recommended mix" : p.label}
                    </span>
                    <span className="text-[11px] text-ink-500">{TYPE[p.type] ?? p.type}</span>
                  </td>
                  <td className={clsx(td, "text-right text-ink-100")}>{f(m.annualised_return, 2)}</td>
                  <td className={clsx(td, "text-right text-ink-300")}>{f(m.volatility, 1)}</td>
                  <td className={clsx(td, "text-right text-ink-300")}>{f(m.max_drawdown, 1)}</td>
                  <td className={clsx(td, "text-right text-ink-300")}>{n2(m.sharpe?.sharpe)}</td>
                  <td className={clsx(td, "hidden text-right text-ink-300 @4xl:table-cell")}>{n2(m.sortino)}</td>
                  <td className={clsx(td, "hidden text-right text-ink-300 @5xl:table-cell")}>{pct(p.expense_ratio, 2)}</td>
                  <td className={clsx(td, "text-right text-ink-300")}>{p.t0_cost ? usd(p.t0_cost) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={allPage.page} pageSize={allPage.pageSize} total={allPage.total} onPage={allPage.setPage} onPageSize={allPage.setPageSize} sizes={[25, 50, 100]} noun="mixes" />
      </Card>

      <Card>
        <CardTitle
          icon={<Database size={16} />}
          title="History used for each fund"
          hint="The fund's own price history where it exists; where it starts too late, a named stand-in with the same exposure fills the gap, and those months are counted."
        />
        <div className="overflow-x-auto rounded-xl border border-line/[0.06]">
          <table className="num w-full min-w-[640px] text-[13px]">
            <thead className="bg-line/[0.03] font-sans text-xs text-ink-500">
              <tr className="text-left">
                <th className={th}>Product</th>
                <th className={th}>History from</th>
                <th className={th}>Covers</th>
                <th className={clsx(th, "text-right")}>Stand-in months</th>
              </tr>
            </thead>
            <tbody>
              {(cov.pageItems ?? []).map((x) => (
                <tr key={x.product_id} className="border-t border-line/[0.04] align-top">
                  <td className={clsx(td, "font-sans font-medium text-ink-100")}>{x.product_id}</td>
                  <td className={clsx(td, "whitespace-normal font-sans text-ink-300")}>
                    {x.source}
                    {x.proxy && (
                      <span className="block text-[11px] text-ink-500">
                        stand-in {x.proxy}
                        {x.proxy_reason ? `: ${x.proxy_reason}` : ""}
                      </span>
                    )}
                  </td>
                  <td className={clsx(td, "text-ink-300")}>
                    {ym(x.first)} – {ym(x.last)}
                  </td>
                  <td className={clsx(td, "text-right")}>
                    {x.proxied_months_in_test ? <Badge tone="warn">{x.proxied_months_in_test} of {x.months_in_test}</Badge> : <span className="text-ink-500">none</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={cov.page} pageSize={cov.pageSize} total={cov.total} onPage={cov.setPage} onPageSize={cov.setPageSize} sizes={[15, 30, 60]} noun="funds" />
      </Card>
    </div>
  );
}
