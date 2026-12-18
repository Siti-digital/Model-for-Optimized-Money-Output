import { BookOpenText, Gavel, Mail, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { onCopilotDone } from "../lib/copilotBus";
import { listRunAI, type AIRow } from "../lib/firm";
import type { Trace } from "../lib/types";
import { AskCopilot } from "./AskCopilot";
import { when } from "./RunHistory";
import { Badge, Card, CardTitle } from "./ui";

/* Saved AI work on an analysis: the explanation, the second opinion and the compliance check. The copilot produces
   them (a button here opens it with the request) and saves each result with the analysis, so it is here after a
   reload and in the client's history. The engine decides; every AI number is checked against the run. */

export interface AICheck {
  verified: boolean;
  unmatched: string[];
}

export function Check({ c }: { c?: AICheck }) {
  if (!c) return null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
      <Badge tone={c.verified ? "good" : "warn"}>
        <ShieldCheck size={11} /> {c.verified ? "every number found in the run" : "numbers not found in the run"}
      </Badge>
      {!c.verified && <span className="text-ci">{c.unmatched.join(", ")}: treat these with care</span>}
    </div>
  );
}

const SEV: Record<string, "good" | "muted" | "warn" | "bad"> = { ok: "good", note: "muted", concern: "warn", serious: "bad" };

export interface Narr { answer: { headline?: string; steps?: { step: number; title: string; text: string; screen?: string }[]; watch_outs?: string[] }; check: AICheck }
export interface Review {
  answer: { verdict?: string; summary?: string; findings?: { area: string; severity: string; finding: string; evidence?: string }[]; conditions?: string[] };
  red_flags: string[];
  what_ifs: { asked: { kind: string; args: Record<string, unknown>; why?: string }; result: { what_if?: string; changed_vs_recommended_percent?: number | null; recommended_vs_current_percent?: number; error?: string } }[];
  check: AICheck;
  needs_human_review: boolean;
}
export interface Compliance { approve: boolean; rule_findings: { severity: string; rule: string; finding: string }[]; findings: { severity: string; rule: string; finding: string; fix?: string }[] }
export const REVIEW_VERDICT: Record<string, [string, "good" | "warn" | "bad"]> = {
  agree: ["Agrees", "good"],
  agree_with_conditions: ["Agrees, with conditions", "warn"],
  disagree: ["Disagrees", "bad"],
};

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="mt-1 rounded-lg border border-dashed border-line/15 px-3 py-3 text-[13px] leading-relaxed text-ink-400">{children}</p>;
}

