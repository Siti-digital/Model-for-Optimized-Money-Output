import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clsx } from "clsx";
import { ArrowUp, FileSpreadsheet, FileText, History, ImageIcon, Loader2, Mic, MicOff, Paperclip, Plus, Sparkles, Square, X } from "lucide-react";
import { Area, Bar, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AssistantMark, itemsOf, Md, StepRow, TodoList, type Item } from "./CopilotParts";
import { getSession, stopRun, streamRun, type StreamEvent } from "../lib/agentTypes";
import {
  listCopilotSessions,
  startCopilot,
  uploadAttachment,
  type Attachment,
  type ChartSpec,
  type CopilotEvent,
  type TableSpec,
  type UIAction,
} from "../lib/firm";
import { C } from "../lib/colors";
import { pct, usd, usdCompact } from "../lib/format";
import { Button, IconButton } from "./ui";
import { ActionCard } from "./ActionCard";
import { copilotDone, type CopilotRequest } from "../lib/copilotBus";

/* The firm assistant: one chat that can do everything the app can (add and edit clients, run analyses, explain,
   review, what-if, compliance, product research), show charts and tables, and move the screen. It runs on the server:
   a reload re-attaches to the conversation and to a run still in progress. */

const SESSION_KEY = "momo.copilot.session";
const DRAFT_KEY = "momo.copilot.draft";
const store = {
  get: (k: string) => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string | null) => {
    try {
      if (v === null) localStorage.removeItem(k);
      else localStorage.setItem(k, v);
    } catch {
      /* private mode */
    }
  },
};

interface Turn {
  message: string;
  run_id: string | null;
  events: CopilotEvent[];
  running: boolean;
  attachments?: Attachment[];
}

export interface Screen {
  client_id?: string | null;
  client_name?: string | null;
  run_id?: string | null;
  page?: string;
  tab?: string;
  /** what the page is about (a scenario, a plan, a product), sent with the message */
  context?: Record<string, unknown>;
}

function suggestionsFor(screen: Screen): string[] {
  if (!screen.client_id)
    return [
      "Show me my client book and who has not had an analysis yet",
      "Add a new client: Maria Lopez, 62, married, Florida, retiring at 65, spending $70,000 a year",
      "Which clients have changes waiting for my approval?",
      "Research VTI and propose it for the product shelf",
    ];
  const n = screen.client_name ?? "this client";
  if (!screen.run_id)
    return [`Summarise ${n}'s situation`, `Check ${n}'s profile for problems before I run it`, `Run a quick analysis for ${n}`, `Read the attached statement and update ${n}'s holdings`];
  return [
    `Explain the recommendation for ${n} in plain words`,
    "What happens if I replace 15% of this allocation with a lower-risk product?",
    "What if inflation averages 5% for the next ten years?",
    "Compare the current and proposed portfolios in a chart",
    "Review this recommendation critically",
    `Show ${n}'s earlier scenarios`,
  ];
}

/* ------------------------------------------------------------------ charts and tables in the chat */

const SERIES = () => [C.eq, C.ci, C.best, C.bd, C.ss, C.pension, C.rmd, C.conv];

function fmt(format: ChartSpec["format"], v: number, compact = false) {
  if (format === "usd") return compact ? usdCompact(v) : usd(v);
  if (format === "pct") return pct(v);
  return Math.abs(v) >= 1000 ? v.toLocaleString() : String(Math.round(v * 100) / 100);
}

