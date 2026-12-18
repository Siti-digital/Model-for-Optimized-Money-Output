import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Pager, usePaged } from "./Pager";
import {
  Bot,
  Brain,
  Check,
  ChevronRight,
  CircleAlert,
  FileCheck2,
  Globe,
  Inbox,
  ListChecks,
  Loader2,
  Plus,
  Search,
  Trash2,
  Wrench,
} from "lucide-react";
import { clsx } from "clsx";
import {
  addMemory,
  approveProposal,
  CATALOGUE_EVENT,
  deleteMemory,
  getMemory,
  rejectProposal,
  type MemoryItem,
  type Proposal,
  type StreamEvent,
  type Todo,
} from "../lib/agentTypes";
import { FieldSources } from "./SourceTable";
import { Badge, Button, Callout, Card, CardTitle, IconButton } from "./ui";

/* Parts of the agent UI shared by the copilot (message markdown, tool steps, the to-do list) and the firm's
   research pages: product proposals waiting for approval and the copilot's long-term memory. */


const VERB: Record<string, string> = {
  web_search: "Searching the web",
  fetch_page: "Reading a page",
  fund_metrics: "Checking fund data",
  search_catalogue: "Searching the catalogue",
  get_product: "Reading a product",
  catalogue_status: "Surveying the catalogue",
  check_duplicate: "Checking for duplicates",
  list_asset_classes: "Listing asset classes",
  run_capm: "Estimating CAPM",
  propose_update: "Writing a proposal",
  propose_product: "Writing a proposal",
  update_todos: "Planning",
  bulk_update: "Working through products",
  remember: "Saving to memory",
  forget: "Forgetting",
  // the firm assistant (copilot)
  list_clients: "Looking up clients",
  get_client: "Reading a client",
  create_client: "Adding a client",
  list_templates: "Listing sample profiles",
  update_client: "Updating a client",
  set_holdings: "Saving holdings",
  archive_client: "Archiving a client",
  delete_client: "Deleting a client",
  risk_questionnaire: "Reading the questionnaire",
  set_risk_answers: "Saving risk answers",
  check_profile: "Checking the inputs",
  search_products: "Searching products",
  start_analysis: "Running the analysis",
  run_status: "Checking an analysis",
  list_runs: "Listing analyses",
  run_details: "Reading results",
  compare_runs: "Comparing analyses",
  label_run: "Labelling an analysis",
  delete_run: "Deleting an analysis",
  explain_run: "Explainer sub-agent",
  review_run: "Reviewer sub-agent",
  ask_run: "Q&A sub-agent",
  what_if: "What-if sub-agent",
  compliance_check: "Compliance sub-agent",
  catalogue_agent: "Catalogue agent",
  read_attachment: "Reading an attachment",
  extract_statement: "Statement reader",
  navigate: "Moving the screen",
  open_client: "Opening a client",
  open_run: "Opening an analysis",
  show_chart: "Drawing a chart",
  show_table: "Making a table",
  chart_from_run: "Charting results",
  audit_log: "Reading the audit log",
};
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

function argSummary(name: string, a: Record<string, unknown>): string {
  if (name === "update_todos") return "";
  const pick = (k: string) => (a[k] == null ? null : String(a[k]));
  const main = pick("url") ?? pick("query") ?? pick("ticker") ?? pick("id_or_ticker") ?? pick("product_id") ?? pick("fact") ?? pick("field");
  const rest = Object.entries(a)
    .filter(([k, v]) => v != null && String(v) !== main && !["sources", "todos"].includes(k))
    .map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`);
  const s = [main, ...rest].filter(Boolean).join(" · ");
  return s.length > 110 ? s.slice(0, 107) + "…" : s;
}

/* ------------------------------------------------------------------ markdown */

function inline(s: string, k: number): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|https?:\/\/[^\s)]+)/g;
  let last = 0;
  let i = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const t = m[0];
    const key = `${k}-${i++}`;
    if (t.startsWith("**")) out.push(<strong key={key} className="font-semibold text-ink-100">{t.slice(2, -2)}</strong>);
    else if (t.startsWith("`")) out.push(<code key={key} className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[12px] text-ink-100">{t.slice(1, -1)}</code>);
    else {
      const md = t.match(/^\[([^\]]+)\]\((.+)\)$/);
      out.push(
        <a key={key} href={md ? md[2] : t} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
          {md ? md[1] : t.replace(/^https?:\/\/(www\.)?/, "").slice(0, 48)}
        </a>,
      );
    }
    last = m.index + t.length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}

