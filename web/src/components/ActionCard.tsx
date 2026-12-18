import { clsx } from "clsx";
import { Check, CircleAlert, Loader2, ShieldQuestion, X } from "lucide-react";
import { useEffect, useState } from "react";
import { decideAction, getAction, type ActionRow, type UIAction } from "../lib/firm";
import { pct, usd } from "../lib/format";
import { Button } from "./ui";

/* A change the copilot proposed. Nothing has happened yet: the advisor approves or declines it here. The card shows
   exactly what will change; after the decision it shows what happened (done, declined, or why it failed). */

function show(key: string, v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") {
    if (/spending|income|benefit|contribution|total|value/.test(key)) return usd(v);
    if (/probability|volatility|fee|share|match/.test(key) && v <= 1) return pct(v, v < 0.1 ? 1 : 0);
    return v.toLocaleString();
  }
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k.replace(/_/g, " ")} ${show(k, x)}`).join(", ");
  return String(v);
}

const STATUS: Record<ActionRow["status"], { text: string; cls: string; icon: React.ReactNode }> = {
  pending: { text: "Waiting for your approval", cls: "text-ci", icon: <ShieldQuestion size={14} /> },
  done: { text: "Approved and done", cls: "text-good", icon: <Check size={14} /> },
  declined: { text: "Declined: nothing changed", cls: "text-ink-400", icon: <X size={14} /> },
  failed: { text: "Approved, but it could not be done", cls: "text-bad", icon: <CircleAlert size={14} /> },
};

export function ActionCard({ initial, onAction, onDecided }: { initial: ActionRow; onAction?: (a: UIAction) => void; onDecided?: (a: ActionRow) => void }) {
  const [a, setA] = useState<ActionRow>(initial);
  const [busy, setBusy] = useState<"approve" | "decline" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // The event in the chat is a snapshot from when it was proposed: read the current state (it may be decided).
  useEffect(() => {
    let gone = false;
    getAction(initial.id)
      .then((x) => !gone && setA(x))
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [initial.id]);
  const decide = async (approve: boolean) => {
    setBusy(approve ? "approve" : "decline");
    setErr(null);
    try {
      const r = await decideAction(a.id, approve);
      setA(r.action);
      r.ui.forEach((u) => onAction?.(u));
      onDecided?.(r.action);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const st = STATUS[a.status];
  const changes = a.detail?.changes ?? [];
  const holdings = a.detail?.holdings_to;
  return (
    <div className={clsx("rounded-xl border bg-ink-900 text-[13px]", a.status === "pending" ? "border-ci/40" : "border-line/[0.1]")}>
      <div className="flex items-start gap-2 border-b border-line/[0.07] px-3 py-2">
        <div className="min-w-0 flex-1">
          <div className="text-[11px] font-medium uppercase tracking-wide text-ink-400">Proposed change</div>
          <div className="font-medium text-ink-100">{a.title}</div>
        </div>
        <span className={clsx("mt-0.5 inline-flex shrink-0 items-center gap-1 text-xs", st.cls)}>
          {st.icon} {st.text}
        </span>
      </div>
      {changes.length > 0 && (
        <table className="w-full text-left text-[12.5px]">
          <tbody>
            {changes.map((c, i) => (
              <tr key={i} className="border-b border-line/[0.05] last:border-0">
                <td className="px-3 py-1.5 text-ink-400">{c.field}</td>
                <td className="num px-2 py-1.5 text-ink-400 line-through decoration-ink-500/60">{c.from === null || c.from === undefined ? "" : show(c.key, c.from)}</td>
                <td className="num px-3 py-1.5 text-ink-100">{show(c.key, c.to)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {holdings && holdings.length > 0 && (
        <div className="max-h-40 overflow-auto border-t border-line/[0.05] px-3 py-1.5 text-[12px] text-ink-300">
          {holdings.map((h, i) => (
            <div key={i} className="flex justify-between gap-2">
              <span>
                {h.product_id} <span className="text-ink-500">· {h.account.replace(/_/g, " ")}</span>
              </span>
              <span className="num">{usd(h.value)}</span>
            </div>
          ))}
        </div>
      )}
      {(a.detail?.note || (a.detail?.mapping_notes ?? []).length > 0) && (
        <p className="px-3 py-1.5 text-[12px] text-ink-400">{[a.detail?.note, ...(a.detail?.mapping_notes ?? [])].filter(Boolean).join(" ")}</p>
      )}
      {a.status === "failed" && a.error && <p className="px-3 py-1.5 text-[12px] text-bad">{a.error}</p>}
      {err && <p className="px-3 py-1.5 text-[12px] text-bad">{err}</p>}
      {a.status === "pending" && (
        <div className="flex justify-end gap-2 px-3 py-2">
          <Button size="sm" variant="ghost" onClick={() => void decide(false)} disabled={!!busy}>
            {busy === "decline" ? <Loader2 size={13} className="animate-spin" /> : <X size={13} />} Decline
          </Button>
          <Button size="sm" variant="primary" onClick={() => void decide(true)} disabled={!!busy}>
            {busy === "approve" ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />} Approve
          </Button>
        </div>
      )}
    </div>
  );
}
