import { useCallback, useEffect, useMemo, useState } from "react";
import { clsx } from "clsx";
import { Archive, ArchiveRestore, ArrowDown, ArrowUp, ClipboardList, FileText, Plus, Search, Sparkles, Trash2, Users } from "lucide-react";
import { ActivityFeed } from "../components/ActivityFeed";
import { AskCopilot } from "../components/AskCopilot";
import { PageFrame } from "../components/PageFrame";
import { VerdictBadge, when } from "../components/RunHistory";
import { Badge, Button, Callout, Card, CardTitle, Drawer, EmptyState, IconButton, SelectField } from "../components/ui";
import { createClient, deleteClient, listAuditPage, listClients, patchClient, type ClientRow } from "../lib/firm";
import { Pager, usePaged, useServerPage } from "../components/Pager";
import { pct, usdCompact } from "../lib/format";
import type { PersonaInfo } from "../lib/types";

/* The client book: every household the firm advises. Search, filter and sort; see at a glance each client's money,
   risk profile, last analysis and what needs attention (changes waiting for approval, never analysed, a failed
   analysis). Clicking a client opens their workspace. */

type Segment = "all" | "attention" | "never" | "switch";
type SortKey = "name" | "value" | "activity" | "risk";

function lastActivity(c: ClientRow): string {
  const a = [c.updated_at, c.last_run?.created_at].filter(Boolean) as string[];
  return a.sort().at(-1) ?? c.updated_at;
}
export function attentionOf(c: ClientRow): string[] {
  const out: string[] = [];
  if (c.pending_actions) out.push(`${c.pending_actions} change${c.pending_actions === 1 ? "" : "s"} to approve`);
  if (!c.n_runs) out.push("never analysed");
  else if (c.last_run && (c.last_run.status === "error" || c.last_run.status === "interrupted")) out.push("analysis failed");
  else if (c.profile_changed) out.push("profile changed");
  if (!c.n_holdings) out.push("no holdings");
  return out;
}
export const riskLabel = (r?: string | null) => (!r ? "–" : r === "Advisor-set limits" ? "Set by advisor" : r);
const RISK_ORDER = ["Conservative", "Moderately conservative", "Moderate", "Moderately aggressive", "Aggressive"];

export function NewClientDrawer({ open, onClose, templates, onCreated }: { open: boolean; onClose: () => void; templates: PersonaInfo[]; onCreated: (c: ClientRow) => void }) {
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) {
      setName("");
      setNotes("");
      setError(null);
      setTemplate(templates[0]?.id ?? "");
    }
  }, [open, templates]);
  const submit = async () => {
    if (!name.trim()) return setError("Enter the client's name.");
    setBusy(true);
    setError(null);
    try {
      onCreated(await createClient({ name: name.trim(), template: template || undefined, notes }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="New client"
      subtitle="Start from a sample profile, then complete the household, income, risk and holdings."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => void submit()} disabled={busy}>
            {busy ? "Adding…" : "Add client"}
          </Button>
        </div>
      }
    >
      <div className="space-y-4 p-5">
        <label className="block">
          <span className="text-[13px] font-medium text-ink-300">Client or household name</span>
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void submit()}
            placeholder="e.g. Maria and Luis Lopez"
            className="mt-1.5 w-full rounded-lg border border-line/[0.14] bg-ink-900 px-2.5 py-2 text-sm text-ink-100 outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
          />
        </label>
        <SelectField
          label="Start from"
          value={template}
          options={templates.map((t) => ({ value: t.id, label: t.name }))}
          onChange={setTemplate}
          hint="Every field can be changed afterwards. Holdings can be imported from a statement on the client page or by the copilot."
        />
        <label className="block">
          <span className="text-[13px] font-medium text-ink-300">Notes</span>
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={4}
            placeholder="Meeting notes, goals, constraints"
            className="mt-1.5 w-full resize-y rounded-lg border border-line/[0.14] bg-ink-900 px-2.5 py-2 text-sm text-ink-100 outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
          />
        </label>
        {error && <p className="text-sm text-bad">{error}</p>}
        <Callout tone="muted" icon={<Sparkles size={15} />}>
          Or ask the copilot: “Add Maria Lopez, 62, married, Florida, retiring at 65, spending $70,000; here is her statement.”
        </Callout>
      </div>
    </Drawer>
  );
}

