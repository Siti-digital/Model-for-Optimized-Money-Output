import { GoalGapCallout } from "../components/GoalGap";
import { clsx } from "clsx";
import { ArrowRight, BellRing, FlaskConical, History, Loader2, NotebookPen, Play, Wallet, Zap } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActionCard } from "../components/ActionCard";
import { ActivityFeed } from "../components/ActivityFeed";
import { AskCopilot } from "../components/AskCopilot";
import { when } from "../components/RunHistory";
import { Badge, Button, Callout, Card, CardTitle, PageHeader } from "../components/ui";
import { onCopilotDone } from "../lib/copilotBus";
import { clientActivity, patchClient, type Activity, type ClientRow, type UIAction } from "../lib/firm";
import { pct, usd, usdCompact } from "../lib/format";
import type { PageKey } from "../lib/nav";
import type { Inputs, Trace } from "../lib/types";
import { attentionOf } from "./ClientsStage";
import { OutcomeStats, VerdictHero } from "./ResultStage";

/* The client's workspace home: who they are, what they hold, the latest recommendation, what needs attention, the
   advisor's notes and the latest activity, with the next step one click away. */

function Notes({ client, onSaved }: { client: ClientRow; onSaved: () => void }) {
  const [text, setText] = useState(client.notes ?? "");
  const [state, setState] = useState<"idle" | "pending" | "saving" | "saved" | "error">("idle");
  const saved = useRef(client.notes ?? "");
  useEffect(() => {
    setText(client.notes ?? "");
    saved.current = client.notes ?? "";
    setState("idle");
  }, [client.id, client.notes]);
  useEffect(() => {
    if (text === saved.current) return;
    setState("pending");
    const t = setTimeout(() => {
      setState("saving");
      patchClient(client.id, { notes: text })
        .then(() => {
          saved.current = text;
          setState("saved");
          onSaved();
        })
        .catch(() => setState("error"));
    }, 800);
    return () => clearTimeout(t);
  }, [text, client.id, onSaved]);
  return (
    <Card>
      <CardTitle
        icon={<NotebookPen size={16} />}
        title="Advisor notes"
        right={
          <span className={clsx("text-xs", state === "error" ? "text-bad" : "text-ink-400")}>
            {state === "pending" || state === "saving" ? "Saving…" : state === "saved" ? "Saved" : state === "error" ? "Not saved" : ""}
          </span>
        }
      />
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={5}
        placeholder="Goals, constraints, what was agreed at the last meeting…"
        aria-label="Advisor notes"
        className="w-full resize-y rounded-lg border border-line/[0.12] bg-ink-900 px-3 py-2 text-[13px] leading-relaxed text-ink-100 outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
      />
    </Card>
  );
}