export function CopilotChart({ spec }: { spec: ChartSpec }) {
  const colors = SERIES();
  const rows = spec.labels.map((l, i) => {
    const r: Record<string, string | number> = { label: l };
    spec.series.forEach((s, k) => (r[`s${k}`] = s.values[i]));
    return r;
  });
  const tip = (
    <Tooltip
      contentStyle={{ background: C.surface, border: `1px solid ${C.grid}`, borderRadius: 8, fontSize: 12 }}
      formatter={(v, n) => [fmt(spec.format, Number(v ?? 0)), spec.series[Number(String(n).slice(1))]?.name ?? String(n)]}
    />
  );
  return (
    <figure className="inset p-3">
      <figcaption className="mb-2 text-[13px] font-semibold text-ink-100">{spec.title}</figcaption>
      <div style={{ height: 240 }}>
        <ResponsiveContainer width="100%" height="100%">
          {spec.kind === "pie" ? (
            <PieChart>
              {tip}
              <Pie data={rows} dataKey="s0" nameKey="label" innerRadius={50} outerRadius={90} paddingAngle={1}>
                {rows.map((_, i) => (
                  <Cell key={i} fill={colors[i % colors.length]} />
                ))}
              </Pie>
              <Legend wrapperStyle={{ fontSize: 11 }} />
            </PieChart>
          ) : (
            <ComposedChart data={rows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={C.grid} vertical={false} />
              <XAxis dataKey="label" stroke={C.axis} tick={{ fill: C.axis, fontSize: 11 }} tickLine={false} axisLine={false} minTickGap={12} />
              <YAxis stroke={C.axis} tick={{ fill: C.axis, fontSize: 11 }} tickLine={false} axisLine={false} width={56} tickFormatter={(v: number) => fmt(spec.format, v, true)} />
              {tip}
              {spec.series.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} formatter={(v: string) => spec.series[Number(v.slice(1))]?.name ?? v} />}
              {spec.series.map((s, k) =>
                spec.kind === "bar" ? (
                  <Bar key={k} dataKey={`s${k}`} fill={colors[k % colors.length]} radius={[3, 3, 0, 0]} maxBarSize={36} />
                ) : spec.kind === "area" ? (
                  <Area key={k} dataKey={`s${k}`} type="monotone" stackId="a" stroke={colors[k % colors.length]} fill={colors[k % colors.length]} fillOpacity={0.25} />
                ) : (
                  <Line key={k} dataKey={`s${k}`} type="monotone" stroke={colors[k % colors.length]} strokeWidth={2} dot={false} strokeDasharray={/bad case/i.test(s.name) ? "5 4" : undefined} />
                ),
              )}
            </ComposedChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

function cell(v: unknown) {
  if (v == null) return "–";
  if (typeof v === "number") return Math.abs(v) <= 1 && !Number.isInteger(v) ? pct(v) : Math.abs(v) >= 1000 ? usd(v) : String(v);
  if (typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v)) return new Date(v).toLocaleString();
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

export function CopilotTable({ spec }: { spec: TableSpec }) {
  return (
    <div className="inset overflow-x-auto p-3">
      <div className="mb-2 text-[13px] font-semibold text-ink-100">{spec.title}</div>
      <table className="w-full text-left text-xs">
        <thead>
          <tr className="border-b border-line/[0.1] text-ink-400">
            {spec.columns.map((c) => (
              <th key={c} className="px-2 py-1.5 font-medium">
                {c.replace(/_/g, " ")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {spec.rows.map((r, i) => (
            <tr key={i} className="border-b border-line/[0.05] last:border-0">
              {r.map((v, k) => (
                <td key={k} className="num max-w-[260px] truncate px-2 py-1.5 text-ink-200" title={typeof v === "string" ? v : undefined}>
                  {cell(v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ------------------------------------------------------------------ one turn */

function AttachmentChip({ a, onRemove, busy }: { a: Partial<Attachment> & { name: string }; onRemove?: () => void; busy?: boolean }) {
  const Icon = a.kind === "image" ? ImageIcon : a.kind === "sheet" ? FileSpreadsheet : FileText;
  return (
    <span className="inline-flex max-w-[220px] items-center gap-1.5 rounded-lg border border-line/[0.12] bg-ink-850 px-2 py-1 text-xs text-ink-200" title={a.note || a.name}>
      {busy ? <Loader2 size={13} className="animate-spin text-eq" /> : a.has_preview && a.id ? <img src={`/api/agent/attachments/${a.id}/preview`} alt="" className="h-5 w-5 rounded object-cover" /> : <Icon size={13} className="text-ink-400" />}
      <span className="truncate">{a.name}</span>
      {a.note && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-ci" aria-label="note" />}
      {onRemove && (
        <button type="button" onClick={onRemove} className="text-ink-400 hover:text-ink-100" aria-label={`Remove ${a.name}`}>
          <X size={12} />
        </button>
      )}
    </span>
  );
}

function TurnView({ turn, compact, onAction }: { turn: Turn; compact: boolean; onAction: (a: UIAction) => void }) {
  const proposed = useMemo(
    () => turn.events.filter((e): e is Extract<CopilotEvent, { type: "action" }> => e.type === "action").map((e) => e.action),
    [turn.events],
  );
  const v = useMemo(() => itemsOf(turn.events as StreamEvent[]), [turn.events]);
  const visuals = useMemo(
    () => turn.events.filter((e): e is Extract<CopilotEvent, { type: "chart" | "table" }> => e.type === "chart" || e.type === "table"),
    [turn.events],
  );
  const progress = useMemo(() => {
    const p = [...turn.events].reverse().find((e) => e.type === "progress") as Extract<CopilotEvent, { type: "progress" }> | undefined;
    return p?.text;
  }, [turn.events]);
  const [showWork, setShowWork] = useState(false);
  const texts = v.items.filter((x): x is Extract<Item, { kind: "text" }> => x.kind === "text" && !x.sub && (x.live || !!x.text.trim()));
  const answer = !turn.running && texts.length ? texts[texts.length - 1] : null;
  const live = turn.running ? texts[texts.length - 1] : undefined;
  const alerts = v.items.filter((x) => x.kind === "note" && (x.tone === "bad" || x.tone === "warn"));
  const nTools = v.tools.length;
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <div className="max-w-[85%] space-y-1.5">
          {turn.attachments && turn.attachments.length > 0 && (
            <div className="flex flex-wrap justify-end gap-1.5">
              {turn.attachments.map((a) => (
                <AttachmentChip key={a.id} a={a} />
              ))}
            </div>
          )}
          <div className="whitespace-pre-wrap rounded-2xl rounded-br-md bg-accent px-3.5 py-2 text-sm text-on-accent">{turn.message.replace(/\n\n\[(Attachments|On the advisor's screen|Context, not part|Your earlier proposals)[\s\S]*$/, "")}</div>
        </div>
      </div>
      <div className="flex gap-2.5">
        <AssistantMark />
        <div className="min-w-0 flex-1 space-y-2.5">
          {v.todos && v.todos.length > 0 && (
            <div className="inset p-3">
              <TodoList todos={v.todos} />
            </div>
          )}
          {nTools > 0 && (
            <div>
              <button type="button" onClick={() => setShowWork(!showWork)} className="flex items-center gap-1.5 text-xs font-medium text-ink-400 hover:text-ink-200">
                {turn.running ? <Loader2 size={12} className="animate-spin text-eq" /> : <Sparkles size={12} />}
                {turn.running
                  ? v.openTool
                    ? `${v.openTool.name.replace(/_/g, " ")}…`
                    : "Thinking…"
                  : `${nTools} step${nTools === 1 ? "" : "s"}`}
                {progress && turn.running && <span className="text-ink-500">· {progress}</span>}
                <span className="text-ink-500">{showWork ? "hide" : "show"}</span>
              </button>
              {(showWork || (turn.running && !compact)) && (
                <div className="mt-1 space-y-0.5">
                  {v.tools.map((it) => (
                    <StepRow key={it.key} it={it} running={turn.running} />
                  ))}
                </div>
              )}
            </div>
          )}
          {visuals.map((e, i) => (e.type === "chart" ? <CopilotChart key={`c${i}`} spec={e.spec} /> : <CopilotTable key={`t${i}`} spec={e.spec} />))}
          {proposed.map((a) => (
            <ActionCard key={a.id} initial={a} onAction={onAction} />
          ))}
          {live && live.text.trim() && <Md text={live.text} />}
          {answer && <Md text={answer.text} />}
          {turn.running && !live && nTools === 0 && (
            <div className="flex items-center gap-2 text-sm text-ink-400">
              <Loader2 size={14} className="animate-spin" /> Working…
            </div>
          )}
          {alerts.map((a) => (
            <p key={a.key} className={clsx("text-xs", a.kind === "note" && a.tone === "bad" ? "text-bad" : "text-ci")}>
              {a.kind === "note" ? a.text : ""}
            </p>
          ))}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ voice input (browser speech recognition) */

type Rec = { start(): void; stop(): void; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onend: (() => void) | null; continuous: boolean; interimResults: boolean; lang: string };
function speechCtor(): (new () => Rec) | null {
  const w = window as unknown as { SpeechRecognition?: new () => Rec; webkitSpeechRecognition?: new () => Rec };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/* ------------------------------------------------------------------ the chat */

export function Copilot({
  screen,
  onAction,
  compact = false,
  request,
  sessionRequest,
}: {
  screen: Screen;
  onAction: (a: UIAction) => void;
  compact?: boolean;
  /** a page asked for something (askCopilot) */
  request?: CopilotRequest | null;
  /** open a past conversation (from the client's history) */
  sessionRequest?: { id: string; n: number } | null;
}) {
  const [sid, setSid] = useState<string | null>(() => store.get(SESSION_KEY));
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setTextRaw] = useState(() => store.get(DRAFT_KEY) ?? "");
  const setText = useCallback((v: string) => {
    setTextRaw(v);
    store.set(DRAFT_KEY, v || null);
  }, []);
  const input = useRef<HTMLTextAreaElement>(null);
  const [atts, setAtts] = useState<(Attachment & { busy?: boolean })[]>([]);
  const [uploading, setUploading] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<{ id: string; title: string; updated: string }[] | null>(null);
  const [listening, setListening] = useState(false);
  const [drag, setDrag] = useState(false);
  const rec = useRef<Rec | null>(null);
  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const fileIn = useRef<HTMLInputElement>(null);
  const actionRef = useRef(onAction);
  actionRef.current = onAction;
  const screenRef = useRef(screen);
  screenRef.current = screen;
  const running = turns.some((t) => t.running);

  const follow = useCallback((runId: string, after: number) => {
    abort.current?.abort();
    const ac = new AbortController();
    abort.current = ac;
    const since = Date.now() / 1000 - 5; // screen actions older than this are history, not commands
    void streamRun(
      runId,
      after,
      (e) => {
        const ev = e as CopilotEvent;
        if (ev.type === "ui" && ev.ts >= since) actionRef.current(ev.action);
        setTurns((ts) =>
          ts.map((t) =>
            t.run_id === runId ? { ...t, events: [...t.events, ev], running: !(ev.type === "final" || ev.type === "error") } : t,
          ),
        );
        if (ev.type === "final" || ev.type === "error") copilotDone();
      },
      ac.signal,
    )
      .catch((err) => {
        if ((err as Error).name !== "AbortError") setError((err as Error).message);
      })
      .finally(() => setTurns((ts) => ts.map((t) => (t.run_id === runId ? { ...t, running: false } : t))));
  }, []);

  // Re-open the conversation after a reload, and re-attach to a run still in progress.
  useEffect(() => {
    if (!sid) return;
    let gone = false;
    getSession(sid)
      .then((s) => {
        if (gone) return;
        const ts: Turn[] = s.turns.map((t) => ({ message: t.message, run_id: t.run_id, events: t.events as CopilotEvent[], running: t.running }));
        setTurns(ts);
        const live = s.turns.find((t) => t.running);
        if (live) {
          setTurns((x) => x.map((t) => (t.run_id === live.run_id ? { ...t, events: [] } : t)));
          follow(live.run_id, 0);
        }
      })
      .catch(() => {
        store.set(SESSION_KEY, null);
        setSid(null);
      });
    return () => {
      gone = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns]);

  const addFiles = useCallback(async (files: FileList | File[]) => {
    for (const f of Array.from(files).slice(0, 8)) {
      const key = `${f.name}-${f.size}-${Date.now()}`;
      setUploading((u) => [...u, key]);
      try {
        const a = await uploadAttachment(f, screenRef.current.client_id);
        setAtts((x) => [...x, a]);
      } catch (e) {
        setError(`${f.name}: ${(e as Error).message}`);
      } finally {
        setUploading((u) => u.filter((k) => k !== key));
      }
    }
  }, []);

  const send = useCallback(
    async (msg?: string, context?: Record<string, unknown>) => {
      const m = (msg ?? text).trim();
      if (!m || running || uploading.length) return;
      setError(null);
      const sent = atts;
      setText("");
      setAtts([]);
      try {
        const sc = { ...screen, context: context ?? screen.context };
        const r = await startCopilot(m, sid, sent.map((a) => a.id), sc);
        if (r.conversation_id !== sid) {
          setSid(r.conversation_id);
          store.set(SESSION_KEY, r.conversation_id);
        }
        setTurns((ts) => [...ts, { message: m, run_id: r.run_id, events: [], running: true, attachments: sent }]);
        follow(r.run_id, 0);
      } catch (e) {
        setError((e as Error).message);
        setText(m);
        setAtts(sent);
      }
    },
    [text, running, uploading.length, atts, sid, screen, follow, setText],
  );

  // A page asked for something: send it, or put it in the box to finish.
  const lastReq = useRef<number>(0);
  useEffect(() => {
    if (!request || request.id === lastReq.current) return;
    lastReq.current = request.id;
    if (!request.text) {
      input.current?.focus();
      return;
    }
    if (request.send && !running && !uploading.length) void send(request.text, request.context);
    else {
      setText(request.text);
      setTimeout(() => {
        const el = input.current;
        if (el) {
          el.focus();
          el.setSelectionRange(el.value.length, el.value.length);
        }
      }, 50);
    }
  }, [request, running, uploading.length, send, setText]);

  const stop = () => {
    const t = turns.find((x) => x.running);
    if (t?.run_id) void stopRun(t.run_id).catch(() => undefined);
  };
  const newChat = () => {
    if (running) return;
    abort.current?.abort();
    setTurns([]);
    setSid(null);
    store.set(SESSION_KEY, null);
    setHistory(null);
  };
  const openSession = (id: string) => {
    abort.current?.abort();
    setHistory(null);
    setSid(id);
    store.set(SESSION_KEY, id);
    getSession(id)
      .then((s) => {
        setTurns(s.turns.map((t) => ({ message: t.message, run_id: t.run_id, events: t.events as CopilotEvent[], running: t.running })));
        const live = s.turns.find((t) => t.running);
        if (live) {
          setTurns((x) => x.map((t) => (t.run_id === live.run_id ? { ...t, events: [] } : t)));
          follow(live.run_id, 0);
        }
      })
      .catch((e) => setError((e as Error).message));
  };

  const lastSess = useRef(0);
  useEffect(() => {
    if (!sessionRequest || sessionRequest.n === lastSess.current) return;
    lastSess.current = sessionRequest.n;
    if (!running) openSession(sessionRequest.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionRequest]);

  const Speech = speechCtor();
  const toggleMic = () => {
    if (!Speech) return;
    if (listening) {
      rec.current?.stop();
      return;
    }
    const r = new Speech();
    r.continuous = true;
    r.interimResults = true;
    r.lang = navigator.language || "en-US";
    const base = text ? text.replace(/\s*$/, " ") : "";
    r.onresult = (e) => {
      let s = "";
      for (let i = 0; i < e.results.length; i++) s += e.results[i][0].transcript;
      setText(base + s);
    };
    r.onend = () => setListening(false);
    rec.current = r;
    setListening(true);
    r.start();
  };

  return (
    <div
      className={clsx("relative flex min-h-0 flex-col", compact ? "h-full" : "h-[calc(100vh-11rem)] min-h-[520px]")}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDrag(true);
        }
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        if (e.dataTransfer.files.length) void addFiles(e.dataTransfer.files);
      }}
    >
      {drag && (
        <div className="pointer-events-none absolute inset-2 z-10 grid place-items-center rounded-xl border-2 border-dashed border-accent bg-accent/5 text-sm font-medium text-accent">
          Drop statements, spreadsheets or images
        </div>
      )}
      <div className="flex items-center gap-1 border-b border-line/[0.08] px-3 py-2">
        <span className="text-xs text-ink-400">{screen.client_name ? `On screen: ${screen.client_name}` : "No client open"}</span>
        <div className="ml-auto flex items-center gap-0.5">
          <IconButton
            label="Past conversations"
            onClick={() =>
              history
                ? setHistory(null)
                : listCopilotSessions()
                    .then((r) => setHistory(r.sessions))
                    .catch((e) => setError((e as Error).message))
            }
          >
            <History size={16} />
          </IconButton>
          <IconButton label="New conversation" onClick={newChat} disabled={running}>
            <Plus size={16} />
          </IconButton>
        </div>
      </div>
      {history && (
        <div className="absolute right-2 top-11 z-20 max-h-80 w-72 overflow-auto rounded-xl border border-line/[0.1] bg-ink-900 p-1 shadow-lg">
          {history.length === 0 && <p className="p-3 text-xs text-ink-400">No past conversations.</p>}
          {history.map((h) => (
            <button key={h.id} type="button" onClick={() => openSession(h.id)} className={clsx("block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-line/[0.06]", h.id === sid && "bg-line/[0.06]")}>
              <div className="truncate text-ink-100">{h.title || "Conversation"}</div>
              <div className="text-xs text-ink-400">{new Date(h.updated).toLocaleString()}</div>
            </button>
          ))}
        </div>
      )}

      <div ref={scroller} className="min-h-0 flex-1 space-y-6 overflow-y-auto px-4 py-4">
        {turns.length === 0 && (
          <div className="mx-auto max-w-xl pt-4 text-center">
            <div className="mx-auto mb-3 grid h-11 w-11 place-items-center rounded-2xl bg-accent/10 text-accent">
              <Sparkles size={20} />
            </div>
            <h3 className="text-base font-semibold text-ink-100">{screen.client_name ? `Working on ${screen.client_name}` : "What should I do?"}</h3>
            <p className="mt-1 text-sm text-ink-400">
              Manage clients, read statements, run and explain analyses, test what-ifs, chart results and research products. Changes to client data wait for your approval.
            </p>
            <div className={clsx("mt-4 grid gap-2 text-left", !compact && "sm:grid-cols-2")}>
              {suggestionsFor(screen).map((s) => (
                <button key={s} type="button" onClick={() => void send(s)} className="rounded-xl border border-line/[0.1] px-3 py-2 text-[13px] text-ink-300 hover:border-accent/40 hover:text-ink-100">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t, i) => (
          <TurnView key={t.run_id ?? i} turn={t} compact={compact} onAction={onAction} />
        ))}
      </div>

      <div className="border-t border-line/[0.08] p-3">
        {error && (
          <p className="mb-2 flex items-start gap-2 text-xs text-bad">
            <span className="min-w-0 flex-1">{error}</span>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss">
              <X size={12} />
            </button>
          </p>
        )}
        {(atts.length > 0 || uploading.length > 0) && (
          <div className="mb-2 flex flex-wrap gap-1.5">
            {atts.map((a) => (
              <AttachmentChip key={a.id} a={a} onRemove={() => setAtts((x) => x.filter((y) => y.id !== a.id))} />
            ))}
            {uploading.map((k) => (
              <AttachmentChip key={k} a={{ name: "Reading file…" }} busy />
            ))}
          </div>
        )}
        <div className="flex items-end gap-1.5 rounded-2xl border border-line/[0.14] bg-ink-900 p-1.5 focus-within:border-accent/50">
          <input
            ref={fileIn}
            type="file"
            multiple
            hidden
            accept=".pdf,.csv,.tsv,.txt,.md,.json,.xlsx,.xls,.docx,image/*"
            onChange={(e) => {
              if (e.target.files) void addFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <IconButton label="Attach files" onClick={() => fileIn.current?.click()}>
            <Paperclip size={17} />
          </IconButton>
          <textarea
            ref={input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send();
              }
            }}
            onPaste={(e) => {
              if (e.clipboardData.files.length) {
                e.preventDefault();
                void addFiles(e.clipboardData.files);
              }
            }}
            rows={1}
            placeholder={listening ? "Listening…" : "Ask or tell me to do anything…"}
            className="agent-input max-h-40 min-h-[36px] flex-1 resize-none bg-transparent px-1.5 py-2 text-sm text-ink-100 outline-none placeholder:text-ink-400"
            style={{ fieldSizing: "content" } as React.CSSProperties}
          />
          {Speech && (
            <IconButton label={listening ? "Stop dictation" : "Dictate"} onClick={toggleMic} className={listening ? "text-bad" : undefined}>
              {listening ? <MicOff size={17} /> : <Mic size={17} />}
            </IconButton>
          )}
          {running ? (
            <Button variant="secondary" onClick={stop} title="Stop">
              <Square size={14} />
            </Button>
          ) : (
            <Button variant="primary" onClick={() => void send()} disabled={!text.trim() || uploading.length > 0} title="Send (Enter)">
              <ArrowUp size={16} />
            </Button>
          )}
        </div>
        <p className="mt-1.5 text-center text-[11px] text-ink-500">Every number comes from the engine or your files. It asks before deleting anything.</p>
      </div>
    </div>
  );
}
