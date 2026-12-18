import { clsx } from "clsx";
import { Bot, Cog, UserRound } from "lucide-react";
import type { AuditRow } from "../lib/firm";
import { when } from "./RunHistory";

/* Who did what and when, in plain words: the advisor in the app, the copilot, or the system. */

const TEXT: Record<string, string> = {
  "client.create": "added the client",
  "client.update": "updated the profile",
  "client.delete": "deleted a client",
  "run.start": "started an analysis",
  "run.update": "renamed an analysis",
  "run.delete": "deleted an analysis",
  "action.propose": "proposed a change",
  "action.done": "approved a change",
  "action.declined": "declined a change",
  "action.failed": "approved a change that could not be done",
  "document.add": "added a document",
  "document.remove": "removed a document",
  "ai.delete": "deleted a saved scenario",
};

const FIELD: Record<string, string> = {
  persona: "",
  current_portfolio: "holdings",
  annual_spending_real: "spending",
  risk_answers: "risk answers",
  products: "products",
  policy: "investment policy",
  settings: "settings",
  social_security_fra_benefit: "Social Security",
  min_success_probability: "success target",
  max_volatility: "volatility cap",
};

export function describeAudit(r: AuditRow): { who: string; text: string; extra?: string } {
  const who = r.actor === "assistant" ? "Copilot" : r.actor === "system" ? "System" : "Advisor";
  const d = r.detail ?? {};
  let extra: string | undefined;
  if (typeof d.title === "string") extra = d.title;
  else if (typeof d.name === "string") extra = d.name;
  else if (Array.isArray(d.changed)) {
    const f = (d.changed as string[]).map((k) => FIELD[k] ?? k.replace(/_/g, " ")).filter(Boolean);
    extra = [...new Set(f)].slice(0, 5).join(", ");
  }
  return { who, text: TEXT[r.action] ?? r.action.replace(/[._]/g, " "), extra };
}

export function ActivityFeed({ rows, max, showClient }: { rows: AuditRow[]; max?: number; showClient?: (id: string | null) => string | undefined }) {
  const list = max ? rows.slice(0, max) : rows;
  if (list.length === 0) return <p className="text-sm text-ink-400">Nothing yet.</p>;
  return (
    <ul className="divide-y divide-line/[0.05] text-[13px]">
      {list.map((r) => {
        const d = describeAudit(r);
        const client = showClient?.(r.client_id);
        return (
          <li key={r.id} className="flex items-start gap-2.5 py-2">
            <span className={clsx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full", r.actor === "assistant" ? "bg-accent/10 text-accent" : "bg-line/[0.06] text-ink-400")}>
              {r.actor === "assistant" ? <Bot size={11} /> : r.actor === "system" ? <Cog size={11} /> : <UserRound size={11} />}
            </span>
            <span className="min-w-0 flex-1 text-ink-300">
              <span className="font-medium text-ink-100">{d.who}</span> {d.text}
              {client && <span className="text-ink-400"> · {client}</span>}
              {d.extra && <span className="block truncate text-[12px] text-ink-400">{d.extra}</span>}
            </span>
            <span className="shrink-0 text-xs text-ink-400">{when(r.ts)}</span>
          </li>
        );
      })}
    </ul>
  );
}