export function Md({ text }: { text: string }) {
  const lines = text.replace(/\n{3,}/g, "\n\n").split("\n");
  return (
    <div className="space-y-1 text-sm leading-relaxed text-ink-200">
      {lines.map((l, k) => {
        const h = l.match(/^#{1,4}\s+(.*)/);
        if (h) return <div key={k} className="pt-1.5 font-semibold text-ink-100">{inline(h[1], k)}</div>;
        const b = l.match(/^(\s*)([-*]|\d+\.)\s+(.*)/);
        if (b)
          return (
            <div key={k} className="flex gap-2" style={{ paddingLeft: Math.min(b[1].length, 6) * 8 }}>
              <span className="w-4 shrink-0 text-right text-ink-400">{/\d/.test(b[2]) ? b[2] : "•"}</span>
              <span className="min-w-0">{inline(b[3], k)}</span>
            </div>
          );
        return l.trim() === "" ? <div key={k} className="h-1" /> : <p key={k}>{inline(l, k)}</p>;
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ transcript model */

export type ToolItem = { kind: "tool"; key: string; id: string; name: string; args: Record<string, unknown>; result?: string; ok?: boolean; dt?: number; sub?: string };
export type Item =
  | { kind: "text"; key: string; text: string; live: boolean; sub?: string }
  | ToolItem
  | { kind: "note"; key: string; tone: "warn" | "bad" | "dim" | "good"; text: string; sub?: string };

export function itemsOf(events: StreamEvent[]) {
  const items: Item[] = [];
  const tools = new Map<string, ToolItem>();
  const texts = new Map<string, Extract<Item, { kind: "text" }>>();
  let todos: Todo[] | null = null;
  let final: Extract<StreamEvent, { type: "final" }> | null = null;
  for (const e of events) {
    switch (e.type) {
      case "token": {
        let it = texts.get(`:${e.step}`);
        if (!it) {
          it = { kind: "text", key: `x${e.step}`, text: "", live: true };
          texts.set(`:${e.step}`, it);
          items.push(it);
        }
        it.text += e.text;
        // a tool call the model writes out as text is run as a call; do not show its markup
        it.text = it.text.replace(/<tool_call>[\s\S]*$|<function=[\s\S]*$/, "");
        break;
      }
      case "llm_end": {
        const tk = `${e.sub ?? ""}:${e.step}`;
        let it = texts.get(tk);
        if (e.text && e.text.trim()) {
          if (!it) {
            it = { kind: "text", key: `x${tk}`, text: "", live: false, sub: e.sub };
            texts.set(tk, it);
            items.push(it);
          }
          it.text = e.text;
        } else if (it) it.text = "";
        if (it) it.live = false;
        break;
      }
      case "tool_call": {
        const it: ToolItem = { kind: "tool", key: e.id, id: e.id, name: e.name, args: e.args ?? {}, sub: e.sub };
        tools.set(e.id, it);
        items.push(it);
        break;
      }
      case "tool_result": {
        const it = tools.get(e.id);
        if (it) Object.assign(it, { result: e.result, ok: e.ok, dt: e.dt });
        break;
      }
      case "todos":
        todos = e.todos;
        break;
      case "auto_continue":
        items.push({ kind: "note", key: `ac${items.length}`, tone: "dim", text: `Continued automatically: ${e.reason}`, sub: e.sub });
        break;
      case "sub_start":
        items.push({ kind: "note", key: `ss${items.length}`, tone: "dim", text: `Helper started on ${e.ticker} · ${e.field}`, sub: e.sub });
        break;
      case "sub_end":
        items.push({
          kind: "note",
          key: `se${items.length}`,
          tone: e.proposals.length ? "good" : "warn",
          text: `Helper ${e.sub} finished: ${e.proposals.length ? `proposal ${e.proposals.join(", ")}` : e.status} · ${plural(e.tool_calls, "step")} · ${e.seconds}s`,
          sub: e.sub,
        });
        break;
      case "stop_requested":
        items.push({ kind: "note", key: `sr${items.length}`, tone: "warn", text: "Stopping at the next safe point…" });
        break;
      case "stopped":
        items.push({ kind: "note", key: `st${items.length}`, tone: "warn", text: e.reason });
        break;
      case "error":
        items.push({ kind: "note", key: `er${items.length}`, tone: "bad", text: e.error });
        break;
      case "final":
        final = e;
        break;
    }
  }
  const toolList = [...tools.values()];
  return { items, todos, final, openTool: toolList.find((x) => x.result === undefined), tools: toolList };
}


function toolIcon(name: string) {
  if (name === "web_search") return <Search size={14} />;
  if (name === "fetch_page") return <Globe size={14} />;
  if (name === "update_todos") return <ListChecks size={14} />;
  if (name.startsWith("propose")) return <FileCheck2 size={14} />;
  if (name === "remember" || name === "forget") return <Brain size={14} />;
  return <Wrench size={14} />;
}

/* ------------------------------------------------------------------ message pieces */

export function TodoList({ todos }: { todos: Todo[] }) {
  return (
    <ul className="space-y-1">
      {todos.map((t, i) => (
        <li key={i} className="flex items-start gap-2 text-[13px]">
          <span
            className={clsx(
              "mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border",
              t.status === "completed" ? "border-best bg-best text-on-accent" : t.status === "in_progress" ? "border-eq" : "border-line/25",
            )}
          >
            {t.status === "completed" ? <Check size={10} strokeWidth={3} /> : t.status === "in_progress" ? <span className="h-1.5 w-1.5 rounded-full bg-eq" /> : null}
          </span>
          <span className={t.status === "completed" ? "text-ink-400 line-through" : t.status === "in_progress" ? "font-medium text-ink-100" : "text-ink-300"}>{t.content}</span>
        </li>
      ))}
    </ul>
  );
}

export function StepRow({ it, running }: { it: ToolItem; running: boolean }) {
  const [open, setOpen] = useState(false);
  const pending = it.result === undefined;
  return (
    <div className={it.sub ? "ml-5 border-l border-line/[0.1] pl-3" : ""}>
      <button
        type="button"
        onClick={() => !pending && setOpen(!open)}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-line/[0.05]"
        aria-expanded={open}
      >
        <span className={clsx("shrink-0", pending ? "text-eq" : it.ok === false ? "text-bad" : "text-ink-400")}>
          {pending && running ? <Loader2 size={14} className="animate-spin" /> : it.ok === false ? <CircleAlert size={14} /> : toolIcon(it.name)}
        </span>
        <span className="shrink-0 font-medium text-ink-200">{VERB[it.name] ?? it.name}</span>
        <span className="min-w-0 flex-1 truncate text-ink-400">{argSummary(it.name, it.args)}</span>
        {it.dt != null && <span className="num shrink-0 text-xs text-ink-400">{it.dt}s</span>}
        {!pending && <ChevronRight size={13} className={clsx("shrink-0 text-ink-400 transition-transform", open && "rotate-90")} />}
      </button>
      {open && it.name === "update_todos" && Array.isArray(it.args.todos) && (
        <div className="py-1 pl-8">
          <TodoList todos={it.args.todos as Todo[]} />
        </div>
      )}
      {open && it.result !== undefined && it.name !== "update_todos" && (
        <pre className={clsx("inset mx-2 mb-2 mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-5", it.ok === false ? "text-bad" : "text-ink-300")}>
          {it.result.trim()}
        </pre>
      )}
    </div>
  );
}

function ProposalCard({ id, proposals, onDecided }: { id: string; proposals: Proposal[] | null; onDecided: () => void }) {
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<"approved" | "rejected" | null>(null);
  const p = proposals?.find((x) => x.id === id);
  if (done || (proposals && !p))
    return (
      <Callout tone={done === "approved" ? "good" : "muted"} icon={<Check size={15} />}>
        Proposal {id} {done ? `${done}.` : "was already approved or rejected."}
      </Callout>
    );
  if (!p) return null;
  const decide = async (what: "approve" | "reject") => {
    setBusy(what);
    setErr(null);
    try {
      const r = await (what === "approve" ? approveProposal(p.id) : rejectProposal(p.id));
      if (what === "approve") window.dispatchEvent(new CustomEvent(CATALOGUE_EVENT, { detail: { added: r.added ? [r.added] : [], updated: r.updated ? [r.updated] : [] } }));
      setDone(what === "approve" ? "approved" : "rejected");
      onDecided();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  };
  const prod = p.product;
  return (
    <div className="card flex flex-col overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-line/[0.08] px-4 py-3">
        <FileCheck2 size={16} className="text-eq" />
        <span className="text-[15px] font-semibold text-ink-100">{p.kind === "update" ? `Update ${p.product_id} · ${p.field}` : `Add ${prod?.id} · ${prod?.name}`}</span>
        <span className="num text-xs text-ink-400">{p.id}</span>
        {p.kind === "update" && p.relative_change != null && (
          <Badge tone={p.large_change ? "warn" : "muted"} className="ml-auto">
            {p.relative_change >= 0 ? "+" : ""}
            {(p.relative_change * 100).toFixed(0)}%{p.large_change ? " · large change" : ""}
          </Badge>
        )}
      </div>
      <div className="space-y-2 px-4 py-3 text-xs">
        {p.kind === "update" && p.representative_fund && <div className="text-[13px] text-ink-400">Held through {p.representative_fund}</div>}
        {p.kind === "update" && p.new && (
          <FieldSources
            field={p.field!}
            entries={p.new.entries}
            used={p.new.value_used}
            rule={p.new.value_rule}
            flags={{ disagreement: p.new.disagreement, low_confidence: p.new.low_confidence, spread: p.new.spread }}
            previous={p.old_value}
          />
        )}
        {prod?.sources &&
          Object.entries(prod.sources).map(([f, entries]) => (
            <FieldSources key={f} field={f} entries={entries} used={prod[f] as number} rule={prod.value_rule?.[f]} flags={prod.source_flags?.[f]} />
          ))}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line/[0.08] bg-ink-850 px-4 py-2.5">
        <span className="mr-auto text-[13px] text-ink-300">Apply this change to the catalogue?</span>
        <Button size="sm" variant="secondary" disabled={!!busy} onClick={() => void decide("reject")}>
          {busy === "reject" ? "Rejecting…" : "Reject"}
        </Button>
        <Button size="sm" variant="primary" disabled={!!busy} onClick={() => void decide("approve")}>
          <Check size={14} /> {busy === "approve" ? "Approving…" : "Approve"}
        </Button>
      </div>
      {err && <div className="px-4 pb-3 text-[13px] text-bad">{err}</div>}
    </div>
  );
}

export function AssistantMark() {
  return (
    <div className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-eq/10 text-eq" aria-hidden>
      <Bot size={15} />
    </div>
  );
}

export function MemoryTab() {
  const [items, setItems] = useState<MemoryItem[] | null>(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => getMemory().then((r) => setItems(r.memory)).catch((e) => setErr((e as Error).message)), []);
  useEffect(() => {
    void load();
  }, [load]);
  const add = async () => {
    if (!text.trim()) return;
    try {
      await addMemory(text.trim());
      setText("");
      void load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <Card>
      <CardTitle icon={<Brain size={16} />} title="Long-term memory" hint="Facts the assistant keeps across every conversation, such as house preferences for sources. Type “# fact” in a chat to add one too." />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void add();
        }}
        className="mb-4 flex gap-2"
      >
        <div className="flex flex-1 items-center rounded-lg border border-line/[0.14] bg-ink-900 px-3 transition-colors focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20 hover:border-line/25">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={400}
            placeholder="Add a fact, e.g. prefer the fund issuer's own site as the first source"
            aria-label="New fact"
            className="agent-input w-full bg-transparent py-2 text-sm text-ink-100 outline-none placeholder:text-ink-400"
          />
        </div>
        <Button type="submit" variant="primary" disabled={!text.trim()}>
          <Plus size={15} /> Add
        </Button>
      </form>
      {err && <Callout tone="bad" className="mb-3">{err}</Callout>}
      {items === null ? (
        <p className="text-[13px] text-ink-400">Loading…</p>
      ) : items.length === 0 ? (
        <p className="inset px-4 py-6 text-center text-[13px] text-ink-400">Nothing remembered yet.</p>
      ) : (
        <ul className="divide-y divide-line/[0.07] rounded-lg border border-line/[0.08]">
          {items.map((m) => (
            <li key={m.id} className="flex items-start gap-3 px-3.5 py-2.5">
              <div className="min-w-0 flex-1">
                <div className="text-sm text-ink-200">{m.text}</div>
                <div className="mt-0.5 text-xs text-ink-400">
                  Added by {m.by ?? "?"} · {m.created.slice(0, 10)} · <span className="num">{m.id}</span>
                </div>
              </div>
              <IconButton label="Forget this fact" className="h-7 w-7" onClick={() => void deleteMemory(m.id).then(load)}>
                <Trash2 size={14} />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function ProposalsTab({ proposals, refresh }: { proposals: Proposal[] | null; refresh: () => void }) {
  const paged = usePaged(proposals, { size: 10, id: "proposals", sizes: [10, 20, 50] });
  if (proposals === null) return <p className="text-[13px] text-ink-400">Loading…</p>;
  if (!proposals.length)
    return (
      <Card>
        <CardTitle icon={<Inbox size={16} />} title="No proposals waiting" hint="When the assistant finds a change, it appears here with its sources until you approve or reject it." />
      </Card>
    );
  return (
    <div className="space-y-4">
      <Callout tone="accent" icon={<Inbox size={15} />} title={`${plural(proposals.length, "proposal")} waiting for review`}>
        Nothing in the catalogue changes until a proposal is approved. Each number shows the sources it came from and how it was chosen.
      </Callout>
      <div className="grid gap-4 @2xl:grid-cols-2">
        {(paged.pageItems ?? []).map((p) => (
          <ProposalCard key={p.id} id={p.id} proposals={proposals} onDecided={refresh} />
        ))}
      </div>
      <Pager page={paged.page} pageSize={paged.pageSize} total={paged.total} onPage={paged.setPage} onPageSize={paged.setPageSize} sizes={[10, 20, 50]} noun="proposals" />
    </div>
  );
}

