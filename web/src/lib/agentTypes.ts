// Types and API calls for the AI product-catalogue assistant (src/agent, api/agent_routes.py).

export interface SourceEntry {
  value: number | number[];
  source: string;
  url: string;
  retrieved: string;
  note?: string;
  verified_in_text?: boolean;
}

export interface SourceFlags {
  disagreement: boolean;
  low_confidence: boolean;
  spread: number;
}

/** A product's per-source numbers, as stored on products approved from the assistant. */
export interface SourcedProduct {
  sources?: Record<string, SourceEntry[]>;
  value_rule?: Record<string, string>;
  source_flags?: Record<string, SourceFlags>;
}

export interface BuiltField {
  field: string;
  entries: SourceEntry[];
  value_used: number | number[];
  value_rule: string;
  n_sources: number;
  spread: number;
  disagreement: boolean;
  low_confidence: boolean;
}

export interface Proposal {
  id: string;
  created: string;
  kind: "new_product" | "update";
  summary?: string;
  // new_product
  product?: Record<string, unknown> & SourcedProduct & {
    id: string;
    name: string;
    representative_fund: string;
    category: string;
    vehicle: string;
    asset_class: string;
    tax_class: string;
    expense_ratio: number;
    assumptions: { method: string; class?: string; beta?: number };
  };
  // update
  product_id?: string;
  product_name?: string;
  field?: string;
  old_value?: number | number[] | null;
  new?: BuiltField;
  representative_fund?: string;
  relative_change?: number | null;
  large_change?: boolean;
}

export interface ToolCall {
  name: string;
  args: Record<string, unknown>;
  result: string | null;
  t?: number;
  dt?: number;
}

export interface AgentStatus {
  ready: boolean;
  reachable: boolean;
  model_available?: boolean;
  packages?: boolean;
  model: string | null;
  error?: string;
}

export interface Todo {
  content: string;
  status: "pending" | "in_progress" | "completed";
}

export interface MemoryItem {
  id: string;
  text: string;
  created: string;
  by?: string;
}

type Base = { t?: number; _i?: number; sub?: string };
export type StreamEvent = Base &
  (
    | { type: "start"; model: string; conversation_id: string; run_id: string; message: string; max_steps: number; max_seconds: number; context_messages?: number; memory_items?: number }
    | { type: "llm_start"; step: number }
    | { type: "token"; step: number; text: string }
    | { type: "llm_end"; step: number; text: string; tool_calls: string[]; dt: number; input_tokens?: number | null; output_tokens?: number | null }
    | { type: "tool_call"; id: string; step: number; name: string; args: Record<string, unknown> }
    | { type: "tool_result"; id: string; step: number; name: string; result: string; chars: number; truncated: boolean; dt: number; ok: boolean }
    | { type: "todos"; todos: Todo[] }
    | { type: "memory"; action: "added" | "removed"; item?: MemoryItem; id?: string }
    | { type: "stop_requested" }
    | { type: "auto_continue"; reason: string; n: number }
    | { type: "sub_start"; ticker: string; field: string; task: string }
    | { type: "sub_end"; status: string; proposals: string[]; tool_calls: number; seconds: number; result: string }
    | { type: "stopped"; reason: string }
    | { type: "final"; conversation_id: string; run_id?: string; answer: string; proposals: string[]; elapsed_s: number; status?: string; usage?: { input_tokens: number; output_tokens: number } }
    | { type: "error"; error: string; unavailable?: boolean }
  );

export interface RunSummary {
  run_id: string;
  message: string | null;
  conversation_id: string | null;
  status: string;
  tool_calls: number;
  proposals: number;
  elapsed_s: number | null;
}

export interface SessionSummary {
  id: string;
  title: string;
  created: string;
  updated: string;
  turns: number;
  last_status?: string;
}

export interface SessionTurn {
  message: string;
  run_id: string;
  status: string;
  answer: string | null;
  events: StreamEvent[];
  running: boolean;
}

export interface SessionDetail {
  id: string;
  title: string;
  turns: SessionTurn[];
  active_run: string | null;
  context_messages: number;
}

async function ok<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const b = await res.json();
      if (b?.detail) msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail);
    } catch {
      /* keep status text */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const agentStatus = () => fetch("/api/agent/status").then((r) => ok<AgentStatus>(r));
export const listProposals = () => fetch("/api/agent/proposals").then((r) => ok<{ proposals: Proposal[] }>(r));
export const approveProposal = (id: string) =>
  fetch(`/api/agent/proposals/${id}/approve`, { method: "POST" }).then((r) => ok<Record<string, unknown>>(r));
export const rejectProposal = (id: string) =>
  fetch(`/api/agent/proposals/${id}/reject`, { method: "POST" }).then((r) => ok<Record<string, unknown>>(r));

const J = { "Content-Type": "application/json" };

/** Starts a background run; follow it with streamRun. */
export const startChat = (message: string, conversationId: string | null) =>
  fetch("/api/agent/chat", { method: "POST", headers: J, body: JSON.stringify({ message, conversation_id: conversationId }) }).then((r) =>
    ok<{ run_id: string; conversation_id: string }>(r),
  );

/** Follows a run's event log (newline-delimited JSON) from line `after` until it ends. */
export async function streamRun(runId: string, after: number, onEvent: (e: StreamEvent) => void, signal?: AbortSignal): Promise<void> {
  const res = await fetch(`/api/agent/runs/${runId}/stream?after=${after}`, { signal });
  if (!res.ok || !res.body) {
    onEvent({ type: "error", error: `${res.status} ${res.statusText}` });
    return;
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      let ev: StreamEvent;
      try {
        ev = JSON.parse(line) as StreamEvent;
      } catch {
        ev = { type: "error", error: `Unreadable event from the server: ${line.slice(0, 200)}` };
      }
      onEvent(ev);
    }
  }
}

export const listSessions = () => fetch("/api/agent/sessions").then((r) => ok<{ sessions: SessionSummary[] }>(r));
export const getSession = (id: string) => fetch(`/api/agent/sessions/${id}`).then((r) => ok<SessionDetail>(r));
export const deleteSession = (id: string) => fetch(`/api/agent/sessions/${id}`, { method: "DELETE" }).then((r) => ok<unknown>(r));
export const getMemory = () => fetch("/api/agent/memory").then((r) => ok<{ memory: MemoryItem[] }>(r));
export const addMemory = (text: string) =>
  fetch("/api/agent/memory", { method: "POST", headers: J, body: JSON.stringify({ text }) }).then((r) => ok<{ added: MemoryItem }>(r));
export const deleteMemory = (id: string) => fetch(`/api/agent/memory/${id}`, { method: "DELETE" }).then((r) => ok<unknown>(r));

/** Fired after an approval so the app re-reads /api/defaults and refreshes the product shelf. */
export const CATALOGUE_EVENT = "momo:catalogue-changed";

export const stopRun = (id: string) => fetch(`/api/agent/runs/${id}/stop`, { method: "POST" }).then((r) => ok<{ stopping: string }>(r));
