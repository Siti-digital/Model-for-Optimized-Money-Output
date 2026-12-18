import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { C } from "../lib/colors";
import { pct, usd, usdCompact } from "../lib/format";
import type { EngineOut } from "../lib/types";
import { TooltipBox } from "./ChartTooltip";

const axis = () =>
  ({
    stroke: C.axis,
    tick: { fill: C.axis, fontSize: 11 },
    tickLine: false,
    axisLine: false,
  }) as const;

/** Wealth fan chart: p10–p90 and p25–p75 bands, median, optional comparison median and sample paths. */
export function FanChart({
  ages,
  data,
  compare,
  color,
  compareColor,
  compareLabel = "Current (CI) median",
  retirementAge,
  showPaths = false,
  height = 320,
}: {
  ages: number[];
  data: EngineOut;
  compare?: EngineOut;
  color: string;
  compareColor?: string;
  compareLabel?: string;
  retirementAge: number;
  showPaths?: boolean;
  height?: number;
}) {
  compareColor = compareColor ?? C.ci;
  const nPaths = showPaths ? data.sample_paths.length : 0;
  const rows = ages.map((age, i) => {
    const row: Record<string, number | number[]> = {
      age,
      outer: [data.bands.p10[i], data.bands.p90[i]],
      inner: [data.bands.p25[i], data.bands.p75[i]],
      med: data.bands.p50[i],
    };
    if (compare) row.cmp = compare.bands.p50[i];
    for (let p = 0; p < nPaths; p++) row[`s${p}`] = data.sample_paths[p][i];
    return row;
  });

  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
        <defs>
          <linearGradient id={`fan-${color}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.28} />
            <stop offset="100%" stopColor={color} stopOpacity={0.06} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="age" {...axis()} interval={4} />
        <YAxis {...axis()} tickFormatter={usdCompact} width={56} />
        <ReferenceLine
          x={retirementAge}
          stroke={C.muted}
          strokeOpacity={0.6}
          strokeDasharray="4 4"
          label={{ value: "retire", fill: C.axis, fontSize: 10, position: "insideTopRight" }}
        />
        {Array.from({ length: nPaths }, (_, p) => (
          <Line
            key={p}
            dataKey={`s${p}`}
            stroke={color}
            strokeOpacity={0.18}
            strokeWidth={1}
            dot={false}
            isAnimationActive={false}
          />
        ))}
        <Area dataKey="outer" stroke="none" fill={`url(#fan-${color})`} isAnimationActive animationDuration={700} />
        <Area dataKey="inner" stroke="none" fill={color} fillOpacity={0.22} isAnimationActive animationDuration={700} />
        <Line dataKey="med" stroke={color} strokeWidth={2.5} dot={false} animationDuration={800} />
        {compare && (
          <Line dataKey="cmp" stroke={compareColor} strokeWidth={2} strokeDasharray="5 4" dot={false} animationDuration={800} />
        )}
        <Tooltip
          cursor={{ stroke: C.muted, strokeOpacity: 0.35 }}
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null;
            const r = payload[0].payload as Record<string, number | number[]>;
            const outer = r.outer as number[];
            const inner = r.inner as number[];
            return (
              <TooltipBox
                title={`Age ${label}`}
                rows={[
                  { label: "Bad case (p10)", value: usd(outer[0]) },
                  { label: "Lower-mid (p25)", value: usd(inner[0]) },
                  { label: "Median", value: usd(r.med as number), color },
                  { label: "Upper-mid (p75)", value: usd(inner[1]) },
                  { label: "Good case (p90)", value: usd(outer[1]) },
                  ...(compare ? [{ label: compareLabel, value: usd(r.cmp as number), color: compareColor }] : []),
                ]}
              />
            );
          }}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Share of simulated paths that have run out of money by each age. */
export function DepletionChart({
  ages,
  series,
  height = 220,
}: {
  ages: number[];
  series: { key: string; label: string; color: string; values: number[]; dashed?: boolean }[];
  height?: number;
}) {
  const rows = ages.map((age, i) => {
    const r: Record<string, number> = { age };
    series.forEach((s) => (r[s.key] = s.values[i]));
    return r;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="age" {...axis()} interval={4} />
        <YAxis {...axis()} tickFormatter={(v) => pct(v)} width={44} domain={[0, (max: number) => Math.max(0.1, max)]} />
        {series.map((s) => (
          <Area
            key={s.key}
            dataKey={s.key}
            stroke={s.color}
            strokeWidth={2}
            strokeDasharray={s.dashed ? "5 4" : undefined}
            fill={s.color}
            fillOpacity={s.dashed ? 0 : 0.12}
            animationDuration={700}
          />
        ))}
        <Tooltip
          cursor={{ stroke: C.muted, strokeOpacity: 0.35 }}
          content={({ active, payload, label }) =>
            active && payload?.length ? (
              <TooltipBox
                title={`Age ${label}`}
                rows={series.map((s) => ({
                  label: s.label,
                  value: pct((payload[0].payload as Record<string, number>)[s.key], 1),
                  color: s.color,
                }))}
              />
            ) : null
          }
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Median yearly cash flows: guaranteed income, RMDs, Roth conversions and taxes paid. */
export function IncomeTaxChart({ ages, data, height = 260 }: { ages: number[]; data: EngineOut; height?: number }) {
  const rows = ages.slice(0, -1).map((age, i) => ({
    age,
    ss: data.ss_by_age[i],
    pension: data.pension_by_age[i],
    rmd: data.rmd_by_age[i],
    conv: data.conversion_by_age[i],
    tax: data.tax_by_age[i],
    irmaa: data.irmaa_by_age?.[i] ?? 0,
  }));
  const series = [
    { key: "ss", label: "Social Security", color: C.ss },
    { key: "pension", label: "DB pension", color: C.pension },
    { key: "rmd", label: "RMD", color: C.rmd },
    { key: "conv", label: "Roth conversion", color: C.conv },
  ];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="age" {...axis()} interval={4} />
        <YAxis {...axis()} tickFormatter={usdCompact} width={56} />
        {series.map((s) => (
          <Bar key={s.key} dataKey={s.key} stackId="in" fill={s.color} fillOpacity={0.75} animationDuration={600} />
        ))}
        <Line dataKey="tax" stroke={C.bad} strokeWidth={2} dot={false} animationDuration={700} />
        <Line dataKey="irmaa" stroke={C.ci} strokeWidth={1.5} strokeDasharray="4 3" dot={false} animationDuration={700} />
        <Tooltip
          cursor={{ fill: C.grid }}
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null;
            const r = payload[0].payload as Record<string, number>;
            return (
              <TooltipBox
                title={`Age ${label} · median`}
                rows={[
                  ...series.filter((s) => r[s.key] > 0.5).map((s) => ({ label: s.label, value: usd(r[s.key]), color: s.color })),
                  { label: "Tax paid", value: usd(r.tax), color: C.bad },
                  ...(r.irmaa > 0.5 ? [{ label: "Medicare IRMAA", value: usd(r.irmaa), color: C.ci }] : []),
                ]}
              />
            );
          }}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Median balance in each account over time (pre-tax values). */
export function AccountsChart({
  ages,
  data,
  accounts,
  colors,
  height = 260,
}: {
  ages: number[];
  data: EngineOut;
  accounts: { id: string; label: string }[];
  colors: Record<string, string>;
  height?: number;
}) {
  const rows = ages.map((age, i) => {
    const r: Record<string, number> = { age };
    accounts.forEach((a) => (r[a.id] = data.accounts_median[a.id as keyof EngineOut["accounts_median"]][i]));
    return r;
  });
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="age" {...axis()} interval={4} />
        <YAxis {...axis()} tickFormatter={usdCompact} width={56} />
        {accounts.map((a) => (
          <Area key={a.id} dataKey={a.id} stackId="acc" stroke={colors[a.id]} fill={colors[a.id]} fillOpacity={0.3} animationDuration={700} />
        ))}
        <Tooltip
          cursor={{ stroke: C.muted, strokeOpacity: 0.35 }}
          content={({ active, payload, label }) =>
            active && payload?.length ? (
              <TooltipBox
                title={`Age ${label} · median`}
                rows={accounts.map((a) => ({
                  label: a.label,
                  value: usd((payload[0].payload as Record<string, number>)[a.id]),
                  color: colors[a.id],
                }))}
              />
            ) : null
          }
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
