import { clsx } from "clsx";
import { ChevronsUpDown, Crown, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { pct, policyTag } from "../lib/format";
import type { Trace } from "../lib/types";
import { mixName } from "../lib/plan";
import { usePopover } from "./Shell";
import { AllocationBar } from "./ui";

const SHORTLIST = 12;

/** Compact plan picker for the analysis pages: shows the plan being inspected and opens a searchable list of every
 *  plan (current portfolio and the ranked leaders first), with its status from the evaluator. */
export function PlanPicker({ trace, selected, onSelect }: { trace: Trace; selected: string; onSelect: (id: string) => void }) {
  const pop = usePopover();
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const order = trace.meta.product_order;
  const { checks, ranking } = trace.evaluator;
  const best = trace.recommendation.best_id;
  const ciId = trace.recommendation.ci_id;
  const cands = trace.optimizer.candidates;
  const h = String(trace.inputs.persona.horizon_age);
  const mixLabel = useMemo(() => Object.fromEntries(trace.optimizer.mixes.map((m) => [m.id, mixName(trace, m.id)])), [trace]);
  const sel = cands.find((c) => c.id === selected) ?? cands[0];

  const list = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (s) return cands.filter((c) => (c.label + " " + c.id + " " + (mixLabel[c.mix_id] ?? "") + " " + c.policy.text.join(" ")).toLowerCase().includes(s)).slice(0, 200);
    const keep = new Set([ciId, best, ...ranking.slice(0, SHORTLIST), selected]);
    const base = all ? cands : cands.filter((c) => keep.has(c.id));
    return [...base].sort((a, b) => {
      const ra = a.id === ciId ? -1 : (checks[a.id]?.rank ?? 1e9);
      const rb = b.id === ciId ? -1 : (checks[b.id]?.rank ?? 1e9);
      return ra - rb;
    });
  }, [q, all, cands, ciId, best, ranking, selected, checks]);

  const status = (id: string) =>
    id === best ? (
      <span className="inline-flex items-center gap-1 text-best">
        <Crown size={12} /> recommended
      </span>
    ) : id === ciId ? (
      <span className="text-ci">today's plan</span>
    ) : checks[id]?.tied_with_best ? (
      <span className="text-eq">tied with best</span>
    ) : checks[id]?.feasible ? (
      <span className="text-ink-400">#{checks[id].rank} · passes</span>
    ) : (
      <span className="text-bad">fails a limit</span>
    );

  return (
    <div ref={pop.ref} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={pop.open}
        onClick={() => pop.setOpen((o) => !o)}
        className="flex h-11 w-full max-w-[460px] items-center gap-3 rounded-lg border border-line/[0.14] bg-ink-900 px-3 text-left transition-colors hover:border-line/25"
      >
        <span className="min-w-0 flex-1">
          <span className="block text-[11px] leading-tight text-ink-400">Inspecting plan · {status(sel.id)}</span>
          <span className={clsx("block truncate text-[13px] font-medium leading-tight", sel.is_ci ? "text-ci" : "text-ink-100")}>{mixLabel[sel.mix_id] ?? sel.label} <span className="font-normal text-ink-400">· {policyTag(sel.policy)}</span></span>
        </span>
        <span className="hidden w-24 sm:block">
          <AllocationBar weights={sel.weights} order={order} height={6} />
        </span>
        <ChevronsUpDown size={15} className="shrink-0 text-ink-400" />
      </button>
      {pop.open && (
        <div className="pop absolute top-12 right-0 z-40 w-[min(560px,calc(100vw-24px))] @2xl:left-0">
          <div className="flex items-center gap-2 border-b border-line/[0.08] px-3 py-2">
            <Search size={15} className="text-ink-400" />
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={`Search ${cands.length.toLocaleString()} plans (mix, SS age, Roth…)`}
              aria-label="Search plans"
              className="w-full bg-transparent py-1.5 text-sm text-ink-100 outline-none placeholder:text-ink-500"
            />
          </div>
          <div role="listbox" aria-label="Plans" className="max-h-[min(420px,60vh)] overflow-y-auto p-1.5">
            {list.map((c) => {
              const e = trace.engine[c.id];
              return (
                <button
                  key={c.id}
                  type="button"
                  role="option"
                  aria-selected={c.id === selected}
                  onClick={() => {
                    onSelect(c.id);
                    pop.setOpen(false);
                  }}
                  className={clsx(
                    "grid w-full grid-cols-[minmax(0,1fr)_88px] items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-line/[0.05]",
                    c.id === selected && "bg-accent/[0.08]",
                  )}
                >
                  <span className="min-w-0">
                    <span className={clsx("block truncate text-[13px] font-medium", c.is_ci ? "text-ci" : "text-ink-100")}>
                      {mixLabel[c.mix_id] ?? c.label} <span className="font-normal text-ink-400">· {policyTag(c.policy)}</span>
                    </span>
                    <span className="mt-0.5 flex gap-3 text-[11.5px]">
                      {status(c.id)}
                      {e && (
                        <span className="num text-ink-400">
                          vol {pct(e.volatility, 1)} · lasts to {h}: {pct(e.success_probability)}
                        </span>
                      )}
                    </span>
                  </span>
                  <AllocationBar weights={c.weights} order={order} height={6} />
                </button>
              );
            })}
            {list.length === 0 && <p className="px-3 py-6 text-center text-sm text-ink-400">No plan matches.</p>}
          </div>
          {!q && (
            <div className="flex items-center justify-between border-t border-line/[0.08] px-3 py-2 text-xs text-ink-400">
              <span>{all ? `All ${cands.length.toLocaleString()} plans` : `Today's plan and the top ${SHORTLIST}`}</span>
              <button type="button" onClick={() => setAll((x) => !x)} className="font-medium text-accent hover:underline">
                {all ? "Show the shortlist" : `Show all ${cands.length.toLocaleString()}`}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
