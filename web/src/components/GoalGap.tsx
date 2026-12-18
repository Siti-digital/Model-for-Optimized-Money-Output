import { AlertTriangle, CalendarClock, MessageSquare, Wallet } from "lucide-react";
import { askCopilot } from "../lib/copilotBus";
import { pct, usd } from "../lib/format";
import type { Trace } from "../lib/types";
import { Button, Callout } from "./ui";

/* When no plan reaches the client's success target, say so in plain words on every screen that would otherwise
   read as a failure: the target, what today's portfolio and the best plan reach, why (the money set against the
   spending, not the model), the spending the best plan does sustain, and ways to close the gap, each one a what-if
   the copilot can run. Uses only numbers the engine already returned. */

export interface GoalGapInfo {
  target: number;
  best: number;
  today: number;
  horizon: number;
  spending: number;
  sustainable?: number;
  sustainableChance?: number;
  retireAge: number;
  age: number;
  ss: number;
  ssAge: number;
  invested: number;
  pts: number;
}

export function goalGap(trace: Trace): GoalGapInfo | null {
  const p = trace.inputs.persona;
  const { best_id, ci_id } = trace.recommendation;
  const best = trace.engine[best_id];
  const ci = trace.engine[ci_id];
  if (!best || !ci) return null;
  const target = p.min_success_probability;
  const unaffordable = (trace.evaluator as unknown as { verdict?: { verdict?: string } }).verdict?.verdict === "no_plan_meets_target" || best.success_probability < target - 1e-9;
  if (!unaffordable) return null;
  const risk = (trace as unknown as { risk?: { ruin_target?: number; plans?: Record<string, { sustainable_spending?: number }> } }).risk;
  const sus = risk?.plans?.[best_id]?.sustainable_spending;
  return {
    target,
    best: best.success_probability,
    today: ci.success_probability,
    horizon: p.horizon_age,
    spending: p.annual_spending_real,
    sustainable: sus && sus > 0 && sus < p.annual_spending_real ? sus : undefined,
    sustainableChance: risk?.ruin_target != null ? 1 - risk.ruin_target : undefined,
    retireAge: p.retirement_age,
    age: p.age,
    ss: p.social_security_fra_benefit,
    ssAge: p.ss_claim_age,
    invested: trace.inputs.total_value,
    pts: Math.round((target - best.success_probability) * 100),
  };
}

const round500 = (x: number) => Math.floor(x / 500) * 500;

/** The full explanation, for the recommendation, overview and evaluator. */
export function GoalGapCallout({ trace, compact = false }: { trace: Trace; compact?: boolean }) {
  const g = goalGap(trace);
  if (!g) return null;
  const years = g.horizon - g.retireAge;
  const bridge = g.ssAge > g.retireAge ? g.ssAge - g.retireAge : 0;
  const spendTry = g.sustainable ? round500(g.sustainable) : round500(g.spending * 0.85);
  const ask = (text: string) => askCopilot(text, { send: true });
  return (
    <Callout
      tone="warn"
      icon={<AlertTriangle size={16} />}
      title={`This client's goal is out of reach as set: no plan reaches a ${pct(g.target)} chance the money lasts to ${g.horizon}`}
    >
      <p>
        The best plan the engine found gets to <b>{pct(g.best)}</b> ({g.pts} points short); today's portfolio gets {pct(g.today)}. No mix of investments or
        retirement choice closes the gap, so the engine recommends the plan that comes closest, and every test that is judged against the {pct(g.target)} target
        (crisis replays included) shows as missed.
      </p>
      {!compact && (
        <p className="mt-2">
          The limit is the money, not the model: {usd(g.invested)} invested has to pay {usd(g.spending)} a year after tax for {years} years from {g.retireAge}
          {bridge ? `, the first ${bridge} with no Social Security (${usd(g.ss)} a year from ${g.ssAge})` : ""}.
          {g.sustainable && g.sustainableChance
            ? ` With the recommended plan, about ${usd(round500(g.sustainable))} a year has a ${pct(g.sustainableChance)} chance of lasting.`
            : ""}
        </p>
      )}
      <p className="mt-2">
        To close it: spend less, save more before retiring, retire later, or agree a lower target with the client. The copilot can test each one.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="secondary" size="sm" onClick={() => ask(`What if the client spends ${usd(spendTry)} a year instead of ${usd(g.spending)}?`)}>
          <Wallet size={14} /> Test spending {usd(spendTry)}
        </Button>
        <Button variant="secondary" size="sm" onClick={() => ask(`What if the client retires at ${g.retireAge + 3} instead of ${g.retireAge}?`)}>
          <CalendarClock size={14} /> Test retiring at {g.retireAge + 3}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => ask("Why does no plan meet this client's success target, and what are the realistic ways to close the gap? Use this analysis's numbers.")}>
          <MessageSquare size={14} /> Ask the copilot why
        </Button>
      </div>
    </Callout>
  );
}

/** For the crisis replays: how to read "missed" when even normal markets fall short of the target. */
export function CrisisTargetNote({ trace, rows }: { trace: Trace; rows: { within_target?: boolean; recommended?: { success: number }; current?: { success: number } }[] }) {
  const g = goalGap(trace);
  if (!g) return null;
  const better = rows.filter((r) => (r.recommended?.success ?? 0) > (r.current?.success ?? 0)).length;
  return (
    <Callout tone="warn" icon={<AlertTriangle size={16} />} title={`Every crisis is judged against the ${pct(g.target)} target, which no plan reaches even in normal markets`}>
      In normal markets the recommended plan gets {pct(g.best)} and today's {pct(g.today)}, so a crisis can only miss the target. Read the table as how much each crisis
      lowers the chance, and whether the recommended plan holds up better than today's: it does in <b>{better} of {rows.length}</b>. The fix is the client's goal, not
      the plan; see the recommendation page.
    </Callout>
  );
}
