/* The firm database (api/firm_routes.py): client book, run history, audit log; and the firm assistant (copilot). */
import type { Inputs, Policy, Trace } from "./types";
import type { StreamEvent } from "./agentTypes";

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
const J = { "Content-Type": "application/json", "X-Actor": "advisor" };

export interface RunSummaryFields {
  verdict?: "switch" | "retain" | "no_plan_meets_target";
  scope?: string;
  keep_current?: boolean;
  best_label?: string;
  success?: number;
  success_current?: number;
  return?: number | null;
  return_current?: number | null;
  ce_gain?: number | null;
  switching_cost?: number;
  n_paths?: number;
  n_plans?: number;
  total_value?: number;
  risk_profile?: string;
  client_name?: string;
}

export interface RunRow {
  id: string;
  client_id: string | null;
  client_name?: string | null;
  status: "queued" | "running" | "done" | "error" | "interrupted";
  source: "ui" | "assistant" | "api";
  label: string;
  note: string;
  starred: boolean;
  settings?: { n_paths?: number; scenario?: string; mix_method?: string; policy_enabled?: boolean };
  progress?: { label?: string; step?: number; of?: number } | null;
  summary?: RunSummaryFields | null;
  error?: string | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  seconds?: number | null;
}

export interface ClientRow {
  id: string;
  name: string;
  status: "active" | "archived";
  notes: string;
  tags: string[];
  advisor: string;
  created_at: string;
  updated_at: string;
  age?: number;
  retirement_age?: number;
  state?: string;
  risk_tolerance?: string;
  total_value?: number | null;
  risk_profile?: string | null;
  n_holdings?: number;
  pending_actions?: number;
  /** the profile differs from the one the latest analysis used */
  profile_changed?: boolean;
  settings?: ClientSettings;
  n_runs: number;
  last_run?: { id: string; status: string; summary?: RunSummaryFields | null; created_at: string } | null;
}

/** Saved with the client: how their analyses run and whether the house policy applies. */
export interface ClientSettings {
  policy_on?: boolean;
  run?: { nPaths?: number; method?: string; nMixes?: number; stability?: boolean; scenario?: string };
}

export interface ClientInputs {
  client: ClientRow;
  persona: Inputs["persona"];
  products: Inputs["products"];
  correlations: Inputs["correlations"];
  policy: Policy;
  policy_override: boolean;
}

export interface AuditRow {
  id: number;
  ts: string;
  actor: string;
  action: string;
  client_id: string | null;
  run_id: string | null;
  detail: Record<string, unknown>;
}

export const listClients = (q = "", status = "active") =>
  fetch(`/api/clients?q=${encodeURIComponent(q)}&status=${status}&limit=1000`).then((r) => ok<ClientRow[]>(r));
export const getClientInputs = (id: string) => fetch(`/api/clients/${id}/inputs`).then((r) => ok<ClientInputs>(r));
export const createClient = (body: { name: string; template?: string; notes?: string; persona?: unknown; products?: unknown }) =>
  fetch("/api/clients", { method: "POST", headers: J, body: JSON.stringify(body) }).then((r) => ok<ClientRow>(r));
export const patchClient = (id: string, patch: Record<string, unknown>) =>
  fetch(`/api/clients/${id}`, { method: "PATCH", headers: J, body: JSON.stringify(patch) }).then((r) => ok<ClientRow>(r));
export const deleteClient = (id: string) => fetch(`/api/clients/${id}`, { method: "DELETE", headers: J }).then((r) => ok<unknown>(r));
export const listRuns = (clientId?: string, limit = 50) =>
  fetch(clientId ? `/api/clients/${clientId}/runs?limit=${limit}` : `/api/runs?limit=${limit}`).then((r) => ok<RunRow[]>(r));
export const getRun = (id: string) => fetch(`/api/runs/${id}`).then((r) => ok<RunRow>(r));
export const patchRun = (id: string, patch: Partial<Pick<RunRow, "label" | "note" | "starred">>) =>
  fetch(`/api/runs/${id}`, { method: "PATCH", headers: J, body: JSON.stringify(patch) }).then((r) => ok<RunRow>(r));
export const deleteRun = (id: string) => fetch(`/api/runs/${id}`, { method: "DELETE", headers: J }).then((r) => ok<unknown>(r));
export const listAudit = (clientId?: string, limit = 100) =>
  fetch(`/api/audit?limit=${limit}${clientId ? `&client_id=${clientId}` : ""}`).then((r) => ok<AuditRow[]>(r));

/** One page of a list the server pages, with the total for the same filter (X-Total-Count). */
export interface Page<T> {
  rows: T[];
  total: number;
}
const paged = <T,>(res: Response): Promise<Page<T>> =>
  ok<T[]>(res).then((rows) => ({ rows, total: Number(res.headers.get("X-Total-Count") ?? rows.length) }));
export const listAuditPage = (opts: { clientId?: string; offset: number; limit: number; kind?: "changes" | "documents" | "ai" }) =>
  fetch(
    `/api/audit?limit=${opts.limit}&offset=${opts.offset}${opts.clientId ? `&client_id=${opts.clientId}` : ""}${opts.kind ? `&kind=${opts.kind}` : ""}`,
  ).then((r) => paged<AuditRow>(r));
export const listRunsPage = (opts: { clientId?: string; offset: number; limit: number }) =>
  fetch(
    opts.clientId ? `/api/clients/${opts.clientId}/runs?limit=${opts.limit}&offset=${opts.offset}` : `/api/runs?limit=${opts.limit}&offset=${opts.offset}`,
  ).then((r) => paged<RunRow>(r));
