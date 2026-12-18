import { clsx } from "clsx";
import {
  Activity,
  AlertTriangle,
  Award,
  Check,
  ChevronsUpDown,
  Keyboard,
  Landmark,
  Layers,
  LayoutDashboard,
  Loader2,
  Lock,
  Moon,
  Package,
  FlaskConical,
  History,
  RotateCcw,
  RotateCw,
  Scale,
  ShieldCheck,
  Sun,
  UserRound,
  X,
  Users,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Theme } from "../lib/colors";
import { personaNote } from "../lib/format";
import { PAGES, type PageKey } from "../lib/nav";
import type { PersonaInfo } from "../lib/types";
import { Badge, Button, Drawer, IconButton, SelectField, Toggle } from "./ui";

// ---------------------------------------------------------------- safe browser storage

export const store = {
  get(key: string): string | null {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key: string, value: string) {
    try {
      window.localStorage.setItem(key, value);
    } catch {
      /* private mode or blocked storage: the app still works, it just won't remember */
    }
  },
};

// ---------------------------------------------------------------- brand

export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="shrink-0">
      <rect width="32" height="32" rx="8" className="fill-accent" />
      <path d="M7 22 L13 14 L18 18 L25 9" stroke="var(--on-accent)" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ThemeToggle({ theme, onChange }: { theme: Theme; onChange: (t: Theme) => void }) {
  const next = theme === "light" ? "dark" : "light";
  return (
    <IconButton label={`Switch to ${next} theme`} onClick={() => onChange(next)}>
      {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
    </IconButton>
  );
}

// ---------------------------------------------------------------- sidebar

const ICON: Record<PageKey, ReactNode> = {
  clients: <Users size={16} />,
  overview: <LayoutDashboard size={16} />,
  client: <UserRound size={16} />,
  result: <Award size={16} />,
  scenarios: <FlaskConical size={16} />,
  history: <History size={16} />,
  plans: <Layers size={16} />,
  engine: <Activity size={16} />,
  evaluator: <Scale size={16} />,
  validation: <ShieldCheck size={16} />,
  market: <Package size={16} />,
  policy: <Landmark size={16} />,
};

export interface SidebarClient {
  name: string;
  sub: string;
  pending: number;
}

export function Sidebar({
  active,
  onGo,
  hasRun,
  dirty,
  summaries,
  open,
  onClose,
  client,
  onCloseClient,
  rail = false,
}: {
  active: PageKey;
  onGo: (p: PageKey) => void;
  hasRun: boolean;
  loading?: boolean;
  dirty: boolean;
  summaries: Partial<Record<PageKey, string>>;
  open: boolean;
  onClose: () => void;
  /** the client whose workspace is open */
  client: SidebarClient | null;
  onCloseClient: () => void;
  /** On wide screens with the copilot docked, the sidebar folds to an icon rail so the page keeps its width. */
  rail?: boolean;
}) {
  const [detailsOpen, setDetailsOpen] = useState(() => store.get("momo.nav.details") !== "0");
  useEffect(() => store.set("momo.nav.details", detailsOpen ? "1" : "0"), [detailsOpen]);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  const item = (p: (typeof PAGES)[number]) => {
    const locked = p.needsRun && !hasRun;
    const on = p.key === active;
    const sum = p.needsRun && hasRun ? summaries[p.key] : undefined;
    return (
      <li key={p.key}>
        <button
          type="button"
          onClick={() => {
            onGo(p.key);
            onClose();
          }}
          aria-current={on ? "page" : undefined}
          title={locked ? "Opens once this client has an analysis" : p.desc}
          className={clsx(
            "group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-left transition-colors",
            on ? "bg-accent/10 text-ink-100" : "text-ink-300 hover:bg-line/[0.05] hover:text-ink-100",
          )}
        >
          <span className={clsx("shrink-0", on ? "text-accent" : locked ? "text-ink-500" : "text-ink-400 group-hover:text-ink-200")}>{ICON[p.key]}</span>
          <span className="min-w-0 flex-1">
            <span className={clsx("block truncate text-[13.5px] font-medium", locked && "text-ink-400")}>{p.title}</span>
            {sum && <span className="block truncate text-[11.5px] text-ink-400">{sum}</span>}
          </span>
          {locked && <Lock size={11} className="shrink-0 text-ink-500" aria-label="locked" />}
          {!locked && p.needsRun && hasRun && dirty && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-ci" aria-label="out of date" />}
        </button>
      </li>
    );
  };
  const group = (g: string) => PAGES.filter((p) => p.group === g);
  const nav = (
    <nav aria-label="Main" className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center gap-2.5 px-4">
        <Logo />
        <div className="min-w-0 leading-tight">
          <div className="text-[15px] font-semibold text-ink-100">MOMO</div>
          <div className="truncate text-[11.5px] text-ink-400">Model for Optimized Money Output</div>
        </div>
        <IconButton label="Close menu" onClick={onClose} className="ml-auto lg:hidden">
          <X size={18} />
        </IconButton>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2.5 pt-1 pb-4">
        <ul className="space-y-0.5">{group("Practice").map(item)}</ul>
        {client ? (
          <div className="mt-3">
            <div className="mx-1 mb-1.5 flex items-start gap-2 rounded-lg border border-line/[0.08] bg-ink-900/60 px-2.5 py-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13px] font-semibold text-ink-100">{client.name}</div>
                <div className="truncate text-[11.5px] text-ink-400">{client.sub}</div>
                {client.pending > 0 && (
                  <div className="mt-1 text-[11.5px] font-medium text-ci">
                    {client.pending} change{client.pending === 1 ? "" : "s"} to approve
                  </div>
                )}
              </div>
              <button type="button" onClick={onCloseClient} className="mt-0.5 rounded p-0.5 text-ink-500 hover:bg-line/[0.06] hover:text-ink-200" aria-label="Close this client" title="Back to the client book">
                <X size={13} />
              </button>
            </div>
            <ul className="space-y-0.5">{group("Client").map(item)}</ul>
            <button
              type="button"
              onClick={() => setDetailsOpen((o) => !o)}
              aria-expanded={detailsOpen}
              className="eyebrow mt-3 flex w-full items-center justify-between px-2.5 pt-1 pb-1.5 hover:text-ink-200"
            >
              Analysis details <ChevronsUpDown size={12} />
            </button>
            {detailsOpen && <ul className="space-y-0.5">{group("Analysis details").map(item)}</ul>}
          </div>
        ) : (
          <p className="mx-2.5 mt-3 rounded-lg border border-dashed border-line/15 px-3 py-2.5 text-xs leading-relaxed text-ink-400">
            Open a client to see their workspace: profile, recommendation, scenarios and history.
          </p>
        )}
        <div className="eyebrow mt-4 px-2.5 pt-1 pb-1.5">Firm</div>
        <ul className="space-y-0.5">{group("Firm").map(item)}</ul>
      </div>
      <div className="hidden shrink-0 items-center gap-2 border-t border-line/[0.07] px-4 py-3 text-[11.5px] text-ink-400 lg:flex">
        <Keyboard size={13} aria-hidden /> <kbd className="num">Ctrl K</kbd> copilot · <kbd className="num">←</kbd>
        <kbd className="num">→</kbd> pages
      </div>
    </nav>
  );
  const railItem = (p: (typeof PAGES)[number]) => {
    const locked = p.needsRun && !hasRun;
    const on = p.key === active;
    return (
      <li key={p.key}>
        <button
          type="button"
          onClick={() => onGo(p.key)}
          aria-current={on ? "page" : undefined}
          aria-label={p.title}
          title={locked ? `${p.title}: opens once this client has an analysis` : p.title}
          className={clsx(
            "relative grid h-9 w-10 place-items-center rounded-lg transition-colors",
            on ? "bg-accent/10 text-accent" : locked ? "text-ink-500 hover:bg-line/[0.05]" : "text-ink-400 hover:bg-line/[0.05] hover:text-ink-100",
          )}
        >
          {ICON[p.key]}
          {!locked && p.needsRun && hasRun && dirty && <span className="absolute top-1.5 right-1.5 h-1.5 w-1.5 rounded-full bg-ci" aria-label="out of date" />}
        </button>
      </li>
    );
  };
  const initials = (client?.name ?? "")
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0])
    .join("")
    .toUpperCase();
  const railNav = (
    <nav aria-label="Main" className="flex h-full flex-col items-center">
      <div className="grid h-14 shrink-0 place-items-center" title="MOMO · Model for Optimized Money Output">
        <Logo />
      </div>
      <div className="flex min-h-0 w-full flex-1 flex-col items-center overflow-y-auto pt-1 pb-4">
        <ul className="space-y-0.5">{group("Practice").map(railItem)}</ul>
        {client && (
          <>
            <div className="my-2.5 h-px w-8 bg-line/[0.1]" />
            <button
              type="button"
              onClick={onCloseClient}
              title={`${client.name}${client.sub ? ` · ${client.sub}` : ""}\nClick to close this client`}
              aria-label={`Close ${client.name}`}
              className="relative mb-1.5 grid h-9 w-9 place-items-center rounded-full bg-accent/10 text-[11.5px] font-semibold text-accent hover:bg-accent/15"
            >
              {initials || "?"}
              {client.pending > 0 && (
                <span className="absolute -top-0.5 -right-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-ci px-1 text-[9.5px] font-bold text-white" aria-label={`${client.pending} to approve`}>
                  {client.pending}
                </span>
              )}
            </button>
            <ul className="space-y-0.5">{group("Client").map(railItem)}</ul>
            {detailsOpen && (
              <>
                <div className="my-2.5 h-px w-8 bg-line/[0.1]" />
                <ul className="space-y-0.5">{group("Analysis details").map(railItem)}</ul>
              </>
            )}
          </>
        )}
        <div className="my-2.5 h-px w-8 bg-line/[0.1]" />
        <ul className="space-y-0.5">{group("Firm").map(railItem)}</ul>
      </div>
    </nav>
  );
  return (
    <>
      <aside className={clsx("fixed inset-y-0 left-0 z-30 hidden w-[256px] border-r border-line/[0.08] bg-sidebar lg:block", rail && "xl:hidden")}>{nav}</aside>
      {rail && <aside className="fixed inset-y-0 left-0 z-30 hidden w-[64px] border-r border-line/[0.08] bg-sidebar xl:block">{railNav}</aside>}
      {open && (
        <div className="fixed inset-0 z-50 bg-ink-100/30 lg:hidden" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
          <aside className="h-full w-[280px] max-w-[85vw] border-r border-line/[0.08] bg-sidebar" style={{ boxShadow: "var(--shadow-2)" }}>
            {nav}
          </aside>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------- popover helper

export function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onNav = () => setOpen(false);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("hashchange", onNav);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("hashchange", onNav);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return { open, setOpen, ref };
}

// ---------------------------------------------------------------- client switcher

export function ClientSwitcher({
  name,
  personas,
  current,
  onPick,
  onAll,
  onNew,
}: {
  name: string;
  personas: PersonaInfo[];
  current?: string;
  onPick: (id: string) => void;
  onAll?: () => void;
  onNew?: () => void;
}) {
  const pop = usePopover();
  return (
    <div ref={pop.ref} className="relative min-w-0 flex-1 sm:flex-initial">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={pop.open}
        onClick={() => pop.setOpen((o) => !o)}
        className="flex h-9 w-full min-w-0 max-w-full sm:w-auto items-center gap-2 rounded-lg border border-line/[0.12] bg-ink-900 pr-2 pl-2.5 text-left transition-colors hover:border-line/25"
      >
        <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-eq/12 text-eq">
          <UserRound size={14} />
        </span>
        <span className="min-w-0">
          <span className="block text-[11px] leading-none font-medium text-ink-400">Client</span>
          <span className="block max-w-[46vw] truncate text-[13px] leading-tight font-medium text-ink-100 sm:max-w-[320px]">{name}</span>
        </span>
        <ChevronsUpDown size={14} className="shrink-0 text-ink-400" />
      </button>
      {pop.open && (
        <div role="listbox" aria-label="Test clients" className="pop absolute top-11 left-0 z-50 w-[min(460px,calc(100vw-24px))] p-1.5">
          <div className="px-2.5 pt-1.5 pb-2 text-xs text-ink-400">Recent clients. Each keeps its own profile and saved analyses.</div>
          {personas.map((p) => (
            <button
              key={p.id}
              type="button"
              role="option"
              aria-selected={p.id === current}
              onClick={() => {
                pop.setOpen(false);
                if (p.id !== current) onPick(p.id);
              }}
              className={clsx("flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-line/[0.05]", p.id === current && "bg-accent/[0.07]")}
            >
              <span className="mt-0.5 w-4 shrink-0 text-accent">{p.id === current && <Check size={15} />}</span>
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-1.5 text-[13px] font-medium text-ink-100">
                  {p.name}
                  {p.has_proposal && <Badge tone="accent">has a proposal</Badge>}
                </span>
                {p.note && <span className="mt-0.5 line-clamp-2 block text-xs leading-relaxed text-ink-400">{personaNote(p.note)}</span>}
              </span>
            </button>
          ))}
          {(onAll || onNew) && (
            <div className="mt-1 flex gap-1.5 border-t border-line/[0.08] px-1 pt-2 pb-1">
              {onAll && (
                <Button size="sm" variant="ghost" onClick={() => { pop.setOpen(false); onAll(); }}>
                  All clients
                </Button>
              )}
              {onNew && (
                <Button size="sm" variant="secondary" onClick={() => { pop.setOpen(false); onNew(); }} className="ml-auto">
                  New client
                </Button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- run settings

export interface RunSettings {
  nPaths: number;
  method: "frontier" | "grid";
  nMixes: number;
  stability: boolean;
  scenario: "base" | "stochastic_cma";
  market: string; // "return_distribution|inflation_model"
}

export const MARKET_MODELS: { value: string; label: string; hint: string }[] = [
  { value: "normal|stochastic", label: "Normal returns, random inflation", hint: "The standard model: yearly returns are bell-shaped; inflation varies and is correlated with returns." },
  { value: "student_t|stochastic", label: "Fat tails (Student t)", hint: "Big losses happen more often than a bell curve suggests." },
  { value: "t_copula|stochastic", label: "Monthly t-copula (joint crashes)", hint: "Assets tend to crash together in bad months." },
  { value: "merton|stochastic", label: "Sudden jumps (Merton)", hint: "Occasional sharp market jumps on top of normal moves." },
  { value: "heston|stochastic", label: "Changing volatility (Heston)", hint: "Calm and turbulent periods; volatility itself moves." },
  { value: "garch|stochastic", label: "Volatility clustering (GARCH)", hint: "A volatile year tends to be followed by another." },
  { value: "regime|stochastic", label: "Calm / stress regimes", hint: "Markets switch between a calm and a stressed state." },
  { value: "bootstrap|stochastic", label: "Historical blocks (bootstrap)", hint: "Replays blocks of real market history." },
  { value: "normal|fixed", label: "Normal returns, fixed inflation", hint: "Inflation is held at the market assumption every year." },
];

export const FUTURES = [
  { value: 500, label: "500 futures · quick preview (about 1 minute)" },
  { value: 1000, label: "1,000 futures · faster" },
  { value: 2000, label: "2,000 futures · standard" },
  { value: 5000, label: "5,000 futures · most precise (slowest)" },
];

export function settingsSummary(s: RunSettings): string {
  const m = MARKET_MODELS.find((x) => x.value === s.market)?.label.split(" (")[0].split(",")[0] ?? "Normal";
  return `${s.nPaths.toLocaleString()} futures · ${m}${s.scenario === "stochastic_cma" ? " · uncertain forecasts" : ""}`;
}

export function RunSettingsDrawer({
  open,
  onClose,
  s,
  onChange,
  onReset,
  onRun,
  canRun,
}: {
  open: boolean;
  onClose: () => void;
  s: RunSettings;
  onChange: (patch: Partial<RunSettings>) => void;
  onReset: () => void;
  onRun: () => void;
  canRun: boolean;
}) {
  const mm = MARKET_MODELS.find((x) => x.value === s.market);
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="Run settings"
      subtitle="How the analysis is run. The defaults suit most clients."
      footer={
        <div className="flex items-center justify-between gap-2">
          <Button variant="ghost" onClick={onReset}>
            <RotateCcw size={14} /> Reset client & policy
          </Button>
          <Button
            variant="primary"
            disabled={!canRun}
            onClick={() => {
              onClose();
              onRun();
            }}
          >
            Run with these settings
          </Button>
        </div>
      }
    >
      <div className="space-y-6 px-5 py-5">
        <Section title="Simulation">
          <SelectField label="Number of market futures" value={s.nPaths} options={FUTURES} onChange={(v) => onChange({ nPaths: v })} hint="More futures give steadier numbers but take longer. Every plan faces the same futures." />
          <SelectField label="Market model" value={s.market} options={MARKET_MODELS.map((m) => ({ value: m.value, label: m.label }))} onChange={(v) => onChange({ market: v })} hint={mm?.hint} />
        </Section>
        <Section title="Market assumptions">
          <div role="radiogroup" aria-label="Scenario" className="grid gap-2">
            {(
              [
                ["base", "Base", "The median of 11 firms' long-term forecasts, the same for every future."],
                ["stochastic_cma", "Uncertain forecasts (stochastic CMA)", "Each future draws its own expected returns from the spread across the firms, so forecast uncertainty is part of the risk."],
              ] as const
            ).map(([v, t, d]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={s.scenario === v}
                onClick={() => onChange({ scenario: v })}
                className={clsx(
                  "flex items-start gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors",
                  s.scenario === v ? "border-accent/60 bg-accent/[0.06]" : "border-line/[0.12] hover:border-line/25",
                )}
              >
                <span className={clsx("mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border", s.scenario === v ? "border-accent" : "border-line/30")}>
                  {s.scenario === v && <span className="h-2 w-2 rounded-full bg-accent" />}
                </span>
                <span>
                  <span className="block text-[13px] font-medium text-ink-100">{t}</span>
                  <span className="block text-xs leading-relaxed text-ink-400">{d}</span>
                </span>
              </button>
            ))}
          </div>
        </Section>
        <Section title="Candidate portfolios">
          <SelectField
            label="How mixes are built"
            value={s.method}
            options={[
              { value: "frontier", label: "Efficient frontier (recommended)" },
              { value: "grid", label: "10% grid (for comparison)" },
            ]}
            onChange={(v) => onChange({ method: v })}
          />
          {s.method === "frontier" && (
            <>
              <label className="block">
                <span className="text-[13px] font-medium text-ink-300">Frontier mixes to sample</span>
                <div className="mt-1.5 flex items-center gap-3">
                  <input
                    type="range"
                    min={1}
                    max={12}
                    value={s.nMixes}
                    onChange={(e) => onChange({ nMixes: +e.target.value })}
                    className="flex-1 accent-[var(--accent)]"
                    aria-label="Frontier mixes"
                  />
                  <span className="num w-8 text-right text-sm text-ink-100">{s.nMixes}</span>
                </div>
                <span className="mt-1 block text-xs text-ink-400">House models and today's portfolio are added on top.</span>
              </label>
              <div>
                <Toggle label="Stability test (re-run on other forecasts, adds about a minute)" checked={s.stability} onChange={(v) => onChange({ stability: v })} />
              </div>
            </>
          )}
        </Section>
      </div>
    </Drawer>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="eyebrow mb-3">{title}</h3>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

// ---------------------------------------------------------------- run status

export function RunStatusChip({ loading, pct, hasRun, dirty, onClick }: { loading: boolean; pct: number; hasRun: boolean; dirty: boolean; onClick: () => void }) {
  const [label, tone, icon] = loading
    ? [`Running · ${pct}%`, "accent", <Loader2 key="l" size={13} className="animate-spin" />]
    : !hasRun
      ? ["Not run yet", "muted", <span key="d" className="h-1.5 w-1.5 rounded-full bg-ink-500" />]
      : dirty
        ? ["Inputs changed", "warn", <AlertTriangle key="w" size={13} />]
        : ["Up to date", "good", <Check key="c" size={13} />];
  return (
    <button
      type="button"
      onClick={onClick}
      className={clsx(
        "hidden h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 text-xs font-medium ring-1 ring-inset transition-colors md:inline-flex",
        tone === "accent" && "bg-eq/10 text-eq ring-eq/25",
        tone === "muted" && "bg-line/[0.04] text-ink-400 ring-line/10",
        tone === "warn" && "bg-ci/10 text-ci ring-ci/25",
        tone === "good" && "bg-best/10 text-best ring-best/25",
      )}
    >
      {icon}
      {label}
    </button>
  );
}

// ---------------------------------------------------------------- errors

export function friendlyError(raw: string): { title: string; body: string } {
  const m = raw.toLowerCase();
  if (m.includes("failed to fetch") || m.includes("networkerror") || m.includes("load failed") || m.includes("cannot reach"))
    return { title: "We could not reach the engine", body: "Check the connection and try again. If the site was idle it may need a few seconds to start." };
  if (m.startsWith("422") || m.includes("must") || m.includes("unknown") || m.includes("between"))
    return { title: "Some inputs need a fix", body: raw.replace(/^422\s+\w+\s*/i, "") };
  if (/^(500|502|503|504)/.test(raw) || m.includes("timeout") || m.includes("longer than"))
    return { title: "The calculation took too long or failed", body: "Try again, or choose fewer futures in Run settings for a quicker run." };
  return { title: "Something went wrong", body: raw };
}

export function ErrorCard({ error, onRetry, onDismiss }: { error: string; onRetry?: () => void; onDismiss: () => void }) {
  const f = friendlyError(error);
  return (
    <div role="alert" className="mb-5 rounded-xl border border-bad/30 bg-bad/[0.06] p-4">
      <div className="flex items-start gap-3">
        <AlertTriangle size={18} className="mt-0.5 shrink-0 text-bad" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="font-medium text-ink-100">{f.title}</div>
          <p className="mt-0.5 text-[13px] text-ink-300">{f.body}</p>
          <details className="mt-2 text-xs text-ink-400">
            <summary className="cursor-pointer">Technical details</summary>
            <code className="mt-1 block break-words">{error}</code>
          </details>
          <div className="mt-3 flex gap-2">
            {onRetry && (
              <Button variant="primary" size="sm" onClick={onRetry}>
                <RotateCw size={14} aria-hidden /> Try again
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={onDismiss}>
              Dismiss
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- toast

export function Toast({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  useEffect(() => {
    const t = setTimeout(onClose, 6000);
    return () => clearTimeout(t);
  }, [onClose]);
  return (
    <div role="status" className="pop fixed bottom-6 left-1/2 z-[55] flex max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center lg:left-[280px] lg:translate-x-0 gap-3 px-4 py-2.5 text-[13px] text-ink-100">
      {children}
      <IconButton label="Dismiss" onClick={onClose} className="-mr-2 h-7 w-7">
        <X size={15} />
      </IconButton>
    </div>
  );
}
