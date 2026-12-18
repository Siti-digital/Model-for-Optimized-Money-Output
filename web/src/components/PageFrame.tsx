import { createContext, useContext, type ReactNode } from "react";
import { PAGE, type PageKey } from "../lib/nav";
import { PageHeader, Tabs, type TabDef } from "./ui";

/** The client whose workspace is open (pages of the workspace show it above their title). */
export const ClientNameContext = createContext<string | null>(null);

/** Standard page: header (pipeline step, title, one-line explanation, actions), the page's tabs, then content. */
export function PageFrame({
  page,
  tab,
  onTab,
  description,
  actions,
  tabExtras,
  toolbar,
  children,
}: {
  page: PageKey;
  tab?: string;
  onTab?: (t: string) => void;
  description?: ReactNode;
  actions?: ReactNode;
  /** per-tab extras, e.g. counts or hidden flags */
  tabExtras?: Record<string, Partial<TabDef>>;
  /** a row under the header, above the tabs (e.g. the plan picker) */
  toolbar?: ReactNode;
  children: ReactNode;
}) {
  const def = PAGE[page];
  const client = useContext(ClientNameContext);
  const tabs = def.tabs.map((t) => ({ ...t, ...(tabExtras?.[t.key] ?? {}) }));
  const where = def.needsClient && client ? client : def.group;
  return (
    <div>
      <PageHeader eyebrow={def.steps ? `${where} · ${def.steps} of 8` : where} title={def.title} actions={actions}>
        {description}
      </PageHeader>
      {toolbar && <div className="mb-4">{toolbar}</div>}
      {tabs.length > 0 && tab && onTab && <Tabs tabs={tabs} value={tab} onChange={onTab} />}
      <div className="space-y-5">{children}</div>
    </div>
  );
}

/** Two columns on wide screens: main content and a side column. */
export function Split({ children, side, wide = false, full = false }: { children: ReactNode; side: ReactNode; wide?: boolean; full?: boolean }) {
  if (full) return <div className="min-w-0 space-y-5">{children}</div>;
  return (
    <div className={wide ? "grid gap-5 @4xl:grid-cols-[minmax(0,1fr)_380px]" : "grid gap-5 @4xl:grid-cols-[minmax(0,1fr)_340px]"}>
      <div className="min-w-0 space-y-5">{children}</div>
      <div className="min-w-0 space-y-5">{side}</div>
    </div>
  );
}
