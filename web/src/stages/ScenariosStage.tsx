import { clsx } from "clsx";
import { FlaskConical, Loader2, MessageSquarePlus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, type AICheck } from "../components/AIWork";
import { AskCopilot } from "../components/AskCopilot";
import { PageFrame } from "../components/PageFrame";
import { when } from "../components/RunHistory";
import { Pager, usePaged } from "../components/Pager";
import { Badge, Button, Callout, Card, CardTitle, EmptyState, IconButton } from "../components/ui";
import { askCopilot, onCopilotDone } from "../lib/copilotBus";
import { deleteClientAI, listClientAI, type AIRow } from "../lib/firm";
import { usd } from "../lib/format";
import type { Trace } from "../lib/types";

/* The client's what-if scenarios. Each one is run by the copilot against an analysis (the engine scores the change
   on fresh simulated futures with the evaluator's own yardstick) and saved with that analysis, so the list survives
   reloads and shows which analysis each scenario tested. Nothing here changes the client's plan. */

interface PlanScore {
  risk_adjusted_spending: number;
  bad_case_wealth_at_90: number;
  median_wealth_at_90: number;
  chance_money_lasts_percent: number;
  switching_cost?: number;
}
interface WhatIf {
  what_if?: string;
  kind?: string;
  results?: Record<string, PlanScore>;
  changed_vs_recommended_percent?: number | null;
  recommended_vs_current_percent?: number;
  changed_weights?: Record<string, number> | null;
  error?: string;
}
interface TextScenario {
  interpretation?: string;
  explanation?: string;
  result?: WhatIf;
  check?: AICheck;
}

const ROLE: Record<string, string> = { recommended: "Recommended plan", current: "Today's portfolio", changed: "With the change" };

function scoreOf(r: AIRow): { title: string; asked?: string; w: WhatIf; explanation?: string; check?: AICheck } {
  if (r.task === "scenario") {
    const t = (r.result ?? {}) as TextScenario;
    return { title: t.result?.what_if ?? "Scenario", asked: String(r.args?.text ?? ""), w: t.result ?? {}, explanation: t.explanation ?? t.interpretation, check: t.check };
  }
  const w = (r.result ?? {}) as WhatIf;
  return { title: w.what_if ?? String(r.args?.text ?? "What-if"), asked: undefined, w };
}