export interface ActionRow {
  id: string;
  client_id: string | null;
  run_id: string | null;
  session_id: string | null;
  kind: string;
  args: Record<string, unknown>;
  title: string;
  detail?: {
    changes?: { field: string; key: string; from: unknown; to: unknown }[];
    note?: string;
    holdings_to?: { product_id: string; value: number; account: string }[];
    mapping_notes?: string[];
  } | null;
  status: "pending" | "done" | "declined" | "failed";
  result?: Record<string, unknown> | null;
  error?: string | null;
  created_at: string;
  decided_at?: string | null;
}
export const getAction = (id: string) => fetch(`/api/actions/${id}`).then((r) => ok<ActionRow>(r));
export const listActions = (clientId?: string, status?: string) =>
  fetch(`/api/actions?limit=100${clientId ? `&client_id=${clientId}` : ""}${status ? `&status=${status}` : ""}`).then((r) => ok<ActionRow[]>(r));
export const decideAction = (id: string, approve: boolean) =>
  fetch(`/api/actions/${id}/${approve ? "approve" : "decline"}`, { method: "POST", headers: J }).then((r) => ok<{ action: ActionRow; ui: UIAction[] }>(r));

export interface AIRow {
  id: string;
  run_id: string;
  task: string;
  args?: Record<string, unknown> | null;
  status: string;
  result?: unknown;
  error?: string | null;
  created_at: string;
  finished_at?: string | null;
  run_created?: string;
  headline?: string;
}
export const listClientAI = (clientId: string, tasks?: string[]) =>
  fetch(`/api/clients/${clientId}/ai${tasks ? `?task=${tasks.join(",")}` : ""}`).then((r) => ok<AIRow[]>(r));
export const listRunAI = (runId: string) => fetch(`/api/runs/${runId}/ai`).then((r) => ok<AIRow[]>(r));
export const deleteClientAI = (clientId: string, id: string) =>
  fetch(`/api/clients/${clientId}/ai/${id}`, { method: "DELETE", headers: J }).then((r) => ok<unknown>(r));

export interface DocumentRow {
  id: string;
  name: string;
  kind: string;
  mime?: string;
  size?: number;
  note?: string;
  chars?: number;
  has_preview: boolean;
  created_at: string;
}
export const listDocuments = (clientId: string) => fetch(`/api/clients/${clientId}/documents`).then((r) => ok<DocumentRow[]>(r));
export const getDocument = (clientId: string, id: string) =>
  fetch(`/api/clients/${clientId}/documents/${id}`).then((r) => ok<DocumentRow & { text?: string }>(r));
export const removeDocument = (clientId: string, id: string) =>
  fetch(`/api/clients/${clientId}/documents/${id}`, { method: "DELETE", headers: J }).then((r) => ok<unknown>(r));

export interface Activity {
  audit: AuditRow[];
  runs: RunRow[];
  ai: AIRow[];
  actions: ActionRow[];
  documents: DocumentRow[];
  conversations: { id: string; title: string; updated: string; turns: number }[];
}
export const clientActivity = (clientId: string) => fetch(`/api/clients/${clientId}/activity`).then((r) => ok<Activity>(r));

export const firmStatus = () => fetch("/api/firm/status").then((r) => ok<{ ok: boolean; backend?: string; clients?: number; error?: string }>(r));

/** A finished run's full result (the trace), from the database. */
export async function loadTrace(runId: string): Promise<Trace> {
  const s = await fetch(`/api/run/${runId}`).then((r) => ok<{ status: string; trace?: Trace }>(r));
  if (s.status !== "done" || !s.trace) throw new Error("That analysis has not finished.");
  return s.trace;
}

// ---------------------------------------------------------------- the firm assistant (copilot)

export type UIAction =
  | { kind: "navigate"; page: string; tab?: string }
  | { kind: "open_client"; client_id: string; tab?: string }
  | { kind: "open_run"; run_id: string; page?: string; tab?: string }
  | { kind: "clients_changed" }
  | { kind: "client_changed"; client_id: string }
  | { kind: "run_started"; run_id: string; client_id: string }
  | { kind: "client_deleted"; client_id: string };

export interface ChartSpec {
  kind: "bar" | "line" | "area" | "pie";
  title: string;
  labels: string[];
  series: { name: string; values: number[] }[];
  format: "usd" | "pct" | "number";
}
export interface TableSpec {
  title: string;
  columns: string[];
  rows: unknown[][];
}

export type CopilotEvent =
  | StreamEvent
  | ({ t?: number; _i?: number; sub?: string } & (
      | { type: "ui"; action: UIAction; ts: number }
      | { type: "chart"; spec: ChartSpec }
      | { type: "table"; spec: TableSpec }
      | { type: "progress"; run_id?: string; text: string }
      | { type: "action"; action: ActionRow }
    ));

export interface Attachment {
  id: string;
  name: string;
  kind: "pdf" | "sheet" | "text" | "image";
  size: number;
  chars: number;
  note: string;
  has_preview: boolean;
}

export async function uploadAttachment(file: File, clientId?: string | null): Promise<Attachment> {
  const fd = new FormData();
  fd.append("file", file);
  const q = clientId ? `?client_id=${encodeURIComponent(clientId)}` : "";
  return fetch(`/api/agent/attachments${q}`, { method: "POST", body: fd }).then((r) => ok<Attachment>(r));
}

export const startCopilot = (message: string, conversationId: string | null, attachments: string[], screen: Record<string, unknown>) =>
  fetch("/api/agent/chat", {
    method: "POST",
    headers: J,
    body: JSON.stringify({ message, conversation_id: conversationId, kind: "copilot", attachments, screen }),
  }).then((r) => ok<{ run_id: string; conversation_id: string }>(r));

export const listCopilotSessions = () =>
  fetch("/api/agent/sessions?kind=copilot").then((r) => ok<{ sessions: { id: string; title: string; updated: string; turns: number }[] }>(r));
