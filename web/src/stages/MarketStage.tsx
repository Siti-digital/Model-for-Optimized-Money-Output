import { Globe } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AskCopilot } from "../components/AskCopilot";
import { PageFrame } from "../components/PageFrame";
import { ProductShelf } from "../components/ProductShelf";
import { Badge, Card, CardTitle } from "../components/ui";
import { listProposals, type Proposal } from "../lib/agentTypes";
import { onCopilotDone } from "../lib/copilotBus";
import type { MarketSummary, Product } from "../lib/types";
import { MemoryTab, ProposalsTab } from "../components/CopilotParts";

/* Firm-wide data, the same for every client: the market forecasts, the firm's product catalogue, product proposals
   the copilot researched (waiting for approval) and the copilot's long-term memory. */

const METHOD_ROWS: { key: "jpm" | "provider" | "contractual" | "capm"; label: string; tone: "accent" | "good" | "warn" | "muted" }[] = [
  { key: "jpm", label: "J.P. Morgan", tone: "accent" },
  { key: "provider", label: "Other firms", tone: "good" },
  { key: "contractual", label: "Contractual", tone: "warn" },
  { key: "capm", label: "CAPM", tone: "muted" },
];

export function MarketStage({ tab, onTab, market, products }: { tab: string; onTab: (t: string) => void; market?: MarketSummary; products: Product[] }) {
  const [proposals, setProposals] = useState<Proposal[] | null>(null);
  const refresh = useCallback(() => {
    listProposals()
      .then((r) => setProposals(r.proposals))
      .catch(() => setProposals([]));
  }, []);
  useEffect(refresh, [refresh]);
  useEffect(() => onCopilotDone(refresh), [refresh]);
  const shelf = useMemo(
    () =>
      products.map((p) => {
        const mp = market?.products.find((x) => x.product_id === p.id);
        return !p.assumptions && mp?.method ? { ...p, assumptions: { method: mp.method, note: mp.basis } } : p;
      }),
    [products, market],
  );
  const order = useMemo(() => products.map((p) => p.id), [products]);
  const empty = useMemo(() => new Set<string>(), []);
  return (
    <PageFrame
      page="market"
      tab={tab}
      onTab={onTab}
      tabExtras={{ proposals: { count: proposals?.length || undefined } }}
      description="Firm-wide data used for every client: long-term market forecasts, the product catalogue, and products the copilot researched for your approval."
      actions={
        <AskCopilot prompt="Research the fund  and propose it for the product catalogue, with sources" edit variant="button">
          Research a product
        </AskCopilot>
      }
    >
      {tab === "forecasts" && (
        <>
          <Card>
            <CardTitle icon={<Globe size={16} />} title="Market assumptions" hint="Expected returns, volatilities and correlations: the median of 11 firms' long-term forecasts (capital market assumptions)." />
            {market ? (
              <div className="space-y-2.5 text-[13px] text-ink-300">
                <div>
                  {market.source.name} · as of {market.source.as_of} · horizon {market.source.horizon} ·{" "}
                  <a href={market.source.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
                    source report
                  </a>
                </div>
                {market.methods && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs text-ink-400">How each product's numbers were set:</span>
                    {METHOD_ROWS.filter((m) => (market.methods![m.key] ?? 0) > 0).map((m) => (
                      <Badge key={m.key} tone={m.tone}>
                        {m.label}: {market.methods![m.key]}
                      </Badge>
                    ))}
                  </div>
                )}
                <p className="text-xs text-ink-400">A client's inflation assumption and their own changes to products are on their Profile, Products tab.</p>
              </div>
            ) : (
              <p className="text-sm text-ink-400">Loading…</p>
            )}
          </Card>
          <ProductShelf products={shelf} order={order} heldIds={empty} coreIds={empty} title="Firm product catalogue" />
        </>
      )}
      {tab === "proposals" && <ProposalsTab proposals={proposals} refresh={refresh} />}
      {tab === "memory" && <MemoryTab />}
    </PageFrame>
  );
}
