import { goalGap } from "./components/GoalGap";
import { clsx } from "clsx";
import { MotionConfig, motion } from "motion/react";
import { CircleHelp, Cloud, CloudOff, Loader2, Maximize2, Menu, Minimize2, Play, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { policyErrors } from "./components/PolicyCard";
import { RunProgress, runPct, type RunStatus } from "./components/RunProgress";
import { ClientSwitcher, ErrorCard, RunSettingsDrawer, RunStatusChip, Sidebar, ThemeToggle, Toast, settingsSummary, store, type RunSettings } from "./components/Shell";
import { TOUR_AFTER_RUN, TOUR_BEFORE_RUN, TourCard } from "./components/Tour";
import { Button, Callout, EmptyState, IconButton } from "./components/ui";
import { fetchDefaults, pollRun, startRunJob } from "./lib/api";
import { Copilot, type Screen } from "./components/Copilot";
import { getClientInputs, getRun, listClients, listRuns, loadTrace, patchClient, type ClientRow, type ClientSettings, type UIAction } from "./lib/firm";
import { onCopilotDone, onCopilotRequest, onOpenCopilotSession, type CopilotRequest } from "./lib/copilotBus";
import { ClientsStage } from "./stages/ClientsStage";
import { ClientOverviewStage } from "./stages/ClientOverviewStage";
import { ScenariosStage } from "./stages/ScenariosStage";
import { HistoryStage } from "./stages/HistoryStage";
import { MarketStage } from "./stages/MarketStage";
import { CATALOGUE_EVENT } from "./lib/agentTypes";
import { setChartTheme, type Theme } from "./lib/colors";
import { pct, usdCompact } from "./lib/format";
import { FLOW, PAGE, useRoute, type PageKey } from "./lib/nav";
import type { Defaults, Inputs, Policy, Product, RunOpts, Trace } from "./lib/types";
import { EngineStage } from "./stages/EngineStage";
import { EvaluatorStage } from "./stages/EvaluatorStage";
import { ClientStage, PolicyStage } from "./stages/InputsStage";
import { PlansStage } from "./stages/PlansStage";
import { ResultStage } from "./stages/ResultStage";
import { ValidationStage } from "./stages/ValidationStage";
import { ClientNameContext } from "./components/PageFrame";

const QUICK_PATHS = 500;

/* What is open survives a reload: the client, the analysis on screen, and an analysis still running. */
interface Workspace {
  clientId?: string | null;
  runId?: string | null;
  job?: string | null;
}
const WS_KEY = "momo.workspace";
function readWs(): Workspace {
  try {
    return JSON.parse(store.get(WS_KEY) ?? "{}") as Workspace;
  } catch {
    return {};
  }
}
function writeWs(patch: Workspace) {
  store.set(WS_KEY, JSON.stringify({ ...readWs(), ...patch }));
}
const SETTINGS_KEY = "momo.runSettings";
type Settings = Omit<RunSettings, "market">;

function initialTheme(): Theme {
  const t = store.get("momo.theme");
  if (t === "dark" || t === "light") return t;
  return "light";
}

function defaultSettings(): Settings {
  let saved: Partial<RunSettings> = {};
  try {
    saved = JSON.parse(store.get(SETTINGS_KEY) ?? "{}") as Partial<RunSettings>;
  } catch {
    /* ignore */
  }
  const { market: _m, ...rest } = saved;
  void _m;
  return {
    nPaths: 2000,
    method: "frontier",
    nMixes: 7,
    stability: false,
    ...rest,
    scenario: new URLSearchParams(window.location.search).get("scenario") === "stochastic_cma" ? "stochastic_cma" : (rest.scenario ?? "base"),
  } as Settings;
}

/** What is saved with the client: the profile, their changes to products, a policy exception, and their settings. */
function clientRecord(inputs: Inputs, catalogue: Product[], policy: Policy | null, house: Policy | null | undefined, policyOn: boolean, settings: Settings) {
  const firm = new Map(catalogue.map((p) => [p.id, JSON.stringify(p)]));
  const products = inputs.products.filter((p) => firm.get(p.id) !== JSON.stringify(p));
  const override = policy && house && JSON.stringify(policy) !== JSON.stringify(house) ? policy : null;
  const s: ClientSettings = { policy_on: policyOn, run: { nPaths: settings.nPaths, method: settings.method, nMixes: settings.nMixes, stability: settings.stability, scenario: settings.scenario } };
  return { persona: inputs.persona, products, policy: override, settings: s };
}

export default function App() {
  // ---------------------------------------------------------------- theme
  const [theme, setTheme] = useState<Theme>(initialTheme);
  setChartTheme(theme); // charts read colours during render
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-theme-switching", "");
    root.dataset.theme = theme;
    store.set("momo.theme", theme);
    const t = setTimeout(() => root.removeAttribute("data-theme-switching"), 50);
    return () => clearTimeout(t);
  }, [theme]);

  // ---------------------------------------------------------------- state
  const [route, navigate] = useRoute();
  const [defaults, setDefaults] = useState<Defaults | null>(null);
  const [inputs, setInputs] = useState<Inputs | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [selected, setSelected] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [runStatus, setRunStatus] = useState<RunStatus | null>(null);
  const [runSentAt, setRunSentAt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [runSnap, setRunSnap] = useState("");
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [policyOn, setPolicyOn] = useState(true);
  const [settings, setSettings] = useState<Settings>(defaultSettings);
  useEffect(() => store.set(SETTINGS_KEY, JSON.stringify(settings)), [settings]);

  // ---------------------------------------------------------------- the firm: client, saved runs, copilot
  const [clientId, setClientId] = useState<string | null>(null);
  const [client, setClient] = useState<ClientRow | null>(null);
  const [clients, setClients] = useState<ClientRow[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [firmBump, setFirmBump] = useState(0);
  const [save, setSave] = useState<{ state: "idle" | "pending" | "saving" | "saved" | "error"; error?: string }>({ state: "idle" });
  const [copilotOpen, setCopilotOpen] = useState(() => store.get("momo.copilot.open") === "1");
  const [copilotWide, setCopilotWide] = useState(() => store.get("momo.copilot.wide") === "1");
  const [request, setRequest] = useState<CopilotRequest | null>(null);
  const [sessionReq, setSessionReq] = useState<{ id: string; n: number } | null>(null);
  useEffect(() => store.set("momo.copilot.open", copilotOpen ? "1" : "0"), [copilotOpen]);
  useEffect(() => store.set("momo.copilot.wide", copilotWide ? "1" : "0"), [copilotWide]);
  const lastSaved = useRef<string>("");
  const clientRef = useRef<string | null>(null);
  clientRef.current = clientId;
  const traceRef = useRef<Trace | null>(null);
  traceRef.current = trace;
  const defaultsRef = useRef<Defaults | null>(null);
  defaultsRef.current = defaults;
  const pollStop = useRef<{ stop: boolean } | null>(null);
  const [snapPending, setSnapPending] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [tour, setTour] = useState<{ index: number; playing: boolean } | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const runPaths = useRef(2000);
  const closeToast = useCallback(() => setToast(null), []);

  // Results are out of date when what would be sent now differs from what produced them.
  const nowSnap = useMemo(() => JSON.stringify([inputs, policyOn ? policy : null, policyOn, { ...settings, nPaths: 0 }]), [inputs, policy, policyOn, settings]);
  const localDirty = !!trace && !!runSnap && nowSnap !== runSnap;

  // The analysis on screen is out of date if the inputs changed here since it ran, or (after a reload, or a change
  // approved in the copilot) the saved profile differs from the one it used.
  const dirty = localDirty || (!!trace && !!client?.profile_changed && client.last_run?.id === runId);

  // ---------------------------------------------------------------- data
  const refreshClients = useCallback(() => {
    listClients("", "all")
      .then(setClients)
      .catch(() => undefined);
  }, []);
  useEffect(refreshClients, [refreshClients, firmBump]);
  useEffect(() => onCopilotDone(() => setFirmBump((x) => x + 1)), []);
  // the open client's row (pending approvals, last analysis) follows the client list
  useEffect(() => {
    if (!clientId) return;
    const row = clients.find((c) => c.id === clientId);
    if (row) setClient((cur) => (cur ? { ...cur, ...row } : row));
  }, [clients, clientId]);

  /** Load a client's saved record into the app (does not touch the result on screen). */
  const loadClient = useCallback(async (id: string) => {
    const ci = await getClientInputs(id);
    const d = defaultsRef.current;
    const inp: Inputs = { persona: ci.persona, products: ci.products, correlations: ci.correlations };
    const cs = ci.client.settings ?? {};
    const pOn = cs.policy_on ?? true;
    const st: Settings = { ...defaultSettings(), ...((cs.run ?? {}) as Partial<Settings>) };
    setInputs(inp);
    setPolicy(ci.policy);
    setPolicyOn(pOn);
    setSettings(st);
    lastSaved.current = JSON.stringify(clientRecord(inp, d?.products ?? [], ci.policy, d?.policy, pOn, st));
    setClient(ci.client);
    setClientId(id);
    setSave({ state: "idle" });
    writeWs({ clientId: id });
    return ci;
  }, []);

  /** Show a saved analysis (and its client) exactly as it was. */
  const showRun = useCallback(
    async (id: string) => {
      const meta = await getRun(id);
      if (meta.client_id && meta.client_id !== clientRef.current) await loadClient(meta.client_id);
      const t = await loadTrace(id);
      setTrace(t);
      setSelected(t.recommendation.best_id);
      setRunId(id);
      setSnapPending(true);
      writeWs({ runId: id });
      return t;
    },
    [loadClient],
  );

  /** Follow an analysis to the end: one started here, one running before a reload, or one the copilot started. */
  const followRun = useCallback(
    async (job: string, opts: { snap?: string; navigateTo?: PageKey | null } = {}) => {
      if (pollStop.current) pollStop.current.stop = true;
      const sig = { stop: false };
      pollStop.current = sig;
      setLoading(true);
      setError(null);
      setRunStatus(null);
      setRunSentAt(Date.now());
      writeWs({ job });
      try {
        const t = await pollRun(job, setRunStatus, sig);
        if (sig.stop) return;
        setTrace(t);
        setSelected(t.recommendation.best_id);
        setRunId(job);
        if (opts.snap) setRunSnap(opts.snap);
        else setSnapPending(true);
        writeWs({ runId: job, job: null });
        setFirmBump((x) => x + 1);
        setToast(`Analysis complete: ${t.optimizer.candidates.length.toLocaleString()} plans tested on ${t.meta.n_paths.toLocaleString()} futures. Saved to the client's history.`);
        if (opts.navigateTo) navigate(opts.navigateTo);
      } catch (e) {
        if ((e as Error).message !== "stopped") {
          setError((e as Error).message);
          writeWs({ job: null });
          setFirmBump((x) => x + 1);
        }
      } finally {
        if (!sig.stop) setLoading(false);
      }
    },
    [navigate],
  );

  /** If this client has an analysis queued or running (started here, by the copilot, or on another computer),
   *  follow it to the end. Returns whether one was found. */
  const adoptActive = useCallback(
    async (cid: string) => {
      const active = (await listRuns(cid, 5).catch(() => [])).find((r) => r.status === "running" || r.status === "queued");
      if (!active) return false;
      void followRun(active.id);
      return true;
    },
    [followRun],
  );

  // Start-up: the reference data, then whatever was open before the reload.
  const boot = useCallback(async () => {
    setLoadError(null);
    let d: Defaults;
    try {
      d = await fetchDefaults();
    } catch (e) {
      setLoadError(`Cannot reach the engine: ${(e as Error).message}`);
      return;
    }
    setDefaults(d);
    defaultsRef.current = d;
    setPolicy(d.policy ?? null);
    setInputs({ persona: d.persona, products: d.products, correlations: d.correlations });
    const ws = readWs();
    const cid = ws.clientId ?? null;
    let ok = false;
    if (cid) ok = await loadClient(cid).then(() => true).catch(() => false);
    if (!ok) {
      writeWs({ clientId: null, runId: null, job: null });
      return;
    }
    if (ws.runId) await showRun(ws.runId).catch(() => writeWs({ runId: null }));
    else if (cid) {
      const last = (await listRuns(cid, 5).catch(() => [])).find((r) => r.status === "done");
      if (last) await showRun(last.id).catch(() => undefined);
    }
    // An analysis still running when the page was closed carries on, whoever started it.
    if (ws.job) void followRun(ws.job);
    else if (cid) await adoptActive(cid);
  }, [loadClient, followRun, showRun, adoptActive]);
  const booted = useRef(false);
  useEffect(() => {
    if (booted.current) return;
    booted.current = true;
    void boot();
  }, [boot]);

  // Results restored from the database count as up to date with the inputs they were opened with.
  useEffect(() => {
    if (snapPending && inputs) {
      setRunSnap(JSON.stringify([inputs, policyOn ? policy : null, policyOn, { ...settings, nPaths: 0 }]));
      setSnapPending(false);
    }
  }, [snapPending, inputs, policy, policyOn, settings]);

  // Autosave everything that belongs to the client (debounced): profile, product changes, policy, settings.
  const record = useMemo(
    () => (clientId && inputs && defaults ? JSON.stringify(clientRecord(inputs, defaults.products, policy, defaults.policy, policyOn, settings)) : null),
    [clientId, inputs, defaults, policy, policyOn, settings],
  );
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!clientId || !record || record === lastSaved.current) return;
    setSave({ state: "pending" });
    const t = setTimeout(() => {
      setSave({ state: "saving" });
      patchClient(clientId, JSON.parse(record) as Record<string, unknown>)
        .then((c) => {
          lastSaved.current = record;
          setClient((cur) => (cur ? { ...cur, ...c } : c));
          setSave({ state: "saved" });
        })
        .catch((e) => setSave({ state: "error", error: (e as Error).message }));
    }, 900);
    return () => clearTimeout(t);
  }, [record, clientId, retry]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (save.state === "pending" || save.state === "saving" || save.state === "error") e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [save.state]);

  /** Open a client's workspace: their record, and their latest analysis if there is one. */
  const openClient = useCallback(
    async (id: string, page: PageKey = "overview", tab?: string) => {
      try {
        if (id !== clientRef.current || !traceRef.current) {
          if (pollStop.current) pollStop.current.stop = true;
          setLoading(false);
          setTrace(null);
          setRunId(null);
          setRunSnap("");
          setTour(null);
          setError(null);
          writeWs({ runId: null, job: null });
          const ci = await loadClient(id);
          const last = (await listRuns(id, 5).catch(() => [])).find((r) => r.status === "done");
          if (last) await showRun(last.id).catch(() => undefined);
          const running = await adoptActive(id);
          if (running) setToast(`An analysis is running for ${ci.client.name}.`);
        }
        navigate(page, tab);
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [loadClient, showRun, navigate, adoptActive],
  );

  /** Back to the client book with no client open. */
  const closeClient = useCallback(() => {
    if (pollStop.current) pollStop.current.stop = true;
    setLoading(false);
    setClientId(null);
    setClient(null);
    setTrace(null);
    setRunId(null);
    setRunSnap("");
    setSave({ state: "idle" });
    writeWs({ clientId: null, runId: null, job: null });
    const d = defaultsRef.current;
    if (d) {
      setInputs({ persona: d.persona, products: d.products, correlations: d.correlations });
      setPolicy(d.policy ?? null);
    }
    setPolicyOn(true);
    navigate("clients");
  }, [navigate]);

  const openRun = useCallback(
    async (id: string, page: PageKey = "result", tab?: string) => {
      try {
        await showRun(id);
        navigate(page, tab);
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [showRun, navigate],
  );

  const policyInvalid = policyOn && !!policy && policyErrors(policy).length > 0;
  const market = inputs ? `${(inputs.persona as unknown as Record<string, string>).return_distribution ?? "normal"}|${(inputs.persona as unknown as Record<string, string>).inflation_model ?? "stochastic"}` : "normal|stochastic";

  const run = useCallback(
    async (nPathsOverride?: number) => {
      if (!inputs || policyInvalid || !clientId) return;
      const n = nPathsOverride ?? settings.nPaths;
      runPaths.current = n;
      const snapAtStart = nowSnap;
      setLoading(true);
      setError(null);
      setTour(null);
      try {
        setRunStatus(null);
        setRunSentAt(Date.now());
        const job = await startRunJob(
          inputs,
          n,
          { mix_method: settings.method, n_mixes: settings.nMixes, step: 0.1, scenario: settings.scenario, step3: { stability: settings.stability } } as RunOpts,
          policyOn ? (policy ?? undefined) : { enabled: false },
          clientId,
        );
        setFirmBump((x) => x + 1);
        await followRun(job, { snap: snapAtStart, navigateTo: "overview" });
      } catch (e) {
        setError((e as Error).message);
        setLoading(false);
      }
    },
    [inputs, policy, policyOn, policyInvalid, settings, nowSnap, clientId, followRun],
  );

  // ---------------------------------------------------------------- navigation
  const go = useCallback(
    (page: PageKey, tab?: string) => {
      if (PAGE[page].needsClient && !clientRef.current) {
        setToast("Open a client first.");
        navigate("clients");
        return;
      }
      if (PAGE[page].needsRun && !traceRef.current) {
        setToast("This page shows an analysis: run one for this client first.");
        return;
      }
      navigate(page, tab);
    },
    [navigate],
  );

  // The copilot drives the app: what it asks for happens on screen.
  const onCopilotAction = useCallback(
    (a: UIAction) => {
      switch (a.kind) {
        case "navigate": {
          const alias: Record<string, [PageKey, string?]> = { catalogue: ["client", "products"], assistant: ["market", "proposals"], copilot: ["clients"] };
          const [p, t] = alias[a.page] ?? [a.page as PageKey, a.tab];
          if (p in PAGE) go(p, t ?? a.tab);
          break;
        }
        case "open_client":
          void openClient(a.client_id, a.tab ? "client" : "overview", a.tab || undefined);
          break;
        case "open_run":
          void openRun(a.run_id, (a.page && a.page in PAGE ? a.page : "result") as PageKey, a.tab);
          break;
        case "clients_changed":
          setFirmBump((x) => x + 1);
          break;
        case "client_changed":
          setFirmBump((x) => x + 1);
          if (a.client_id === clientRef.current) void loadClient(a.client_id).catch(() => undefined);
          break;
        case "client_deleted":
          setFirmBump((x) => x + 1);
          if (a.client_id === clientRef.current) closeClient();
          break;
        case "run_started":
          setFirmBump((x) => x + 1);
          // The copilot may have opened this client a moment ago; give that a second to land.
          setTimeout(() => {
            if (a.client_id === clientRef.current) void followRun(a.run_id);
          }, 1500);
          break;
      }
    },
    [go, openClient, openRun, loadClient, followRun, closeClient],
  );

  // One copilot: pages open it with a request; Ctrl+K toggles it.
  useEffect(
    () =>
      onCopilotRequest((r) => {
        setCopilotOpen(true);
        setRequest(r);
      }),
    [],
  );
  useEffect(
    () =>
      onOpenCopilotSession((id) => {
        setCopilotOpen(true);
        setSessionReq((s) => ({ id, n: (s?.n ?? 0) + 1 }));
      }),
    [],
  );
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCopilotOpen((o) => !o);
      }
      if (e.key === "Escape" && copilotWide) setCopilotWide(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [copilotWide]);

  // After a product proposal is approved: re-read the catalogue and merge new/updated products into the inputs.
  useEffect(() => {
    const onChange = (ev: Event) => {
      const d = (ev as CustomEvent<{ added: string[]; updated: string[] }>).detail;
      fetchDefaults().then((fresh) => {
        setDefaults((cur) => (cur ? { ...cur, products: fresh.products, correlations: fresh.correlations, market: fresh.market } : fresh));
        setInputs((cur) => {
          if (!cur) return cur;
          const touched = new Set([...(d?.added ?? []), ...(d?.updated ?? [])]);
          const have = new Map(cur.products.map((p) => [p.id, p]));
          const products = fresh.products.map((p) => (touched.has(p.id) ? p : (have.get(p.id) ?? p)));
          return { ...cur, products, correlations: fresh.correlations };
        });
      });
    };
    window.addEventListener(CATALOGUE_EVENT, onChange);
    return () => window.removeEventListener(CATALOGUE_EVENT, onChange);
  }, []);

  // ?autorun=1 runs the model once on load for the open client (used for screenshots and demos).
  const autorun = useRef(false);
  useEffect(() => {
    if (!inputs || !clientId || autorun.current || !new URLSearchParams(window.location.search).get("autorun")) return;
    autorun.current = true;
    void run();
  }, [inputs, clientId, run]);

  // Pages fall back when what they show is missing: no client → the client book; no analysis → the overview.
  const page: PageKey = PAGE[route.page].needsClient && !clientId ? "clients" : PAGE[route.page].needsRun && !trace ? "overview" : route.page;
  const tab = page === route.page ? route.tab : (PAGE[page].tabs[0]?.key ?? "");

  useEffect(() => {
    window.scrollTo({ top: 0 });
    setNavOpen(false);
  }, [page, tab]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      const tag = el?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || el?.isContentEditable || el?.closest?.("[role=dialog],[role=tablist],[role=listbox],aside")) return;
      if (e.altKey || e.metaKey || e.ctrlKey || !clientId) return;
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const avail = FLOW.filter((p) => !PAGE[p].needsRun || trace);
      const i = avail.indexOf(page);
      const next = avail[(i < 0 ? 0 : i) + (e.key === "ArrowRight" ? 1 : -1)];
      if (next) navigate(next);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, trace, navigate, clientId]);

  // ---------------------------------------------------------------- tour
  const tourSteps = trace ? TOUR_AFTER_RUN : TOUR_BEFORE_RUN;
  const tourAt = useCallback(
    (i: number) => {
      const k = Math.max(0, Math.min(tourSteps.length - 1, i));
      const s = tourSteps[k];
      setTour((t) => ({ index: k, playing: t?.playing ?? false }));
      navigate(s.page, s.tab);
    },
    [tourSteps, navigate],
  );
  const startTour = useCallback(() => {
    setTour({ index: 0, playing: false });
    navigate(tourSteps[0].page, tourSteps[0].tab);
  }, [tourSteps, navigate]);

  // ---------------------------------------------------------------- inputs
  const resetPolicy = () => {
    if (defaults?.policy) setPolicy(defaults.policy);
    setPolicyOn(true);
  };
  const resetAll = () => {
    if (!defaults || !clientId) return;
    void loadClient(clientId).then(() => setToast("Reloaded the client's saved record."));
  };
  const changeSettings = (patch: Partial<RunSettings>) => {
    const { market: m, ...rest } = patch;
    if (Object.keys(rest).length) setSettings((s) => ({ ...s, ...rest }));
    if (m && inputs) {
      const [return_distribution, inflation_model] = m.split("|");
      setInputs({ ...inputs, persona: { ...inputs.persona, return_distribution, inflation_model } as typeof inputs.persona });
    }
  };

  // ---------------------------------------------------------------- sidebar summaries
  const summaries = useMemo<Partial<Record<PageKey, string>>>(() => {
    if (!trace) return {};
    const h = String(trace.inputs.persona.horizon_age);
    const best = trace.engine[trace.recommendation.best_id];
    const feasible = Object.values(trace.evaluator.checks).filter((c) => c.feasible).length;
    const v = (trace as unknown as { validation?: { stress_replays?: { within_target?: boolean }[] } }).validation;
    const n = v?.stress_replays?.length ?? 0;
    const ok = v?.stress_replays?.filter((r) => r.within_target).length ?? 0;
    return {
      plans: `${trace.optimizer.candidates.length.toLocaleString()} plans`,
      engine: `${trace.meta.n_paths.toLocaleString()} futures`,
      evaluator: `${feasible.toLocaleString()} pass · ${trace.evaluator.n_tied} tied`,
      result: goalGap(trace) ? `Best available · ${pct(best.success_probability)} of ${pct(trace.inputs.persona.min_success_probability)} target` : `${trace.recommendation.keep_current ? "Keep" : "Switch"} · ${pct(best.success_probability)} to ${h}`,
      validation: n ? (goalGap(trace) ? "goal out of reach as set" : `${ok}/${n} crises within target`) : undefined,
    };
  }, [trace]);

  const runSettings: RunSettings = { ...settings, market };
  const canRun = !!inputs && !!clientId && !loading && !policyInvalid;
  const runLabel = loading ? "Running…" : trace ? (dirty ? "Re-run analysis" : "Run again") : "Run analysis";
  const progress = loading ? <RunProgress s={runStatus} sentAt={runSentAt} nPaths={runPaths.current} /> : null;
  const clientName = client?.name ?? inputs?.persona.name ?? "";

  const screen: Screen = {
    client_id: clientId,
    client_name: clientId ? clientName : null,
    run_id: clientId ? runId : null,
    page,
    tab,
    context: page === "scenarios" ? { about: "what-if scenarios for the analysis on screen" } : undefined,
  };

  // ---------------------------------------------------------------- page content
  let content: React.ReactNode;
  if (!inputs) {
    content = loadError ? (
      <EmptyState
        title="The engine is not reachable"
        action={
          <Button variant="primary" onClick={() => void boot()}>
            Try again
          </Button>
        }
      >
        {loadError}. If the site was idle it may take a few seconds to start.
      </EmptyState>
    ) : (
      <div className="space-y-4" aria-busy>
        {[120, 260, 180].map((h, i) => (
          <div key={i} className="card animate-pulse" style={{ height: h }} />
        ))}
      </div>
    );
  } else if (page === "clients") {
    content = (
      <ClientsStage
        currentClient={clientId}
        templates={defaults?.personas ?? []}
        refreshKey={firmBump}
        onOpenClient={(id, p, t) => void openClient(id, p ?? "overview", t)}
        onOpenRun={(id) => void openRun(id)}
      />
    );
  } else if (page === "market") {
    content = <MarketStage tab={tab} onTab={(t) => navigate("market", t)} market={defaults?.market} products={defaults?.products ?? []} />;
  } else if (page === "policy") {
    content = (
      <PolicyStage
        inputs={inputs}
        policy={policy}
        policyOn={policyOn}
        onPolicyChange={setPolicy}
        onPolicyOn={setPolicyOn}
        onPolicyReset={resetPolicy}
        clientName={clientId ? clientName : null}
      />
    );
  } else if (!clientId || !client) {
    content = null;
  } else if (page === "overview") {
    content = (
      <ClientOverviewStage
        client={client}
        inputs={inputs}
        trace={trace}
        loading={loading}
        progress={progress}
        dirty={dirty}
        canRun={canRun}
        onRun={() => void run()}
        onQuickRun={() => void run(QUICK_PATHS)}
        onGo={go}
        onAction={onCopilotAction}
        refreshKey={firmBump}
        onChanged={() => setFirmBump((x) => x + 1)}
      />
    );
  } else if (page === "client") {
    content = (
      <ClientStage
        inputs={inputs}
        states={defaults?.states ?? []}
        risk={defaults?.risk}
        onChange={setInputs}
        tab={tab}
        onTab={(t) => navigate("client", t)}
        trace={trace}
        hasRun={!!trace}
        loading={loading}
        onRun={() => void run()}
        canRun={canRun}
        clientId={clientId}
        catalogue={defaults?.products ?? []}
        market={defaults?.market}
        policy={policy}
        policyOn={policyOn}
      />
    );
  } else if (page === "scenarios") {
    content = <ScenariosStage clientId={clientId} clientName={clientName} trace={trace} runId={runId} refreshKey={firmBump} onGoRun={() => navigate("overview")} />;
  } else if (page === "history") {
    content = (
      <HistoryStage
        clientId={clientId}
        clientName={clientName}
        tab={tab}
        onTab={(t) => navigate("history", t)}
        activeRun={runId}
        onOpenRun={(id) => void openRun(id, "overview")}
        onGo={(p, t) => go(p, t)}
        onAction={onCopilotAction}
        refreshKey={firmBump}
      />
    );
  } else if (trace) {
    const onTab = (t: string) => navigate(page, t);
    content =
      page === "plans" ? (
        <PlansStage trace={trace} selected={selected} onSelect={setSelected} tab={tab} onTab={onTab} />
      ) : page === "engine" ? (
        <EngineStage trace={trace} selected={selected} onSelect={setSelected} tab={tab} onTab={onTab} onLedger={() => navigate("result", "transition")} />
      ) : page === "evaluator" ? (
        <EvaluatorStage trace={trace} selected={selected} onSelect={setSelected} tab={tab} onTab={onTab} />
      ) : page === "result" ? (
        <ResultStage
          trace={trace}
          tab={tab}
          onTab={onTab}
          runId={runId}
          onGo={(screen) => {
            const map: Record<string, PageKey> = { inputs: "client", plans: "plans", engine: "engine", evaluator: "evaluator", result: "result", validation: "validation" };
            navigate(map[screen] ?? "overview");
          }}
        />
      ) : (
        <ValidationStage trace={trace} tab={tab} onTab={onTab} />
      );
  }

  const docked = copilotOpen && !copilotWide;
  const sidebarClient = client
    ? {
        name: client.name,
        sub: [client.total_value ? usdCompact(client.total_value) : null, client.risk_profile, client.age ? `age ${client.age}` : null].filter(Boolean).join(" · "),
        pending: client.pending_actions ?? 0,
      }
    : null;

  return (
    <MotionConfig reducedMotion="user">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <Sidebar
        active={page}
        onGo={(p) => go(p)}
        hasRun={!!trace}
        dirty={dirty}
        summaries={summaries}
        open={navOpen}
        onClose={() => setNavOpen(false)}
        client={sidebarClient}
        onCloseClient={closeClient}
        rail={docked}
      />

      <div className={clsx("min-h-full lg:pl-[256px]", docked && "xl:pr-[420px] xl:pl-[64px]")}>
        {/* Top bar: find a client, save state, run status, settings, copilot, run */}
        <header className="sticky top-0 z-30 border-b border-line/[0.08] bg-ink-950/90 backdrop-blur-md">
          <div className="flex h-14 items-center gap-2 px-3 sm:px-5 lg:px-6">
            <IconButton label="Open menu" onClick={() => setNavOpen(true)} className="lg:hidden">
              <Menu size={19} />
            </IconButton>
            <ClientSwitcher
              name={clientId ? clientName : "Find a client"}
              personas={clients
                .filter((c) => c.status === "active")
                .slice(0, 12)
                .map((c) => ({ id: c.id, name: c.name, note: [c.age && `${c.age}`, c.state, c.total_value ? usdCompact(c.total_value) : null, c.risk_profile, c.n_runs ? `${c.n_runs} ${c.n_runs === 1 ? "analysis" : "analyses"}` : "not analysed"].filter(Boolean).join(" · ") }))}
              current={clientId ?? undefined}
              onPick={(id) => void openClient(id, PAGE[page].needsClient && !PAGE[page].needsRun ? page : "overview", PAGE[page].needsClient && !PAGE[page].needsRun ? tab : undefined)}
              onAll={() => navigate("clients")}
              onNew={() => navigate("clients")}
            />
            {clientId && (
              <span className="hidden items-center gap-1 text-xs text-ink-400 md:inline-flex" title={save.state === "error" ? save.error : "Everything for this client saves as you edit"}>
                {save.state === "saving" || save.state === "pending" ? (
                  <>
                    <Loader2 size={12} className="animate-spin" /> Saving
                  </>
                ) : save.state === "error" ? (
                  <button type="button" onClick={() => setRetry((x) => x + 1)} className="inline-flex items-center gap-1 text-bad hover:underline">
                    <CloudOff size={12} /> Not saved, retry
                  </button>
                ) : (
                  <>
                    <Cloud size={12} /> Saved
                  </>
                )}
              </span>
            )}
            <div className="ml-auto flex shrink-0 items-center gap-1.5 sm:gap-2">
              {clientId && (
                <span className={docked ? "hidden 2xl:contents" : "hidden sm:contents"}>
                  <RunStatusChip loading={loading} pct={runPct(runStatus)} hasRun={!!trace} dirty={dirty} onClick={() => navigate("overview")} />
                </span>
              )}
              {clientId && (
                <>
                  <Button variant="ghost" onClick={() => setSettingsOpen(true)} title={settingsSummary(runSettings)} className="max-sm:hidden">
                    <SlidersHorizontal size={15} /> <span className="hidden xl:inline">Run settings</span>
                  </Button>
                  <IconButton label="Run settings" onClick={() => setSettingsOpen(true)} className="sm:hidden">
                    <SlidersHorizontal size={17} />
                  </IconButton>
                </>
              )}
              <IconButton label="Guided tour" onClick={startTour} className="max-sm:hidden">
                <CircleHelp size={17} />
              </IconButton>
              <ThemeToggle theme={theme} onChange={setTheme} />
              <Button variant={copilotOpen ? "accent" : "ghost"} onClick={() => setCopilotOpen((o) => !o)} title="Copilot (Ctrl+K)">
                <Sparkles size={15} /> <span className="hidden md:inline">Copilot</span>
              </Button>
              {clientId && (
                <Button
                  variant="primary"
                  onClick={() => void run()}
                  disabled={!canRun}
                  title={policyInvalid ? "Fix the investment policy errors first" : settingsSummary(runSettings)}
                  className="relative"
                >
                  {loading ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
                  <span className="hidden sm:inline">{runLabel}</span>
                  <span className="sm:hidden">{loading ? "…" : "Run"}</span>
                  {dirty && !loading && <span className="absolute -top-1 -right-1 h-2.5 w-2.5 rounded-full bg-ci ring-2 ring-ink-950" aria-label="inputs changed" />}
                </Button>
              )}
            </div>
          </div>
        </header>

        <main id="main" tabIndex={-1} className="@container mx-auto w-full max-w-[1600px] px-3 pt-5 pb-24 outline-none sm:px-5 lg:px-6 lg:pt-6">
          {loadError && inputs && <ErrorCard error={loadError} onRetry={() => void boot()} onDismiss={() => setLoadError(null)} />}
          {error && <ErrorCard error={error} onRetry={clientId ? () => void run() : undefined} onDismiss={() => setError(null)} />}
          {save.state === "error" && clientId && (
            <Callout tone="bad" className="mb-5" title="Your last change was not saved" action={<Button size="sm" variant="secondary" onClick={() => setRetry((x) => x + 1)}>Try again</Button>}>
              {save.error}
            </Callout>
          )}
          {policyInvalid && clientId && (
            <Callout
              tone="bad"
              className="mb-5"
              title="The investment policy has an error"
              action={
                <Button size="sm" variant="secondary" onClick={() => navigate("policy")}>
                  Fix the policy
                </Button>
              }
            >
              The analysis cannot run until it is fixed.
            </Callout>
          )}
          {dirty && !loading && clientId && PAGE[page].needsRun && (
            <Callout
              tone="warn"
              className="mb-5"
              title="Inputs changed since this analysis"
              action={
                <Button size="sm" variant="secondary" onClick={() => void run()} disabled={!canRun}>
                  Re-run analysis
                </Button>
              }
            >
              The results shown are from the previous inputs.
            </Callout>
          )}
          {loading && PAGE[page].needsClient && page !== "overview" && <div className="mb-5">{progress}</div>}
          <motion.div key={page + "/" + tab + "/" + (clientId ?? "")} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18, ease: "easeOut" }}>
            <ClientNameContext.Provider value={clientId ? clientName : null}>{content}</ClientNameContext.Provider>
          </motion.div>
        </main>
      </div>

      {copilotOpen && (
        <>
          {copilotWide && <div className="fixed inset-0 z-40 bg-ink-100/20" onMouseDown={() => setCopilotWide(false)} aria-hidden />}
          <aside
            className={clsx("fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-line/[0.1] bg-ink-900", copilotWide ? "sm:w-[min(820px,100vw)]" : "sm:w-[420px]")}
            style={{ boxShadow: "var(--shadow-2)" }}
            aria-label="Copilot"
          >
            <div className="flex h-14 items-center gap-2 border-b border-line/[0.08] px-4">
              <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent/10 text-accent">
                <Sparkles size={15} />
              </span>
              <div className="min-w-0">
                <div className="text-sm font-semibold text-ink-100">Copilot</div>
                <div className="truncate text-[11px] text-ink-400">{clientId ? `Working on ${clientName}` : "The whole client book"} · Ctrl+K</div>
              </div>
              <div className="ml-auto flex">
                <IconButton label={copilotWide ? "Narrow panel" : "Wider panel"} onClick={() => setCopilotWide((w) => !w)} className="max-sm:hidden">
                  {copilotWide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
                </IconButton>
                <IconButton label="Close copilot" onClick={() => setCopilotOpen(false)}>
                  <X size={17} />
                </IconButton>
              </div>
            </div>
            <div className="@container min-h-0 flex-1">
              <Copilot compact={!copilotWide} screen={screen} onAction={onCopilotAction} request={request} sessionRequest={sessionReq} />
            </div>
          </aside>
        </>
      )}
      <RunSettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} s={runSettings} onChange={changeSettings} onReset={resetAll} onRun={() => void run()} canRun={canRun} />
      {tour && (
        <TourCard
          steps={tourSteps}
          index={tour.index}
          playing={tour.playing}
          onIndex={tourAt}
          onPlaying={(p) => setTour((t) => (t ? { ...t, playing: p } : t))}
          onClose={() => setTour(null)}
          onRun={trace || !clientId ? undefined : () => void run()}
        />
      )}
      {toast && <Toast onClose={closeToast}>{toast}</Toast>}
    </MotionConfig>
  );
}
