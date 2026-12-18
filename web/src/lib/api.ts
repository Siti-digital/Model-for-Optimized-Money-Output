import type { RunStatus } from "../components/RunProgress";
import type { Defaults, Inputs, Persona, PolicyPayload, RiskProfileResult, RunOpts, Trace } from "./types";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep status text */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const fetchDefaults = (persona?: string) =>
  fetch(persona ? `/api/defaults?persona=${encodeURIComponent(persona)}` : "/api/defaults").then((r) => json<Defaults>(r));

export const fetchSources = () => fetch("/api/data/sources").then((r) => json<Record<string, unknown>>(r));

/** Queue an analysis on the engine (recorded in the firm database under the client); returns its id. */
export async function startRunJob(inputs: Inputs, nPaths: number, opts: RunOpts, policy?: PolicyPayload, clientId?: string | null): Promise<string> {
  const start = await fetch("/api/run/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...inputs, n_paths: nPaths, ...opts, ...(policy ? { policy } : {}), client_id: clientId ?? null, source: "ui" }),
  }).then((r) => json<{ job: string }>(r));
  return start.job;
}

/** Follow an analysis until it is done (a run takes about a minute; proxies cut long requests). Works for a run
 *  started before a reload: the engine and the database both know it. */
export async function pollRun(job: string, onProgress?: (status: RunStatus) => void, signal?: { stop: boolean }): Promise<Trace> {
  const t0 = Date.now();
  for (;;) {
    await new Promise((res) => setTimeout(res, 2500));
    if (signal?.stop) throw new Error("stopped");
    const s = await fetch(`/api/run/${job}`).then((r) => json<RunStatus & { trace?: Trace }>(r));
    if (s.status === "done" && s.trace) return s.trace;
    onProgress?.(s);
    if (Date.now() - t0 > 30 * 60 * 1000) throw new Error("The analysis took longer than 30 minutes.");
  }
}

/** Start an analysis, then poll until it is done. */
export async function runPipeline(inputs: Inputs, nPaths: number, opts: RunOpts, policy?: PolicyPayload,
  onProgress?: (status: RunStatus) => void): Promise<Trace> {
  return pollRun(await startRunJob(inputs, nPaths, opts, policy), onProgress);
}

export const fetchRiskProfile = (persona: Persona, signal?: AbortSignal) =>
  fetch("/api/risk-profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ persona }),
    signal,
  }).then((r) => json<RiskProfileResult>(r));
