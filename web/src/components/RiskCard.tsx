import { Gauge } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { fetchRiskProfile } from "../lib/api";
import { pct } from "../lib/format";
import { commodityGuideline, equityGuideline } from "../lib/playbook";
import type { Persona, RiskInfo, RiskLimits, RiskProfileResult } from "../lib/types";
import { Badge, Card, CardTitle, NumberField, Toggle } from "./ui";

/** Live risk profile from the backend, debounced, refreshed when the answers or the facts that set ability change. */
export function useRiskProfile(persona: Persona) {
  const [res, setRes] = useState<RiskProfileResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const useQ = !!persona.risk_answers;
  const key = JSON.stringify([
    persona.risk_answers,
    persona.age,
    persona.retirement_age,
    persona.annual_spending_real,
    persona.social_security_fra_benefit,
    persona.ss_claim_age,
    persona.db_pension,
    persona.min_success_probability,
  ]);
  useEffect(() => {
    if (!useQ) {
      setBusy(false);
      setErr(null);
      return;
    }
    const ctl = new AbortController();
    setBusy(true);
    const t = setTimeout(() => {
      fetchRiskProfile(persona, ctl.signal)
        .then((r) => {
          setRes(r);
          setErr(null);
          setBusy(false);
        })
        .catch((e: Error) => {
          if (ctl.signal.aborted) return;
          setErr(e.message);
          setBusy(false);
        });
    }, 300);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { res, err, busy };
}

function Chip({ label, value }: { label: string; value: string }) {
  return (
    <span className="rounded-lg border border-line/[0.06] bg-ink-850/70 px-2.5 py-1.5 text-[11px] text-ink-400">
      {label} <span className="num ml-1 text-xs font-semibold text-ink-100">{value}</span>
    </span>
  );
}

export function RiskCard({
  persona,
  risk,
  live,
  step,
  onPatch,
}: {
  persona: Persona;
  risk?: RiskInfo;
  live: { res: RiskProfileResult | null; err: string | null; busy: boolean };
  step: number;
  onPatch: (patch: Partial<Persona>) => void;
}) {
  const answers = persona.risk_answers ?? null;
  const useQ = !!answers;
  const { res, err, busy } = live;
  const prof = res?.profile;
  const lim = res?.limits;
  const levels = useMemo(() => risk?.profiles ?? [], [risk]);
  const [eqLo, eqHi] = equityGuideline(persona.age);
  const [cLo, cHi] = commodityGuideline(persona.age);

  const toHand = () => {
    const l: RiskLimits | undefined = lim;
    onPatch({
      risk_answers: null,
      ...(l
        ? {
            max_volatility: l.max_volatility,
            min_volatility: l.min_volatility ?? undefined,
            equity_min: l.equity_min ?? undefined,
            equity_max: l.equity_max ?? undefined,
            max_commodity_weight: l.max_commodity_weight,
            max_gold_weight: l.max_gold_weight,
            max_single_commodity_weight: l.max_single_commodity_weight,
          }
        : {}),
    });
  };

  return (
    <Card>
      <CardTitle
        icon={step ? <StepDot n={step} /> : <Gauge size={16} />}
        title="Risk profile"
        hint="Five questions give willingness; years to retirement and guaranteed income give ability. The lower of the two sets the limits."
      />
      {risk && useQ && (
        <div className="grid gap-3 sm:grid-cols-2">
          {risk.questions.map((q, qi) => (
            <label key={q.id} className="block">
              <span className="label normal-case tracking-normal">{q.text}</span>
              <select
                value={answers?.[qi] ?? 3}
                onChange={(e) => {
                  const next = [...(answers ?? risk.questions.map(() => 3))];
                  next[qi] = +e.target.value;
                  onPatch({ risk_answers: next });
                }}
                className="mt-1.5 w-full rounded-lg border border-line/[0.07] bg-ink-850 px-2.5 py-2 text-sm text-ink-100 outline-none transition hover:border-line/15 focus:border-eq/60"
              >
                {q.options.map((o, oi) => (
                  <option key={o} value={oi + 1}>
                    {oi + 1} · {o}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}

      {useQ && (
        <div className={"mt-5 rounded-xl border border-line/[0.06] bg-ink-850/50 p-4 transition " + (busy ? "opacity-60" : "")}>
          {err && <div className="mb-3 text-xs text-bad">Could not compute the profile: {err}</div>}
          {!prof && !err && <div className="text-xs text-ink-400">Computing...</div>}
          {prof && (
            <>
              <div className="grid grid-cols-5 gap-1.5">
                {levels.map((l, i) => {
                  const on = prof.level === l.level;
                  return (
                    <div key={l.level} className="min-w-0">
                      <div className={"h-1.5 rounded-full " + (on ? "bg-eq" : i < (prof.level ?? 0) ? "bg-eq/30" : "bg-ink-700")} />
                      <div className={"mt-1.5 truncate text-center text-[11px] " + (on ? "font-semibold text-eq" : "text-ink-500")}>
                        {l.level} {l.name}
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="mt-3 text-xs text-ink-300">
                Willingness <span className="num font-semibold text-ink-100">{prof.tolerance ?? "-"}</span> · ability{" "}
                <span className="num font-semibold text-ink-100">{prof.capacity ?? "-"}</span> · the lower of the two gives{" "}
                <span className="font-semibold text-eq">{prof.name}</span>
              </div>
              {lim && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <Chip label="Risk cap" value={pct(lim.max_volatility, 1)} />
                  <Chip label="Equity" value={lim.equity_min != null && lim.equity_max != null ? `${pct(lim.equity_min)}-${pct(lim.equity_max)}` : "any"} />
                  <Chip label="Commodities" value={pct(lim.max_commodity_weight, 1)} />
                  <Chip label="Gold" value={pct(lim.max_gold_weight, 1)} />
                  <Chip label="Single commodity" value={pct(lim.max_single_commodity_weight, 1)} />
                </div>
              )}
              {prof.reasons.length > 0 && (
                <details className="mt-3 text-[11px] text-ink-400">
                  <summary className="cursor-pointer select-none hover:text-ink-200">Why this level</summary>
                  <ul className="mt-1.5 list-disc space-y-0.5 pl-4">
                    {prof.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </div>
      )}

      {!useQ && (
        <div className="space-y-3">
          <Badge tone="warn">Limits set by hand</Badge>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="Max volatility" kind="pct" value={persona.max_volatility} onChange={(v) => onPatch({ max_volatility: v })} />
            <NumberField label="Equity min" kind="pct" value={persona.equity_min ?? 0} onChange={(v) => onPatch({ equity_min: v })} hint={`playbook at ${persona.age}: ${pct(eqLo)}-${pct(eqHi)}`} />
            <NumberField label="Equity max" kind="pct" value={persona.equity_max ?? 1} onChange={(v) => onPatch({ equity_max: v })} />
            <NumberField label="Max commodities" kind="pct" value={persona.max_commodity_weight} onChange={(v) => onPatch({ max_commodity_weight: v })} hint={`playbook at ${persona.age}: ${pct(cLo)}-${pct(cHi)}`} />
            <NumberField label="Max gold" kind="pct" value={persona.max_gold_weight} onChange={(v) => onPatch({ max_gold_weight: v })} />
            <NumberField label="Max single commodity" kind="pct" value={persona.max_single_commodity_weight} onChange={(v) => onPatch({ max_single_commodity_weight: v })} />
          </div>
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-end justify-between gap-4 border-t border-line/[0.05] pt-4">
        <div className="w-full max-w-[260px]">
          <NumberField
            label={`Success target to age ${persona.horizon_age}`}
            kind="pct"
            value={persona.min_success_probability}
            onChange={(v) => onPatch({ min_success_probability: v })}
            hint="min chance spending is met; advisors target 75-90%"
          />
        </div>
        <Toggle
          label="Set limits by hand instead"
          checked={!useQ}
          onChange={(on) => (on ? toHand() : onPatch({ risk_answers: risk ? risk.questions.map(() => 3) : [3, 3, 3, 3, 3] }))}
        />
      </div>
    </Card>
  );
}

/** Numbered section marker used in card titles. */
export function StepDot({ n }: { n: number }) {
  if (!n) return null;
  return (
    <span className="num grid h-6 w-6 place-items-center rounded-full bg-eq/15 text-[11px] font-semibold text-eq ring-1 ring-inset ring-eq/30" title={`Section ${n}`}>
      {n}
    </span>
  );
}
