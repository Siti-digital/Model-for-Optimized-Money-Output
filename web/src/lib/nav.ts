import { useCallback, useEffect, useState } from "react";

/* Information architecture: every screen of the app, its place in the sidebar, its tabs, and the step(s) of the
   8-step pipeline it shows. The URL hash holds the page and tab (#/evaluator/ranking), so the back button and
   deep links work. */

export type PageKey = "clients" | "overview" | "client" | "result" | "scenarios" | "history" | "plans" | "engine" | "evaluator" | "validation" | "market" | "policy";

export interface PageDef {
  key: PageKey;
  group: "Practice" | "Client" | "Analysis details" | "Firm";
  title: string;
  /** short line under the title in the sidebar */
  desc: string;
  /** pipeline steps this page shows */
  steps?: string;
  /** needs an analysis on screen */
  needsRun: boolean;
  /** belongs to the open client's workspace */
  needsClient?: boolean;
  tabs: { key: string; label: string }[];
}

export const PAGES: PageDef[] = [
  { key: "clients", group: "Practice", title: "Clients", desc: "Client book", needsRun: false, tabs: [] },
  { key: "overview", group: "Client", title: "Overview", desc: "Situation, plan, next steps", needsRun: false, needsClient: true, tabs: [] },
  {
    key: "client",
    group: "Client",
    title: "Profile & holdings",
    desc: "Household, income, risk, holdings",
    steps: "Step 1",
    needsRun: false,
    needsClient: true,
    tabs: [
      { key: "household", label: "Household" },
      { key: "income", label: "Income & benefits" },
      { key: "risk", label: "Risk profile" },
      { key: "holdings", label: "Holdings" },
      { key: "products", label: "Products" },
      { key: "documents", label: "Documents" },
    ],
  },
  {
    key: "result",
    group: "Client",
    title: "Recommendation",
    desc: "Verdict, transition, report",
    steps: "Step 8",
    needsRun: true,
    needsClient: true,
    tabs: [
      { key: "summary", label: "Summary" },
      { key: "transition", label: "Transition" },
      { key: "actions", label: "Action plan" },
      { key: "confidence", label: "Confidence" },
      { key: "ai", label: "AI review" },
      { key: "notes", label: "Notes & disclosures" },
    ],
  },
  { key: "scenarios", group: "Client", title: "What-if scenarios", desc: "Test changes to the plan", needsRun: false, needsClient: true, tabs: [] },
  {
    key: "history",
    group: "Client",
    title: "History",
    desc: "Analyses, activity, conversations",
    needsRun: false,
    needsClient: true,
    tabs: [
      { key: "analyses", label: "Analyses" },
      { key: "activity", label: "Activity" },
      { key: "conversations", label: "Copilot conversations" },
    ],
  },
  {
    key: "plans",
    group: "Analysis details",
    title: "Candidate plans",
    desc: "Mixes × retirement choices",
    steps: "Steps 2–4",
    needsRun: true,
    needsClient: true,
    tabs: [
      { key: "frontier", label: "Efficient frontier" },
      { key: "mixes", label: "Mixes" },
      { key: "robustness", label: "Robustness" },
      { key: "location", label: "Asset location" },
      { key: "choices", label: "Retirement choices" },
    ],
  },
  {
    key: "engine",
    group: "Analysis details",
    title: "Simulation",
    desc: "Switching cost, taxes, futures",
    steps: "Steps 5–6",
    needsRun: true,
    needsClient: true,
    tabs: [
      { key: "outcomes", label: "Wealth outcomes" },
      { key: "switch", label: "Switching cost" },
      { key: "cashflow", label: "Income, tax & accounts" },
      { key: "shortfall", label: "Shortfall risk" },
      { key: "model", label: "Market model" },
    ],
  },
  {
    key: "evaluator",
    group: "Analysis details",
    title: "Evaluator",
    desc: "Limits, ranking, ties",
    steps: "Step 7",
    needsRun: true,
    needsClient: true,
    tabs: [
      { key: "verdict", label: "Verdict" },
      { key: "funnel", label: "Filter funnel" },
      { key: "ranking", label: "Ranking" },
      { key: "table", label: "All plans" },
    ],
  },
  {
    key: "validation",
    group: "Analysis details",
    title: "Validation & sources",
    desc: "Risk, crises, back-test, checks, data",
    needsRun: true,
    needsClient: true,
    tabs: [
      { key: "risk", label: "Risk measures" },
      { key: "crises", label: "Crisis replays" },
      { key: "backtest", label: "Back-test" },
      { key: "robustness", label: "Robustness" },
      { key: "checks", label: "Engine checks" },
      { key: "sources", label: "Sources" },
    ],
  },
  {
    key: "market",
    group: "Firm",
    title: "Market & research",
    desc: "Forecasts, product research",
    needsRun: false,
    tabs: [
      { key: "forecasts", label: "Market forecasts" },
      { key: "proposals", label: "Product proposals" },
      { key: "memory", label: "Copilot memory" },
    ],
  },
  { key: "policy", group: "Firm", title: "Investment policy", desc: "House rules for every mix", needsRun: false, tabs: [] },
];

export const PAGE = Object.fromEntries(PAGES.map((p) => [p.key, p])) as Record<PageKey, PageDef>;

/** The order ← → walks through. */
export const FLOW: PageKey[] = ["overview", "client", "result", "scenarios", "plans", "engine", "evaluator", "validation"];

export interface Route {
  page: PageKey;
  tab: string;
}

function parse(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  const [p, t] = h.split("/");
  // links from earlier versions of the app
  if (p === "firm") return { page: "policy", tab: "" };
  if (p === "catalogue") return { page: "client", tab: "products" };
  if (p === "assistant") return { page: "market", tab: t === "memory" ? "memory" : "proposals" };
  if (p === "copilot") return { page: "clients", tab: "" };
  if (p === "client" && t === "history") return { page: "history", tab: "analyses" };
  if (p === "client" && t === "import") return { page: "client", tab: "documents" };
  if (p === "validation" && t === "scenario") return { page: "scenarios", tab: "" };
  const page = (PAGES.find((x) => x.key === p)?.key ?? "clients") as PageKey;
  const tabs = PAGE[page].tabs;
  const tab = tabs.find((x) => x.key === t)?.key ?? tabs[0]?.key ?? "";
  return { page, tab };
}

export function useRoute() {
  const [route, setRoute] = useState<Route>(parse);
  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const navigate = useCallback((page: PageKey, tab?: string) => {
    const tabs = PAGE[page].tabs;
    const t = tab && tabs.some((x) => x.key === tab) ? tab : (tabs[0]?.key ?? "");
    const next = `#/${page}${t && t !== tabs[0]?.key ? "/" + t : ""}`;
    if (window.location.hash !== next) window.location.hash = next;
    else setRoute({ page, tab: t });
  }, []);
  return [route, navigate] as const;
}
