import { useCallback, useEffect, useState } from "react";
import { clsx } from "clsx";
import { Bot, Check, History, Loader2, Pencil, Star, Trash2 } from "lucide-react";
import { deleteRun, listRunsPage, patchRun, type RunRow } from "../lib/firm";
import { pct, usd } from "../lib/format";
import { Pager, useServerPage } from "./Pager";
import { Badge, Button, Card, CardTitle, EmptyState, IconButton, type Tone } from "./ui";

/* Every analysis run for a client (or for the firm), newest first: open one to see its full results again, name or
   star it, delete it. Runs still in progress show their progress and refresh by themselves. */

const VERDICT: Record<string, [string, Tone]> = {
  switch: ["Switch", "good"],
  retain: ["Keep current", "accent"],
  no_plan_meets_target: ["No plan meets target", "bad"],
};
const STATUS: Record<RunRow["status"], [string, Tone]> = {
  queued: ["Queued", "muted"],
  running: ["Running", "warn"],
  done: ["Done", "good"],
  error: ["Failed", "bad"],
  interrupted: ["Interrupted", "bad"],
};

export function when(iso?: string | null) {
  if (!iso) return "–";
  const d = new Date(iso);
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" }) + ", " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

export function VerdictBadge({ r }: { r: Pick<RunRow, "status" | "summary"> }) {
  if (r.status !== "done") {
    const [t, tone] = STATUS[r.status];
    return <Badge tone={tone}>{t}</Badge>;
  }
  const v = r.summary?.verdict;
  if (v === "switch" && r.summary?.scope === "retirement_choices") return <Badge tone="good">Change retirement choices</Badge>;
  const [t, tone] = VERDICT[v ?? ""] ?? ["Done", "muted"];
  return <Badge tone={tone}>{t}</Badge>;
}

function RunLine({ r, active, onOpen, onChanged, showClient }: { r: RunRow; active: boolean; onOpen: (id: string) => void; onChanged: () => void; showClient: boolean }) {
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(r.label);
  const [busy, setBusy] = useState(false);
  const s = r.summary ?? {};
  const save = async () => {
    setBusy(true);
    try {
      await patchRun(r.id, { label });
      setEditing(false);
      onChanged();
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className={clsx("group rounded-xl border px-3 py-2.5", active ? "border-accent/40 bg-accent/[0.05]" : "border-line/[0.08]")}>
      <div className="flex flex-wrap items-center gap-2">
        <VerdictBadge r={r} />
        {r.source === "assistant" && (
          <span className="inline-flex items-center gap-1 text-[11px] text-ink-400" title="Started by the AI copilot">
            <Bot size={12} /> copilot
          </span>
        )}
        {showClient && r.client_name && <span className="text-[13px] font-medium text-ink-100">{r.client_name}</span>}
        {editing ? (
          <span className="flex items-center gap-1">
            <input
              autoFocus
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void save()}
              placeholder="Name this analysis"
              className="h-7 w-48 rounded-md border border-line/[0.15] bg-ink-900 px-2 text-[13px] text-ink-100 outline-none focus:border-accent/50"
            />
            <IconButton label="Save name" onClick={() => void save()} disabled={busy}>
              <Check size={14} />
            </IconButton>
          </span>
        ) : (
          r.label && <span className="text-[13px] font-medium text-ink-100">{r.label}</span>
        )}
        <span className="text-xs text-ink-400">{when(r.created_at)}</span>
        <span className="num text-xs text-ink-400">· {(r.settings?.n_paths ?? s.n_paths ?? 0).toLocaleString()} futures</span>
        <div className="ml-auto flex items-center gap-0.5">
          <IconButton label={r.starred ? "Unstar" : "Star"} onClick={() => void patchRun(r.id, { starred: !r.starred }).then(onChanged)} className={r.starred ? "text-ci" : "opacity-60 group-hover:opacity-100"}>
            <Star size={14} fill={r.starred ? "currentColor" : "none"} />
          </IconButton>
          <IconButton label="Rename" onClick={() => setEditing(!editing)} className="opacity-60 group-hover:opacity-100">
            <Pencil size={14} />
          </IconButton>
          <IconButton
            label="Delete analysis"
            onClick={() => {
              if (window.confirm("Delete this analysis and its results? This cannot be undone.")) void deleteRun(r.id).then(onChanged);
            }}
            className="opacity-60 group-hover:opacity-100"
          >
            <Trash2 size={14} />
          </IconButton>
          {r.status === "done" && (
            <Button size="sm" variant={active ? "secondary" : "primary"} onClick={() => onOpen(r.id)} disabled={active}>
              {active ? "On screen" : "Open"}
            </Button>
          )}
        </div>
      </div>
      {r.status === "done" && s.best_label && (
        <div className="mt-1.5 grid gap-x-4 gap-y-0.5 text-xs text-ink-400 sm:grid-cols-[minmax(0,1fr)_auto]">
          <span className="truncate" title={s.best_label}>
            Recommended: <span className="text-ink-200">{s.best_label}</span>
          </span>
          <span className="num">
            Success {pct(s.success_current ?? 0)} → <span className="text-ink-100">{pct(s.success ?? 0)}</span>
            {s.ce_gain != null && <> · gain {s.ce_gain >= 0 ? "+" : ""}{pct(s.ce_gain, 1)}</>}
            {s.switching_cost != null && <> · cost {usd(s.switching_cost)}</>}
          </span>
        </div>
      )}
      {(r.status === "running" || r.status === "queued") && (
        <div className="mt-1.5 flex items-center gap-2 text-xs text-ink-400">
          <Loader2 size={12} className="animate-spin text-eq" />
          {r.progress?.label ? `${r.progress.label} (step ${r.progress.step} of ${r.progress.of})` : "Waiting for the engine…"}
        </div>
      )}
      {r.error && r.status !== "done" && <p className="mt-1.5 text-xs text-bad">{r.error}</p>}
    </li>
  );
}

export function RunHistory({ clientId, activeRun, onOpen, refreshKey = 0, title = "Analyses", limit = 20 }: { clientId?: string; activeRun?: string | null; onOpen: (runId: string) => void; refreshKey?: number; title?: string; limit?: number }) {
  const fetchPage = useCallback((offset: number, n: number) => listRunsPage({ clientId, offset, limit: n }), [clientId]);
  const { rows: runs, total, page, setPage, pageSize, setPageSize, error, reload: load } = useServerPage(fetchPage, {
    size: limit,
    id: "runs",
    sizes: [10, 20, 50],
    reset: clientId,
    refresh: refreshKey,
  });
  const live = runs?.some((r) => r.status === "running" || r.status === "queued");
  useEffect(() => {
    if (!live) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [live, load]);
  return (
    <Card>
      <CardTitle icon={<History size={16} />} title={title} hint="Every analysis is saved with its full results. Open one to see it again exactly as it was." right={runs && <Badge tone="muted">{total}</Badge>} />
      {error && <p className="text-sm text-bad">{error}</p>}
      {!runs && !error && <div className="h-24 animate-pulse rounded-xl bg-line/[0.04]" />}
      {runs && runs.length === 0 && <EmptyState title="No analyses yet">Run the analysis, or ask the copilot to run one. Each run is saved here.</EmptyState>}
      {runs && runs.length > 0 && (
        <ul className="space-y-2">
          {runs.map((r) => (
            <RunLine key={r.id} r={r} active={r.id === activeRun} onOpen={onOpen} onChanged={load} showClient={!clientId} />
          ))}
        </ul>
      )}
      <Pager page={page} pageSize={pageSize} total={total} onPage={setPage} onPageSize={setPageSize} sizes={[10, 20, 50]} noun="analyses" />
    </Card>
  );
}
