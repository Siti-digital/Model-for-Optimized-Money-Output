import { clsx } from "clsx";
import { motion } from "motion/react";
import { CheckCircle2, CircleSlash, GitCompare, RefreshCw, XCircle } from "lucide-react";
import { ACCOUNT_LABEL, type Trace } from "../lib/types";
import { pct, signed, usd } from "../lib/format";
import { Badge, Card, CardTitle } from "./ui";

const TONE = {
  switch: { text: "Switch", cls: "text-best", glow: "rgb(52 211 153 / 0.18)", icon: <CheckCircle2 size={14} /> },
  partial: { text: "Partial switch", cls: "text-ci", glow: "rgb(245 181 74 / 0.18)", icon: <RefreshCw size={14} /> },
  retain: { text: "Retain", cls: "text-eq", glow: "rgb(139 124 246 / 0.18)", icon: <CircleSlash size={14} /> },
} as const;

function Check({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-white/[0.05] bg-ink-850/70 px-3 py-2">
      {ok ? <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-best" /> : <XCircle size={14} className="mt-0.5 shrink-0 text-bad" />}
      <div>
        <div className="text-xs font-medium text-ink-100">{label}</div>
        <div className="num text-[11px] text-ink-400">{detail}</div>
      </div>
    </div>
  );
}

export function VerdictCard({ trace }: { trace: Trace }) {
  const v = trace.verdict;
  if (!v) return null;
  const tone = TONE[v.verdict];
  const target = v.candidates.find((c) => c.candidate === v.best) ?? v.candidates[0];
  const t = target?.tests;
  const flips = v.flip_conditions.filter((f) => f.flips);
  const proposal = v.candidates.find((c) => c.candidate === v.proposed);
  return (
    <div className="mb-6 space-y-4">
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        className="card relative overflow-hidden p-6"
      >
        <div className="pointer-events-none absolute -top-24 -right-24 h-72 w-72 rounded-full blur-3xl" style={{ background: tone.glow }} />
        <div className="relative">
          <div className={clsx("flex items-center gap-1.5 text-xs font-medium", tone.cls)}>
            {tone.icon} Cross-model verdict · {v.rule.models.length} scenario models · {v.rule.n_paths.toLocaleString()} paths each
          </div>
          <h3 className="mt-2 text-3xl font-semibold tracking-tight">{tone.text}</h3>
          <p className="mt-1 text-sm text-ink-300">{v.best}</p>
          {t && (
            <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              <Check ok={t.pass_models} label={`Ahead in ≥ ${pct(t.share_required)} of models`}
                     detail={`${pct(t.share_models_positive)} of models at ages ${v.rule.vote_ages.join(", ")}`} />
              <Check ok={t.pass_ce} label={`Certainty-equivalent spending ≥ +${pct(t.ce_hurdle)}`}
                     detail={`median ${signed(t.median_ce_gain, (x) => pct(x, 1))} (CRRA γ ${v.rule.crra_gamma})`} />
              <Check ok={t.pass_ruin} label="Ruin probability not higher"
                     detail={t.ruin_not_higher ? "in every model" : `higher in ${t.ruin_higher_in.join(", ")}`} />
              <Check ok={target.hard_limits_pass} label="Hard limits"
                     detail={target.hard_limits_pass ? "volatility, success, caps" : target.hard_limit_failures.join("; ")} />
            </div>
          )}
          <ul className="mt-4 space-y-1 text-sm text-ink-300">
            {v.summary.slice(1).map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </div>
      </motion.div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle icon={<GitCompare size={15} />} title="Per account: keep or switch"
                     hint="Each account is moved on its own and must clear the same tests." />
          {v.per_holding.length === 0 && <p className="text-xs text-ink-400">Not needed: the full plan was tested as a whole.</p>}
          <ul className="space-y-2">
            {v.per_holding.map((h) => (
              <li key={h.account} className="flex items-start justify-between gap-3 rounded-lg border border-white/[0.05] bg-ink-850/60 px-3 py-2">
                <div>
                  <div className="text-sm text-ink-100">{ACCOUNT_LABEL[h.account]}{h.value ? <span className="num text-ink-400"> · {usd(h.value)}</span> : null}</div>
                  <div className="text-[11px] text-ink-400">{h.reason}</div>
                </div>
                <Badge tone={h.action === "switch" ? "good" : "muted"}>
                  {h.action}{h.ce_gain !== undefined ? ` ${signed(h.ce_gain, (x) => pct(x, 1))}` : ""}
                </Badge>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <CardTitle icon={<RefreshCw size={15} />} title="What would flip it"
                     hint="One input moved one realistic step at a time (normal-model test)." />
          {flips.length === 0 ? (
            <p className="text-sm text-ink-300">No single one-step change flips the verdict.</p>
          ) : (
            <ul className="space-y-1.5">
              {flips.slice(0, 6).map((f) => (
                <li key={f.change} className="flex items-center justify-between gap-3 text-sm">
                  <span className="text-ink-200">{f.change}</span>
                  <span className="num text-xs text-ink-400">CE {signed(f.ce_gain_base, (x) => pct(x, 1))} → {signed(f.ce_gain, (x) => pct(x, 1))}</span>
                </li>
              ))}
            </ul>
          )}
          {proposal && (
            <div className="mt-4 rounded-lg border border-white/[0.05] bg-ink-850/60 px-3 py-2 text-xs text-ink-300">
              Client's proposal <span className="text-ink-100">{proposal.candidate}</span>:{" "}
              <Badge tone={proposal.verdict === "switch" ? "good" : "bad"}>{proposal.verdict}</Badge>{" "}
              <span className="num">CE {signed(proposal.tests.median_ce_gain, (x) => pct(x, 1))}, ahead in {pct(proposal.tests.share_models_positive)} of models</span>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