export function NarrationView({ n, onGo }: { n: Narr; onGo?: (screen: string) => void }) {
  const a = n.answer;
  return (
    <div className="space-y-3 text-[13.5px] leading-relaxed text-ink-200">
      {a.headline && <p className="text-base text-ink-100">{a.headline}</p>}
      <ol className="space-y-2">
        {(a.steps ?? []).map((s) => (
          <li key={s.step} className="grid grid-cols-[28px_1fr] gap-2">
            <span className="num text-eq">{s.step}</span>
            <div>
              <span className="font-medium text-ink-100">{s.title}. </span>
              <span className="text-ink-300">{s.text}</span>
              {s.screen && onGo && (
                <button onClick={() => onGo(s.screen!)} className="ml-2 text-[11px] text-eq hover:underline">
                  see the evidence →
                </button>
              )}
            </div>
          </li>
        ))}
      </ol>
      {(a.watch_outs ?? []).length > 0 && (
        <div>
          <div className="label mb-1">Watch-outs</div>
          <ul className="list-disc space-y-1 pl-5 text-ink-300">
            {a.watch_outs!.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      <Check c={n.check} />
    </div>
  );
}

export function ReviewView({ r }: { r: Review }) {
  return (
    <div className="space-y-3 text-[13px] leading-relaxed text-ink-300">
      {r.needs_human_review && <p className="rounded-lg border border-bad/30 bg-bad/[0.07] px-3 py-2 text-bad">Needs human review before it goes to the client.</p>}
      {r.answer.summary && <p className="text-sm text-ink-100">{r.answer.summary}</p>}
      {r.red_flags.length > 0 && (
        <div>
          <div className="label mb-1">Red flags found by rules</div>
          <ul className="list-disc space-y-0.5 pl-5">{r.red_flags.map((f) => <li key={f}>{f}</li>)}</ul>
        </div>
      )}
      <ul className="space-y-1.5">
        {(r.answer.findings ?? []).map((f, i) => (
          <li key={i} className="flex items-start gap-2">
            <Badge tone={SEV[f.severity] ?? "muted"}>{f.severity}</Badge>
            <span>
              <span className="text-ink-100">{f.area}:</span> {f.finding}
              {f.evidence && <span className="text-ink-500"> ({f.evidence})</span>}
            </span>
          </li>
        ))}
      </ul>
      {r.what_ifs.length > 0 && (
        <div>
          <div className="label mb-1">What-ifs the reviewer asked the engine to run</div>
          <ul className="space-y-1">
            {r.what_ifs.map((w, i) => (
              <li key={i}>
                <span className="text-ink-100">{w.result.what_if ?? w.asked.kind}</span>
                {w.result.error ? (
                  <span className="text-bad"> — {w.result.error}</span>
                ) : w.result.changed_vs_recommended_percent != null ? (
                  <span>
                    {" "}
                    — {w.result.changed_vs_recommended_percent >= 0 ? "+" : ""}
                    {w.result.changed_vs_recommended_percent}% risk-adjusted spending against the recommendation
                  </span>
                ) : w.result.recommended_vs_current_percent != null ? (
                  <span> — the recommendation stays {w.result.recommended_vs_current_percent}% ahead of today's plan</span>
                ) : null}
                {w.asked.why && <div className="text-ink-500">{w.asked.why}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(r.answer.conditions ?? []).length > 0 && (
        <div>
          <div className="label mb-1">Conditions before it goes to the client</div>
          <ul className="list-disc space-y-0.5 pl-5">{r.answer.conditions!.map((c, i) => <li key={i}>{c}</li>)}</ul>
        </div>
      )}
      <Check c={r.check} />
    </div>
  );
}

export function ComplianceView({ c }: { c: Compliance }) {
  return (
    <div className="space-y-2 text-[13px] text-ink-300">
      <Badge tone={c.approve ? "good" : "bad"}>{c.approve ? "No problems found" : "Changes needed before client use"}</Badge>
      {[...(c.rule_findings ?? []), ...(c.findings ?? [])]
        .filter((f) => f.severity !== "ok")
        .map((f, i) => (
          <div key={i} className="flex items-start gap-2">
            <Badge tone={SEV[f.severity] ?? "muted"}>{f.severity}</Badge>
            <span>
              <span className="text-ink-100">{f.rule}:</span> {f.finding}
              {"fix" in f && f.fix ? <span className="text-ink-500"> Fix: {String(f.fix)}</span> : null}
            </span>
          </div>
        ))}
      <p className="text-[11px] text-ink-500">An AI review is not a substitute for a registered principal's approval.</p>
    </div>
  );
}

/** Saved AI results of one analysis, refreshed whenever the copilot finishes a turn. */
export function useRunAI(runId: string | null | undefined) {
  const [rows, setRows] = useState<AIRow[] | null>(null);
  const load = useCallback(() => {
    if (!runId) return setRows([]);
    listRunAI(runId)
      .then(setRows)
      .catch(() => setRows([]));
  }, [runId]);
  useEffect(load, [load]);
  useEffect(() => onCopilotDone(load), [load]);
  return rows;
}

function latest<T>(rows: AIRow[] | null, task: string): { row: AIRow; value: T } | null {
  const r = rows?.find((x) => x.task === task && x.status === "done" && x.result);
  return r ? { row: r, value: r.result as T } : null;
}

/** The Recommendation page's AI review tab. */
export function RunAIReview({ trace, runId, onGo }: { trace: Trace; runId: string | null; onGo?: (screen: string) => void }) {
  const rows = useRunAI(runId);
  const narr = latest<Narr>(rows, "narrate");
  const rev = latest<Review>(rows, "review");
  const comp = latest<Compliance>(rows, "compliance");
  const name = trace.inputs.persona.name || "the client";
  const v = rev ? REVIEW_VERDICT[rev.value.answer.verdict ?? ""] : undefined;
  const stamp = (r?: AIRow) => (r ? <span className="text-xs text-ink-400">Saved {when(r.created_at)}</span> : null);
  return (
    <>
      <p className="text-[13px] text-ink-400">
        The copilot reads this analysis with a local AI model. It never decides: the engine does. Every number it writes is checked against the run. Results are saved with the
        analysis.
      </p>
      <div className="grid gap-5 @4xl:grid-cols-2">
        <Card>
          <CardTitle
            icon={<BookOpenText size={16} />}
            title="How this plan was built"
            hint="A plain-English explanation of every step, with a link to its evidence."
            right={stamp(narr?.row)}
          />
          {narr ? <NarrationView n={narr.value} onGo={onGo} /> : <Empty>No explanation yet.</Empty>}
          <div className="mt-3">
            <AskCopilot prompt={`Explain how ${name}'s recommendation was built, step by step, in plain words`}>{narr ? "Explain again" : "Explain this plan"}</AskCopilot>
          </div>
        </Card>
        <Card>
          <CardTitle
            icon={<Gavel size={16} />}
            title="Second opinion"
            hint="An AI reviewer playing a senior advisor works through a checklist, starting from red flags found by rules, and may ask the engine for what-ifs."
            right={rev ? <Badge tone={v?.[1] ?? "muted"}>{v?.[0] ?? rev.value.answer.verdict}</Badge> : undefined}
          />
          {rev ? <ReviewView r={rev.value} /> : <Empty>No review yet.</Empty>}
          <div className="mt-3 flex items-center justify-between gap-2">
            <AskCopilot prompt="Review this recommendation critically: red flags, and the questions I should ask before presenting it">
              {rev ? "Review again" : "Get a second opinion"}
            </AskCopilot>
            {stamp(rev?.row)}
          </div>
        </Card>
      </div>
      <Card>
        <CardTitle icon={<Mail size={16} />} title="Compliance check of the client report" hint="Phrase checks for promises and missing disclosures, then an AI review for balance." right={stamp(comp?.row)} />
        {comp ? <ComplianceView c={comp.value} /> : <Empty>The client report has not been checked yet.</Empty>}
        <div className="mt-3">
          <AskCopilot prompt="Check the client report of this analysis for compliance">{comp ? "Check again" : "Check the client report"}</AskCopilot>
        </div>
      </Card>
    </>
  );
}