export function ClientsStage({
  currentClient,
  templates,
  refreshKey,
  onOpenClient,
  onOpenRun,
}: {
  currentClient: string | null;
  templates: PersonaInfo[];
  refreshKey: number;
  onOpenClient: (id: string, page?: "overview" | "client", tab?: string) => void;
  onOpenRun: (runId: string) => void;
}) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"active" | "archived" | "all">("active");
  const [segment, setSegment] = useState<Segment>("all");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "activity", dir: -1 });
  const [rows, setRows] = useState<ClientRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [confirmDel, setConfirmDel] = useState<string | null>(null);
  const [bump, setBump] = useState(0);
  const load = useCallback(() => {
    listClients(q, status)
      .then((r) => {
        setRows(r);
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [q, status]);
  useEffect(() => {
    const t = setTimeout(load, q ? 200 : 0);
    return () => clearTimeout(t);
  }, [load, q, refreshKey, bump]);
  const auditPage = useCallback((offset: number, limit: number) => listAuditPage({ offset, limit }), []);
  const feed = useServerPage(auditPage, { size: 10, refresh: `${refreshKey}.${bump}` });

  const stats = useMemo(() => {
    if (!rows) return null;
    const active = rows.filter((r) => r.status === "active");
    return {
      n: active.length,
      aum: active.reduce((s, r) => s + (r.total_value ?? 0), 0),
      attention: active.filter((r) => attentionOf(r).length > 0).length,
      pending: active.reduce((s, r) => s + (r.pending_actions ?? 0), 0),
      switch: active.filter((r) => r.last_run?.summary?.verdict === "switch").length,
    };
  }, [rows]);

  const shown = useMemo(() => {
    if (!rows) return null;
    let r = rows;
    if (segment === "attention") r = r.filter((c) => attentionOf(c).length > 0);
    if (segment === "never") r = r.filter((c) => !c.n_runs);
    if (segment === "switch") r = r.filter((c) => c.last_run?.summary?.verdict === "switch");
    const key = (c: ClientRow): string | number =>
      sort.key === "name" ? c.name.toLowerCase() : sort.key === "value" ? c.total_value ?? 0 : sort.key === "risk" ? RISK_ORDER.indexOf(c.risk_profile ?? "") : lastActivity(c);
    return [...r].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * sort.dir);
  }, [rows, segment, sort]);
  const names = useMemo(() => new Map((rows ?? []).map((r) => [r.id, r.name])), [rows]);
  const paged = usePaged(shown, { size: 25, id: "clients", sizes: [10, 25, 50, 100], reset: `${q}|${segment}|${status}|${sort.key}|${sort.dir}` });

  const head = (k: SortKey, label: string, right = false, wideOnly = false) => (
    <th className={clsx("whitespace-nowrap px-3 py-2 font-medium", right && "text-right", wideOnly && "hidden @5xl:table-cell")}>
      <button
        type="button"
        onClick={() => setSort((s) => (s.key === k ? { key: k, dir: (s.dir * -1) as 1 | -1 } : { key: k, dir: k === "name" ? 1 : -1 }))}
        className={clsx("inline-flex items-center gap-1 hover:text-ink-100", sort.key === k && "text-ink-100")}
      >
        {label}
        {sort.key === k && (sort.dir === 1 ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
      </button>
    </th>
  );

  return (
    <PageFrame
      page="clients"
      description="Every household you advise, with its money, risk profile, latest analysis and what needs your attention. Open a client to work on their plan."
      actions={
        <>
          <AskCopilot prompt="Which clients need my attention this week, and why?" variant="button">
            What needs attention?
          </AskCopilot>
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={15} /> New client
          </Button>
        </>
      }
    >
      {stats && (
        <div className="grid grid-cols-2 gap-3 @2xl:grid-cols-4">
          {[
            ["Active clients", String(stats.n), undefined],
            ["Assets in the book", usdCompact(stats.aum), undefined],
            ["Need attention", String(stats.attention), stats.pending ? `${stats.pending} change${stats.pending === 1 ? "" : "s"} to approve` : undefined],
            ["Recommended to switch", String(stats.switch), "by their latest analysis"],
          ].map(([k, v, sub]) => (
            <div key={k} className="card px-4 py-3">
              <div className="text-xs text-ink-400">{k}</div>
              <div className="num text-xl font-semibold text-ink-100">{v}</div>
              {sub && <div className="text-[11.5px] text-ink-400">{sub}</div>}
            </div>
          ))}
        </div>
      )}
      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line/[0.07] p-3">
          <div className="relative min-w-[220px] flex-1">
            <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search clients by name"
              aria-label="Search clients"
              className="h-9 w-full rounded-lg border border-line/[0.14] bg-ink-900 pl-8 pr-3 text-sm text-ink-100 outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </div>
          <div className="flex rounded-lg border border-line/[0.14] p-0.5 text-[13px]" role="group" aria-label="Show">
            {(
              [
                ["all", "All"],
                ["attention", "Needs attention"],
                ["never", "Not analysed"],
                ["switch", "Switch recommended"],
              ] as [Segment, string][]
            ).map(([k, l]) => (
              <button key={k} type="button" onClick={() => setSegment(k)} className={clsx("rounded-md px-2.5 py-1", segment === k ? "bg-accent/10 font-medium text-accent" : "text-ink-400 hover:text-ink-100")}>
                {l}
              </button>
            ))}
          </div>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value as typeof status)}
            aria-label="Status"
            className="h-9 rounded-lg border border-line/[0.14] bg-ink-900 px-2 text-[13px] text-ink-200 outline-none focus:border-accent"
          >
            <option value="active">Active</option>
            <option value="archived">Archived</option>
            <option value="all">Active and archived</option>
          </select>
        </div>
        {error && (
          <div className="p-3">
            <Callout tone="bad" title="The client database is not reachable" action={<Button size="sm" variant="secondary" onClick={load}>Try again</Button>}>
              {error}
            </Callout>
          </div>
        )}
        {!shown && !error && <div className="m-3 h-40 animate-pulse rounded-xl bg-line/[0.04]" />}
        {shown && shown.length === 0 && (
          <div className="p-6">
            <EmptyState
              icon={<Users size={20} />}
              title={q || segment !== "all" ? "No client matches" : status === "archived" ? "No archived clients" : "No clients yet"}
              action={
                status === "active" && !q && segment === "all" ? (
                  <Button variant="primary" onClick={() => setAdding(true)}>
                    <Plus size={15} /> New client
                  </Button>
                ) : undefined
              }
            >
              {status === "active" && !q && segment === "all" && "Add your first client, or ask the copilot to add one from a statement."}
            </EmptyState>
          </div>
        )}
        {shown && shown.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[700px] text-left text-[13px]">
              <thead>
                <tr className="border-b border-line/[0.08] text-xs text-ink-400">
                  {head("name", "Client")}
                  {head("risk", "Risk profile", false, true)}
                  {head("value", "Portfolio", true)}
                  <th className="whitespace-nowrap px-3 py-2 font-medium">Latest analysis</th>
                  <th className="hidden whitespace-nowrap px-3 py-2 text-right font-medium @5xl:table-cell" title="Annualised return a year, after fees: today's portfolio → recommended plan">
                    Return / yr
                  </th>
                  <th className="whitespace-nowrap px-3 py-2 text-right font-medium" title="Chance the money lasts: today's portfolio → recommended plan">
                    Chance money lasts
                  </th>
                  <th className="whitespace-nowrap px-3 py-2 font-medium">Needs attention</th>
                  {head("activity", "Last activity", false, true)}
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {(paged.pageItems ?? []).map((c) => {
                  const lr = c.last_run;
                  const s = lr?.summary;
                  const att = attentionOf(c);
                  return (
                    <tr
                      key={c.id}
                      className={clsx("group cursor-pointer border-b border-line/[0.05] last:border-0 hover:bg-line/[0.03]", c.id === currentClient && "bg-accent/[0.05]")}
                      onClick={() => onOpenClient(c.id, "overview")}
                    >
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-2.5">
                          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-eq/10 text-xs font-semibold text-eq">
                            {c.name
                              .split(/[\s,]+/)
                              .filter(Boolean)
                              .slice(0, 2)
                              .map((w) => w[0])
                              .join("")
                              .toUpperCase()}
                          </span>
                          <span className="min-w-0">
                            <span className="block max-w-[240px] truncate font-medium text-ink-100" title={c.name}>{c.name}</span>
                            <span className="block text-xs text-ink-400">
                              {[c.age && `Age ${c.age}`, c.retirement_age && `retires ${c.retirement_age}`, c.state].filter(Boolean).join(" · ")}
                              {c.risk_profile && <span className="@5xl:hidden"> · {riskLabel(c.risk_profile)}</span>}
                              {c.status === "archived" && " · archived"}
                            </span>
                          </span>
                        </div>
                      </td>
                      <td className="hidden px-3 py-2.5 text-ink-300 @5xl:table-cell">{riskLabel(c.risk_profile)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right">
                        <span className="num text-ink-100">{c.total_value ? usdCompact(c.total_value) : "–"}</span>
                        {c.n_holdings ? <span className="block text-xs text-ink-400">{c.n_holdings} holdings</span> : null}
                      </td>
                      <td className="px-3 py-2.5">
                        {lr ? (
                          <span className="flex flex-col items-start gap-0.5">
                            <VerdictBadge r={{ status: lr.status as never, summary: s ?? null }} />
                            <span className="text-xs text-ink-400">{when(lr.created_at)}</span>
                          </span>
                        ) : (
                          <span className="text-xs text-ink-400">None yet</span>
                        )}
                      </td>
                      <td className="num hidden whitespace-nowrap px-3 py-2.5 text-right text-ink-300 @5xl:table-cell">
                        {s?.return != null ? (
                          <>
                            {s.return_current != null && (
                              <>
                                {pct(s.return_current, 1)} <span className="text-ink-500">→</span>{" "}
                              </>
                            )}
                            <span className="text-ink-100">{pct(s.return, 1)}</span>
                          </>
                        ) : (
                          "–"
                        )}
                      </td>
                      <td className="num whitespace-nowrap px-3 py-2.5 text-right text-ink-300">
                        {s?.success != null ? (
                          <>
                            {pct(s.success_current ?? 0)} <span className="text-ink-500">→</span> <span className="text-ink-100">{pct(s.success)}</span>
                          </>
                        ) : (
                          "–"
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        {att.length ? (
                          <span className="flex flex-col items-start gap-0.5">
                            {att.slice(0, 2).map((a) => (
                              <Badge key={a} className="whitespace-nowrap" tone={a.includes("approve") || a.includes("failed") ? "warn" : "muted"}>
                                {a}
                              </Badge>
                            ))}
                          </span>
                        ) : (
                          <span className="text-xs text-ink-500">–</span>
                        )}
                      </td>
                      <td className="hidden whitespace-nowrap px-3 py-2.5 text-xs text-ink-400 @5xl:table-cell">{when(lastActivity(c))}</td>
                      <td className="px-3 py-2.5 text-right" onClick={(e) => e.stopPropagation()}>
                        {confirmDel === c.id ? (
                          <span className="inline-flex items-center gap-1.5 text-xs">
                            <span className="text-bad">Delete permanently?</span>
                            <Button size="sm" variant="danger" onClick={() => void deleteClient(c.id).then(() => { setConfirmDel(null); setBump((x) => x + 1); })}>
                              Delete
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setConfirmDel(null)}>
                              Cancel
                            </Button>
                          </span>
                        ) : (
                          <div className="flex justify-end gap-0.5 opacity-60 transition-opacity group-hover:opacity-100">
                            {lr?.status === "done" && (
                              <IconButton label="Open the recommendation" onClick={() => onOpenRun(lr.id)}>
                                <FileText size={15} />
                              </IconButton>
                            )}
                            <IconButton
                              label={c.status === "archived" ? "Restore" : "Archive"}
                              onClick={() => void patchClient(c.id, { status: c.status === "archived" ? "active" : "archived" }).then(() => setBump((x) => x + 1))}
                            >
                              {c.status === "archived" ? <ArchiveRestore size={15} /> : <Archive size={15} />}
                            </IconButton>
                            {c.status === "archived" && (
                              <IconButton label="Delete permanently" onClick={() => setConfirmDel(c.id)}>
                                <Trash2 size={15} />
                              </IconButton>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {shown && shown.length > 0 && (
          <Pager
            className="border-t border-line/[0.07] px-3 pb-3"
            page={paged.page}
            pageSize={paged.pageSize}
            total={paged.total}
            onPage={paged.setPage}
            onPageSize={paged.setPageSize}
            noun={paged.total === 1 ? "client" : "clients"}
          />
        )}
      </section>
      <Card>
        <CardTitle icon={<ClipboardList size={16} />} title="Recent activity across the firm" hint="Who did what and when: you in the app, the copilot, or the system." />
        {feed.error ? (
          <p className="text-sm text-bad">{feed.error}</p>
        ) : !feed.rows ? (
          <div className="h-24 animate-pulse rounded-xl bg-line/[0.04]" />
        ) : (
          <ActivityFeed rows={feed.rows} showClient={(id) => (id ? names.get(id) : undefined)} />
        )}
        <Pager page={feed.page} pageSize={feed.pageSize} total={feed.total} onPage={feed.setPage} noun="entries" />
      </Card>
      <NewClientDrawer
        open={adding}
        onClose={() => setAdding(false)}
        templates={templates}
        onCreated={(c) => {
          setAdding(false);
          setBump((x) => x + 1);
          onOpenClient(c.id, "client", "household");
        }}
      />
    </PageFrame>
  );
}
