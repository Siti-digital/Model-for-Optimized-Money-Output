import { BadgeCheck, Database, FlaskConical, Landmark, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Card, CardTitle, StageHeader } from "../components/ui";
import { fetchSources } from "../lib/api";
import type { SourcesResponse, Trace } from "../lib/types";

const TIER_TONE: Record<string, "good" | "warn" | "muted"> = { official: "good", unofficial: "warn", academic: "muted" };

export function SourcesStage({ trace }: { trace: Trace }) {
  const [src, setSrc] = useState<SourcesResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    fetchSources().then(setSrc).catch((e) => setErr((e as Error).message));
  }, []);
  const used = trace.provenance;
  return (
    <div>
      <StageHeader step={7} title="Data sources and assumptions">
        Every number the engine uses comes from a snapshot with a recorded source, or is a named assumption marked synthetic.
        The server never calls an outside API: snapshots are refreshed offline and pinned by hash.
      </StageHeader>
      {err && <Card className="mb-4"><p className="text-sm text-bad">{err}</p></Card>}

      {used && (
        <Card className="mb-5">
          <CardTitle icon={<BadgeCheck size={15} />} title="Used in this run"
                     hint={`CMA ${used.cma_mode ?? "legacy"} · scenario models ${used.scenario_models?.join(", ") ?? "normal"}${used.data_window ? ` · data ${used.data_window[0]} to ${used.data_window[1]}` : ""}`} />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr className="label text-left"><th className="py-1.5 pr-3">Series</th><th className="pr-3">Source</th><th className="pr-3">Tier</th><th className="pr-3">As of</th><th>Unit</th></tr></thead>
              <tbody>
                {used.series.map((r) => (
                  <tr key={r.series_id} className="border-t border-white/[0.04]">
                    <td className="num py-1.5 pr-3 text-ink-100">{r.series_id}</td>
                    <td className="pr-3 text-ink-300">{r.source_name}</td>
                    <td className="pr-3"><Badge tone={TIER_TONE[r.source_tier] ?? "muted"}>{r.source_tier}</Badge></td>
                    <td className="num pr-3 text-ink-400">{r.as_of}</td>
                    <td className="text-ink-400">{r.unit}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {used.synthetic_products && used.synthetic_products.length > 0 && (
            <p className="mt-3 text-xs text-ci">Products with no gated market data (placeholder values, is_synthetic): {used.synthetic_products.join(", ")}</p>
          )}
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle icon={<FlaskConical size={15} />} title="Assumptions (is_synthetic)" hint="Numbers with no data source. Each is listed in every result." />
          <ul className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
            {(used?.assumptions ?? src?.assumptions.assumptions ?? []).map((a) => (
              <li key={a.id} className="rounded-lg border border-white/[0.05] bg-ink-850/60 px-3 py-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="num text-xs text-ink-100">{a.id}</span>
                  <span className="num truncate text-[11px] text-ink-400">{JSON.stringify(a.value)}</span>
                </div>
                <div className="mt-0.5 text-[11px] leading-snug text-ink-400">{a.rationale}</div>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <CardTitle icon={<ShieldCheck size={15} />} title="Yahoo reliability gate"
                     hint="Unofficial price history is used only if it agrees with FRED and passes gap, outlier and coverage checks." />
          {src ? (
            <>
              <ul className="mb-3 space-y-1 text-xs">
                {Object.entries(src.yahoo_gate.anchors).map(([k, a]) => (
                  <li key={k} className="flex items-center justify-between gap-2">
                    <span className="text-ink-300">{k}</span>
                    <Badge tone={a.pass ? "good" : "bad"}>{a.pass ? "pass" : "fail"}</Badge>
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-1.5">
                {src.yahoo_gate.accepted.map((t) => <Badge key={t} tone="good">{t}</Badge>)}
                {src.yahoo_gate.rejected.map((t) => <Badge key={t} tone="bad">{t}</Badge>)}
              </div>
              <ul className="mt-3 space-y-1 text-[11px] text-ink-400">
                {src.yahoo_gate.rejected.map((t) => <li key={t}><span className="text-ink-200">{t}</span>: {src.yahoo_gate.series[t]?.reasons.join("; ")}</li>)}
              </ul>
            </>
          ) : <p className="text-xs text-ink-400">Loading…</p>}
        </Card>
        <Card>
          <CardTitle icon={<Landmark size={15} />} title="Official files (pinned by sha256)" hint="IRS, CMS and SSA publications behind tax, RMD, IRMAA, mortality and Social Security rules." />
          {src && (
            <ul className="space-y-1.5 text-xs">
              {Object.values(src.official.sources).map((s) => (
                <li key={s.id} className="flex items-start justify-between gap-3">
                  <a href={s.url} target="_blank" rel="noreferrer" className="text-ink-200 underline decoration-white/20 underline-offset-2 hover:text-ink-100">{s.title}</a>
                  <Badge tone={s.status === "pinned" ? "good" : "warn"}>{s.status === "pinned" ? "pinned" : "unverified"}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <CardTitle icon={<Database size={15} />} title="Snapshot manifest" hint={src ? `${src.manifest.series.length} series · generated ${src.manifest.generated_at}` : ""} />
          {src && (
            <ul className="max-h-[300px] space-y-1 overflow-y-auto pr-1 text-[11px]">
              {src.manifest.series.map((r) => (
                <li key={r.series_id} className="flex items-center justify-between gap-2">
                  <span className="num text-ink-200">{r.series_id}</span>
                  <span className="truncate text-ink-400">{r.source_tier} · {r.as_of}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
