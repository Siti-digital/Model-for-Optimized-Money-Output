import { clsx } from "clsx";
import { FileText, FlaskConical, MessagesSquare, ShieldCheck, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ActivityFeed } from "../components/ActivityFeed";
import { ActionCard } from "../components/ActionCard";
import { PageFrame } from "../components/PageFrame";
import { RunHistory, when } from "../components/RunHistory";
import { Callout, Card, CardTitle, EmptyState } from "../components/ui";
import { onCopilotDone, openCopilotSession } from "../lib/copilotBus";
import { clientActivity, listAuditPage, type Activity, type UIAction } from "../lib/firm";
import { Pager, usePaged, useServerPage } from "../components/Pager";

/* Everything done for a client, kept: every analysis with its full results, every change (who made it, the
   copilot's proposals and your decisions), the AI work and scenarios, documents and copilot conversations. */

const TASK: Record<string, string> = {
  narrate: "Explanation",
  review: "Second opinion",
  compliance: "Compliance check",
  ask: "Question",
  scenario: "Market scenario",
  whatif: "What-if",
};

type Filter = "all" | "changes" | "ai" | "documents";

export function HistoryStage({
  clientId,
  clientName,
  tab,
  onTab,
  activeRun,
  onOpenRun,
  onGo,
  onAction,
  refreshKey,
}: {
  clientId: string;
  clientName: string;
  tab: string;
  onTab: (t: string) => void;
  activeRun: string | null;
  onOpenRun: (id: string) => void;
  onGo: (page: "scenarios" | "result" | "client", tab?: string) => void;
  onAction: (a: UIAction) => void;
  refreshKey: number;
}) {
  const [act, setAct] = useState<Activity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const load = useCallback(() => {
    clientActivity(clientId)
      .then((a) => {
        setAct(a);
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [clientId]);
  useEffect(load, [load, refreshKey]);
  useEffect(() => onCopilotDone(load), [load]);

  // The activity log is paged by the server (it grows with every change); the smaller lists page in memory.
  const auditPage = useCallback(
    (offset: number, limit: number) => listAuditPage({ clientId, offset, limit, kind: filter === "all" ? undefined : filter }),
    [clientId, filter],
  );
  const log = useServerPage(auditPage, { size: 20, id: "activity", sizes: [10, 20, 50], reset: `${clientId}|${filter}`, refresh: act });
  const ai = usePaged(act?.ai, { size: 10, reset: clientId });
  const docs = usePaged(act?.documents, { size: 8, reset: clientId });
  const convs = usePaged(act?.conversations, { size: 15, reset: clientId });
  const pending = act?.actions.filter((a) => a.status === "pending") ?? [];

  return (
    <PageFrame
      page="history"
      tab={tab}
      onTab={onTab}
      tabExtras={{ analyses: { count: act?.runs.length }, conversations: { count: act?.conversations.length } }}
      description={`Everything done for ${clientName}: analyses with their full results, every change and who made it, AI work, documents and copilot conversations.`}
    >
      {error && <Callout tone="bad" title="Could not load the history">{error}</Callout>}
      {tab === "analyses" && <RunHistory clientId={clientId} activeRun={activeRun} onOpen={onOpenRun} refreshKey={refreshKey} title={`Analyses for ${clientName}`} />}

      {tab === "activity" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <Card>
            <CardTitle
              icon={<ShieldCheck size={16} />}
              title="Activity log"
              hint="Every change to the client's record, by whom and when. Copilot proposals show when they were proposed and when you decided."
              right={
                <div className="flex rounded-lg border border-line/[0.14] p-0.5 text-[12px]">
                  {(
                    [
                      ["all", "All"],
                      ["changes", "Changes"],
                      ["documents", "Documents"],
                    ] as [Filter, string][]
                  ).map(([k, l]) => (
                    <button key={k} type="button" onClick={() => setFilter(k)} className={clsx("rounded-md px-2 py-0.5", filter === k ? "bg-accent/10 font-medium text-accent" : "text-ink-400 hover:text-ink-100")}>
                      {l}
                    </button>
                  ))}
                </div>
              }
            />
            {log.error ? (
              <p className="text-sm text-bad">{log.error}</p>
            ) : !log.rows ? (
              <div className="h-40 animate-pulse rounded-xl bg-line/[0.04]" />
            ) : (
              <ActivityFeed rows={log.rows} />
            )}
            <Pager page={log.page} pageSize={log.pageSize} total={log.total} onPage={log.setPage} onPageSize={log.setPageSize} sizes={[10, 20, 50]} noun="entries" />
          </Card>
          <div className="space-y-5">
            {pending.length > 0 && (
              <Card>
                <CardTitle title="Waiting for your approval" hint="Changes the copilot proposed. Nothing changes until you approve." />
                <div className="space-y-2">
                  {pending.map((a) => (
                    <ActionCard key={a.id} initial={a} onAction={onAction} onDecided={load} />
                  ))}
                </div>
              </Card>
            )}
            <Card>
              <CardTitle icon={<Sparkles size={16} />} title="AI work" hint="Explanations, reviews, compliance checks and scenarios, saved with the analysis they read." />
              {!act ? (
                <div className="h-24 animate-pulse rounded-xl bg-line/[0.04]" />
              ) : act.ai.length === 0 ? (
                <p className="text-sm text-ink-400">None yet.</p>
              ) : (
                <ul className="divide-y divide-line/[0.05] text-[13px]">
                  {(ai.pageItems ?? []).map((r) => (
                    <li key={r.id}>
                      <button
                        type="button"
                        onClick={() => (r.task === "whatif" || r.task === "scenario" ? onGo("scenarios") : (onOpenRun(r.run_id), onGo("result", "ai")))}
                        className="flex w-full items-start gap-2 py-2 text-left hover:text-ink-100"
                      >
                        <span className="mt-0.5 shrink-0 text-eq">{r.task === "whatif" || r.task === "scenario" ? <FlaskConical size={13} /> : <Sparkles size={13} />}</span>
                        <span className="min-w-0 flex-1">
                          <span className="font-medium text-ink-100">{TASK[r.task] ?? r.task}</span>
                          {r.headline && <span className="block truncate text-[12px] text-ink-400">{r.headline}</span>}
                        </span>
                        <span className="shrink-0 text-xs text-ink-400">{when(r.created_at)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <Pager page={ai.page} pageSize={ai.pageSize} total={ai.total} onPage={ai.setPage} noun="results" />
            </Card>
            <Card>
              <CardTitle icon={<FileText size={16} />} title="Documents" hint="Statements and files kept with the client." />
              {!act ? null : act.documents.length === 0 ? (
                <p className="text-sm text-ink-400">None yet.</p>
              ) : (
                <ul className="space-y-1 text-[13px]">
                  {(docs.pageItems ?? []).map((d) => (
                    <li key={d.id} className="flex justify-between gap-2">
                      <button type="button" className="truncate text-left text-ink-200 hover:text-accent" onClick={() => onGo("client", "documents")}>
                        {d.name}
                      </button>
                      <span className="shrink-0 text-xs text-ink-400">{when(d.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
              <Pager page={docs.page} pageSize={docs.pageSize} total={docs.total} onPage={docs.setPage} noun="documents" />
            </Card>
          </div>
        </div>
      )}

      {tab === "conversations" && (
        <Card>
          <CardTitle icon={<MessagesSquare size={16} />} title="Copilot conversations" hint={`Conversations in which ${clientName} was the client on screen. Open one to read it or carry on.`} />
          {!act ? (
            <div className="h-24 animate-pulse rounded-xl bg-line/[0.04]" />
          ) : act.conversations.length === 0 ? (
            <EmptyState icon={<MessagesSquare size={20} />} title="No conversations yet">
              Ask the copilot something while this client is open (Ctrl+K).
            </EmptyState>
          ) : (
            <ul className="divide-y divide-line/[0.05]">
              {(convs.pageItems ?? []).map((c) => (
                <li key={c.id}>
                  <button type="button" onClick={() => openCopilotSession(c.id)} className="flex w-full items-center gap-3 py-2.5 text-left text-[13px] hover:text-ink-100">
                    <MessagesSquare size={14} className="shrink-0 text-ink-400" />
                    <span className="min-w-0 flex-1 truncate font-medium text-ink-100">{c.title || "Conversation"}</span>
                    <span className="shrink-0 text-xs text-ink-400">
                      {c.turns} message{c.turns === 1 ? "" : "s"} · {when(c.updated)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Pager page={convs.page} pageSize={convs.pageSize} total={convs.total} onPage={convs.setPage} noun="conversations" />
        </Card>
      )}
    </PageFrame>
  );
}
