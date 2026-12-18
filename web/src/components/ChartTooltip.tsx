import type { ReactNode } from "react";

export interface TooltipRow {
  label: string;
  value: ReactNode;
  color?: string;
}

export function TooltipBox({ title, rows }: { title: ReactNode; rows: TooltipRow[] }) {
  return (
    <div className="min-w-44 pop px-3 py-2.5 text-xs">
      <div className="mb-1.5 font-semibold text-ink-100">{title}</div>
      <div className="space-y-1">
        {rows.map((r) => (
          <div key={r.label} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-ink-300">
              {r.color && <span className="h-2 w-2 rounded-full" style={{ background: r.color }} />}
              {r.label}
            </span>
            <span className="num text-ink-100">{r.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