function PortfolioTable({ inputs, trace }: { inputs: Inputs; trace: Trace | null }) {
  const names = useMemo(() => new Map(inputs.products.map((p) => [p.id, p.name])), [inputs.products]);
  const total = inputs.persona.current_portfolio.reduce((s, h) => s + h.value, 0);
  const rows = useMemo(() => {
    if (trace) {
      const best = trace.optimizer.candidates.find((c) => c.id === trace.recommendation.best_id);
      const cur = trace.inputs.current_weights;
      const prop = best?.weights ?? {};
      const ids = [...new Set([...Object.keys(cur), ...Object.keys(prop)])].filter((k) => (cur[k] ?? 0) >= 0.005 || (prop[k] ?? 0) >= 0.005);
      return ids.map((id) => ({ id, now: cur[id] ?? 0, next: prop[id] ?? 0 })).sort((a, b) => b.next + b.now - (a.next + a.now));
    }
    const by = new Map<string, number>();
    for (const h of inputs.persona.current_portfolio) by.set(h.product_id, (by.get(h.product_id) ?? 0) + h.value);
    return [...by.entries()].map(([id, v]) => ({ id, now: total ? v / total : 0, next: null as number | null })).sort((a, b) => b.now - a.now);
  }, [trace, inputs, total]);
  return (
    <Card>
      <CardTitle
        icon={<Wallet size={16} />}
        title={trace ? "Current and proposed portfolio" : "Current portfolio"}
        hint={trace ? "Share of the portfolio in each product, today and in the recommended plan." : `${usd(total)} in ${inputs.persona.current_portfolio.length} holdings across ${new Set(inputs.persona.current_portfolio.map((h) => h.product_id)).size} products and their accounts.`}
      />
      {rows.length === 0 ? (
        <p className="text-sm text-ink-400">No holdings yet. Add them on the Holdings tab, or attach a statement in the copilot.</p>
      ) : (
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-line/[0.08] text-left text-xs text-ink-400">
              <th className="py-1.5 pr-2 font-medium">Product</th>
              <th className="px-2 py-1.5 text-right font-medium text-ci">Today</th>
              {trace && <th className="px-2 py-1.5 text-right font-medium text-best">Proposed</th>}
              {trace && <th className="py-1.5 pl-2 text-right font-medium">Change</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const d = r.next == null ? 0 : r.next - r.now;
              return (
                <tr key={r.id} className="border-b border-line/[0.04] last:border-0">
                  <td className="py-1.5 pr-2">
                    <span className="font-medium text-ink-100">{r.id}</span> <span className="text-ink-400">{names.get(r.id)}</span>
                  </td>
                  <td className="num px-2 py-1.5 text-right">{r.now ? pct(r.now) : "–"}</td>
                  {trace && <td className="num px-2 py-1.5 text-right text-ink-100">{r.next ? pct(r.next) : "–"}</td>}
                  {trace && <td className={clsx("num whitespace-nowrap py-1.5 pl-2 text-right", Math.abs(d) < 0.005 ? "text-ink-500" : d > 0 ? "text-good" : "text-bad")}>{Math.abs(d) < 0.005 ? "–" : `${d > 0 ? "+" : ""}${Math.round(d * 100)} pts`}</td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}

export function ClientOverviewStage({
  client,
  inputs,
  trace,
  loading,
  progress,
  dirty,
  canRun,
  onRun,
  onQuickRun,
  onGo,
  onAction,
  refreshKey,
  onChanged,
}: {
  client: ClientRow;
  inputs: Inputs;
  trace: Trace | null;
  loading: boolean;
  progress: React.ReactNode;
  dirty: boolean;
  canRun: boolean;
  onRun: () => void;
  onQuickRun: () => void;
  onGo: (p: PageKey, tab?: string) => void;
  onAction: (a: UIAction) => void;
  refreshKey: number;
  onChanged: () => void;
}) {
  const [act, setAct] = useState<Activity | null>(null);
  const load = useCallback(() => {
    clientActivity(client.id)
      .then(setAct)
      .catch(() => undefined);
  }, [client.id]);
  useEffect(load, [load, refreshKey]);
  useEffect(() => onCopilotDone(load), [load]);
  const p = inputs.persona;
  const total = p.current_portfolio.reduce((s, h) => s + h.value, 0);
  const pending = act?.actions.filter((a) => a.status === "pending") ?? [];
  const attention = attentionOf({ ...client, pending_actions: 0 });
  const scenarios = act?.ai.filter((r) => r.task === "whatif" || r.task === "scenario").slice(0, 4) ?? [];
  const facts = [
    `Age ${p.age}`,
    `retires at ${p.retirement_age}`,
    `plans to ${p.horizon_age}`,
    p.state,
    p.filing_status === "married_joint" ? "married, filing jointly" : "single",
  ].join(" · ");

  return (
    <div>
      <PageHeader
        eyebrow="Client overview"
        title={client.name}
        actions={
          <>
            <AskCopilot prompt={`Summarise ${client.name}'s situation and the latest recommendation for a client meeting`} variant="button">
              Meeting summary
            </AskCopilot>
            <Button variant="secondary" onClick={() => onGo("client", "household")}>
              Edit profile
            </Button>
          </>
        }
      >
        {facts}
      </PageHeader>

      <div className="mb-5 grid grid-cols-2 gap-3 @2xl:grid-cols-4">
        {[
          ["Invested today", usd(total), `${p.current_portfolio.length} holdings`],
          ["Spending need", `${usdCompact(p.annual_spending_real)}/yr`, "after tax, today's dollars"],
          ["Risk profile", client.risk_profile ?? "–", `volatility cap ${pct(trace?.inputs.persona.max_volatility ?? p.max_volatility, 1)}`],
          [
            "Latest analysis",
            client.last_run ? (client.last_run.summary?.verdict === "switch" ? "Switch" : client.last_run.summary?.verdict === "retain" ? "Keep current" : client.last_run.status === "done" ? "No plan meets target" : client.last_run.status) : "None yet",
            client.last_run ? when(client.last_run.created_at) : "run one to get a recommendation",
          ],
        ].map(([k, v, sub]) => (
          <div key={k} className="card px-4 py-3">
            <div className="text-xs text-ink-400">{k}</div>
            <div className="num truncate text-lg font-semibold text-ink-100">{v}</div>
            <div className="truncate text-[11.5px] text-ink-400">{sub}</div>
          </div>
        ))}
      </div>

      {loading && <div className="mb-5">{progress}</div>}

      {!trace && !loading && (
        <Callout
          tone="accent"
          className="mb-5"
          title={client.n_runs ? "No finished analysis to show" : `${client.name} has not been analysed yet`}
          action={
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={onQuickRun} disabled={!canRun}>
                <Zap size={14} /> Quick (500 futures)
              </Button>
              <Button variant="primary" onClick={onRun} disabled={!canRun}>
                <Play size={14} /> Run the analysis
              </Button>
            </div>
          }
        >
          The analysis tests over a thousand plans against keeping today's portfolio, after every fee, tax and exit charge. Check the profile first, or ask the copilot to{" "}
          <AskCopilot prompt={`Check ${client.name}'s profile for problems before I run the analysis`} variant="link">
            check it for problems
          </AskCopilot>
          .
        </Callout>
      )}

      {trace && (
        <div className="mb-5 space-y-4">
          {dirty && !loading && (
            <Callout tone="warn" title="The profile changed since this analysis" action={<Button size="sm" variant="primary" onClick={onRun} disabled={!canRun}>Re-run</Button>}>
              The recommendation below is from the previous inputs.
            </Callout>
          )}
          <VerdictHero
            trace={trace}
            compact
            action={
              <>
                <Button variant="primary" onClick={() => onGo("result", "summary")}>
                  Open the recommendation <ArrowRight size={14} />
                </Button>
                <Button variant="secondary" onClick={() => onGo("scenarios")}>
                  <FlaskConical size={14} /> Test a scenario
                </Button>
              </>
            }
          />
          <GoalGapCallout trace={trace} compact />
          <OutcomeStats trace={trace} />
        </div>
      )}

      <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-5">
          <PortfolioTable inputs={inputs} trace={trace} />
          <Card>
            <CardTitle
              icon={<FlaskConical size={16} />}
              title="Recent scenarios"
              right={
                <button type="button" onClick={() => onGo("scenarios")} className="text-xs font-medium text-accent hover:underline">
                  All scenarios
                </button>
              }
            />
            {scenarios.length === 0 ? (
              <p className="text-sm text-ink-400">None yet. {trace ? "Test a change to the plan from the What-if page." : ""}</p>
            ) : (
              <ul className="divide-y divide-line/[0.05] text-[13px]">
                {scenarios.map((s) => (
                  <li key={s.id} className="flex items-center gap-2 py-1.5">
                    <span className="min-w-0 flex-1 truncate text-ink-200">{s.headline}</span>
                    <span className="shrink-0 text-xs text-ink-400">{when(s.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <div className="min-w-0 space-y-5">
          {(pending.length > 0 || attention.length > 0) && (
            <Card>
              <CardTitle icon={<BellRing size={16} />} title="Needs attention" />
              {attention.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {attention.map((a) => (
                    <Badge key={a} tone="warn">
                      {a}
                    </Badge>
                  ))}
                </div>
              )}
              <div className="space-y-2">
                {pending.map((a) => (
                  <ActionCard
                    key={a.id}
                    initial={a}
                    onAction={onAction}
                    onDecided={() => {
                      load();
                      onChanged();
                    }}
                  />
                ))}
              </div>
            </Card>
          )}
          <Notes client={client} onSaved={onChanged} />
          <Card>
            <CardTitle
              icon={<History size={16} />}
              title="Recent activity"
              right={
                <button type="button" onClick={() => onGo("history", "activity")} className="text-xs font-medium text-accent hover:underline">
                  Full history
                </button>
              }
            />
            {!act ? (
              <div className="flex items-center gap-2 text-sm text-ink-400">
                <Loader2 size={14} className="animate-spin" /> Loading…
              </div>
            ) : (
              <ActivityFeed rows={act.audit} max={6} />
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