function ScenarioRow({ r, current, onDelete }: { r: AIRow; current: boolean; onDelete: () => void }) {
  const s = scoreOf(r);
  const res = s.w.results ?? {};
  const keys = ["recommended", "changed", "current"].filter((k) => res[k]);
  const delta = s.w.changed_vs_recommended_percent;
  const lead = s.w.recommended_vs_current_percent;
  return (
    <Card>
      <div className="flex flex-wrap items-start gap-3">
        <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-eq/10 text-eq">
          <FlaskConical size={15} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold text-ink-100">{s.title.charAt(0).toUpperCase() + s.title.slice(1)}</div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-400">
            <span>{when(r.created_at)}</span>
            <span>·</span>
            <span>{r.task === "scenario" ? "Market scenario" : "Change to the plan"}</span>
            <span>·</span>
            <span>tested on the analysis of {when(r.run_created)}</span>
            {!current && <Badge tone="muted">earlier analysis</Badge>}
          </div>
          {s.asked && <p className="mt-1 text-[13px] text-ink-300">“{s.asked}”</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {delta != null ? (
            <Badge tone={delta >= 0 ? "good" : "bad"}>
              {delta >= 0 ? "+" : ""}
              {delta}% vs recommended
            </Badge>
          ) : lead != null ? (
            <Badge tone={lead >= 0 ? "good" : "warn"}>{lead >= 0 ? `Recommendation still ${lead}% ahead` : `Today's portfolio ${-lead}% ahead`}</Badge>
          ) : null}
          <IconButton label="Delete this scenario" onClick={onDelete}>
            <Trash2 size={15} />
          </IconButton>
        </div>
      </div>
      {keys.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[560px] text-[12.5px]">
            <thead>
              <tr className="border-b border-line/[0.08] text-left text-xs text-ink-400">
                <th className="py-1.5 pr-2 font-medium">Plan</th>
                <th className="px-2 py-1.5 text-right font-medium">Risk-adjusted spending</th>
                <th className="px-2 py-1.5 text-right font-medium">Chance money lasts</th>
                <th className="px-2 py-1.5 text-right font-medium">Bad-case wealth at 90</th>
                <th className="py-1.5 pl-2 text-right font-medium">Median wealth at 90</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k} className={clsx("border-b border-line/[0.04] last:border-0", k === "changed" && "bg-eq/[0.05]")}>
                  <td className="py-1.5 pr-2 text-ink-200">{ROLE[k] ?? k}</td>
                  <td className="num px-2 py-1.5 text-right text-ink-100">{usd(res[k].risk_adjusted_spending)}/yr</td>
                  <td className="num px-2 py-1.5 text-right">{res[k].chance_money_lasts_percent}%</td>
                  <td className="num px-2 py-1.5 text-right">{usd(res[k].bad_case_wealth_at_90)}</td>
                  <td className="num py-1.5 pl-2 text-right">{usd(res[k].median_wealth_at_90)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {s.w.changed_weights && (
        <p className="mt-2 text-[12px] text-ink-400">
          Mix tested:{" "}
          {Object.entries(s.w.changed_weights)
            .sort((a, b) => b[1] - a[1])
            .map(([k, v]) => `${k} ${Math.round(v * 100)}%`)
            .join(" · ")}
        </p>
      )}
      {s.explanation && <p className="mt-2 text-[13px] leading-relaxed text-ink-300">{s.explanation}</p>}
      {s.check && <Check c={s.check} />}
      <div className="mt-3 flex flex-wrap gap-1.5">
        <AskCopilot prompt={`About the scenario "${s.title}": `} edit>
          Ask a follow-up
        </AskCopilot>
        {!current && <AskCopilot prompt={`Re-test "${s.title}" on the latest analysis`}>Re-test on the latest analysis</AskCopilot>}
      </div>
    </Card>
  );
}

const TEMPLATES: { group: string; items: [string, string, boolean][] }[] = [
  {
    group: "Portfolio changes",
    items: [
      ["Replace 15% with a lower-risk product", "What happens if I replace 15% of this allocation with a lower-risk product?", true],
      ["Remove the largest stock fund", "What happens if the largest stock fund is removed from the proposed portfolio?", false],
      ["Cap any one fund at 20%", "What if no single fund is more than 20% of the proposed portfolio?", false],
      ["Keep today's largest holding", "What if the client keeps today's largest holding instead of selling it?", false],
    ],
  },
  {
    group: "Retirement choices",
    items: [
      ["Retire two years later", "What if the client retires two years later?", false],
      ["Claim Social Security at 70", "What if Social Security is claimed at 70?", false],
      ["Spend 10% less", "What if yearly spending is 10% lower?", false],
    ],
  },
  {
    group: "Markets",
    items: [
      ["Inflation 5% for ten years", "What if inflation averages 5% for the next ten years?", false],
      ["Interest rates rise", "What happens if interest rates rise and bonds return 1% less a year?", false],
      ["Crash the year they retire", "What if stocks fall 30% in the year the client retires?", false],
      ["Social Security pays 80%", "What if Social Security pays only 80% of benefits from 2034?", false],
    ],
  },
];

export function ScenariosStage({ clientId, clientName, trace, runId, refreshKey, onGoRun }: { clientId: string; clientName: string; trace: Trace | null; runId: string | null; refreshKey: number; onGoRun: () => void }) {
  const [rows, setRows] = useState<AIRow[] | null>(null);
  const paged = usePaged(rows, { size: 10, id: "scenarios", sizes: [5, 10, 25], reset: clientId });
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    listClientAI(clientId, ["whatif", "scenario"])
      .then((r) => {
        setRows(r.filter((x) => x.status === "done"));
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [clientId]);
  useEffect(load, [load, refreshKey]);
  useEffect(
    () =>
      onCopilotDone(() => {
        setBusy(false);
        load();
      }),
    [load],
  );
  const ctx = useMemo(() => ({ about: "what-if scenarios", run_id: runId }), [runId]);
  const ask = (p: string) => {
    setBusy(true);
    askCopilot(p, { context: ctx });
  };

  return (
    <PageFrame
      page="scenarios"
      description={`Test a change to ${clientName}'s plan, or a market scenario, before deciding. The copilot runs it on the engine and saves it here; nothing changes in the client's plan.`}
    >
      {!trace ? (
        <Callout tone="warn" title="Run an analysis first" action={<Button size="sm" variant="primary" onClick={onGoRun}>Go to the overview</Button>}>
          Scenarios are tested against an analysis of this client. Earlier scenarios are still listed below.
        </Callout>
      ) : (
        <Card>
          <CardTitle icon={<MessageSquarePlus size={16} />} title="New scenario" hint="Describe it in your words, or start from a common one. The copilot opens beside the page and shows each step." />
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!text.trim()) return;
              ask(text.trim());
              setText("");
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="e.g. What if we move 20% from US stocks into short-term Treasuries?"
              aria-label="Describe a scenario"
              className="h-10 min-w-0 flex-1 rounded-lg border border-line/[0.14] bg-ink-900 px-3 text-sm text-ink-100 outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
            <Button type="submit" variant="primary" disabled={!text.trim()}>
              Test it
            </Button>
          </form>
          <div className="mt-4 grid gap-4 @2xl:grid-cols-3">
            {TEMPLATES.map((g) => (
              <div key={g.group}>
                <div className="label mb-1.5">{g.group}</div>
                <div className="flex flex-wrap gap-1.5">
                  {g.items.map(([label, prompt, edit]) => (
                    <AskCopilot key={label} prompt={prompt} edit={edit} context={ctx}>
                      {label}
                    </AskCopilot>
                  ))}
                </div>
              </div>
            ))}
          </div>
          {busy && (
            <p className="mt-3 flex items-center gap-2 text-xs text-ink-400" role="status">
              <Loader2 size={12} className="animate-spin" /> The copilot is testing it; the result appears below when it is done.
            </p>
          )}
        </Card>
      )}
      {error && <Callout tone="bad" title="Could not load the scenarios">{error}</Callout>}
      {!rows && !error && <div className="h-32 animate-pulse rounded-xl bg-line/[0.04]" />}
      {rows && rows.length === 0 && (
        <EmptyState icon={<FlaskConical size={20} />} title="No scenarios yet">
          Scenarios you test for {clientName} are saved here with their results.
        </EmptyState>
      )}
      {rows && rows.length > 0 && (
        <div className="space-y-3">
          <div className="text-xs text-ink-400">
            {rows.length} saved scenario{rows.length === 1 ? "" : "s"}, newest first
          </div>
          {(paged.pageItems ?? []).map((r) => (
            <ScenarioRow key={r.id} r={r} current={r.run_id === runId} onDelete={() => void deleteClientAI(clientId, r.id).then(load).catch((e) => setError((e as Error).message))} />
          ))}
          <Pager page={paged.page} pageSize={paged.pageSize} total={paged.total} onPage={paged.setPage} onPageSize={paged.setPageSize} sizes={[5, 10, 25]} noun="scenarios" />
        </div>
      )}
    </PageFrame>
  );
}
