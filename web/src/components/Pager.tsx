import { clsx } from "clsx";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

/* Pagination for every list that can grow: the client book, activity logs, analyses, scenarios, AI work,
   documents and conversations. Long lists come a page at a time; the footer says which rows are shown, out of how
   many, and moves between pages. Lists held in memory page with usePaged; lists the server pages (activity
   log, analyses) with useServerPage. The page size chosen for a list is remembered. */

const sizeKey = (id: string) => `momo.pagesize.${id}`;

function storedSize(id: string | undefined, fallback: number, sizes?: number[]): number {
  if (!id) return fallback;
  try {
    const v = Number(localStorage.getItem(sizeKey(id)));
    return v > 0 && (!sizes || sizes.includes(v)) ? v : fallback;
  } catch {
    return fallback;
  }
}

function usePageSize(id: string | undefined, fallback: number, sizes?: number[]) {
  const [size, setSize] = useState(() => storedSize(id, fallback, sizes));
  const set = useCallback(
    (n: number) => {
      setSize(n);
      if (id)
        try {
          localStorage.setItem(sizeKey(id), String(n));
        } catch {
          /* private mode: the size just isn't remembered */
        }
    },
    [id],
  );
  return [size, set] as const;
}

/** Page through a list already in memory. `reset` returns to page 1 whenever it changes (a new search or filter). */
export function usePaged<T>(items: T[] | null | undefined, opts: { size?: number; id?: string; sizes?: number[]; reset?: unknown } = {}) {
  const [pageSize, setPageSize] = usePageSize(opts.id, opts.size ?? 10, opts.sizes);
  const [page, setPage] = useState(0);
  const total = items?.length ?? 0;
  const last = Math.max(0, Math.ceil(total / pageSize) - 1);
  useEffect(() => setPage(0), [opts.reset, pageSize]);
  useEffect(() => {
    if (page > last) setPage(last);
  }, [page, last]);
  const pageItems = useMemo(() => (items ? items.slice(page * pageSize, page * pageSize + pageSize) : null), [items, page, pageSize]);
  return { pageItems, page: Math.min(page, last), setPage, pageSize, setPageSize, total };
}

/** Page through a list the server pages: fetch(offset, limit) returns one page and the total for the same filter. */
export function useServerPage<T>(
  fetchPage: (offset: number, limit: number) => Promise<{ rows: T[]; total: number }>,
  opts: { size?: number; id?: string; sizes?: number[]; reset?: unknown; refresh?: unknown } = {},
) {
  const [pageSize, setPageSize] = usePageSize(opts.id, opts.size ?? 20, opts.sizes);
  const [page, setPage] = useState(0);
  const [rows, setRows] = useState<T[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  useEffect(() => setPage(0), [opts.reset, pageSize]);
  const load = useCallback(() => {
    const n = ++seq.current;
    fetchPage(page * pageSize, pageSize)
      .then((r) => {
        if (n !== seq.current) return;
        // The list shrank under us (rows deleted): step back to the last page that still has rows.
        if (r.rows.length === 0 && page > 0 && r.total > 0) {
          setPage(Math.max(0, Math.ceil(r.total / pageSize) - 1));
          return;
        }
        setRows(r.rows);
        setTotal(r.total);
        setError(null);
      })
      .catch((e) => n === seq.current && setError((e as Error).message));
  }, [fetchPage, page, pageSize]);
  useEffect(load, [load, opts.refresh]);
  return { rows, total, page, setPage, pageSize, setPageSize, error, reload: load };
}

function pageList(page: number, pages: number): (number | "…")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i);
  const out: (number | "…")[] = [0];
  const from = Math.max(1, page - 1);
  const to = Math.min(pages - 2, page + 1);
  if (from > 1) out.push("…");
  for (let i = from; i <= to; i++) out.push(i);
  if (to < pages - 2) out.push("…");
  out.push(pages - 1);
  return out;
}

export function Pager({
  page,
  pageSize,
  total,
  onPage,
  onPageSize,
  sizes = [10, 25, 50, 100],
  noun = "rows",
  className,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (p: number) => void;
  onPageSize?: (n: number) => void;
  sizes?: number[];
  noun?: string;
  className?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  // Nothing to page: no footer at all (a size picker only matters once the list is longer than the smallest size).
  if (total <= pageSize && (!onPageSize || total <= Math.min(...sizes))) return null;
  const from = total === 0 ? 0 : page * pageSize + 1;
  const to = Math.min(total, (page + 1) * pageSize);
  const btn = "grid h-7 min-w-7 place-items-center rounded-md px-1.5 text-[12.5px] tabular-nums transition-colors";
  return (
    <nav aria-label={`Pages of ${noun}`} className={clsx("flex flex-wrap items-center justify-between gap-2 pt-3 text-[12.5px] text-ink-400", className)}>
      <span className="tabular-nums" aria-live="polite">
        {from}–{to} of {total} {noun}
      </span>
      <div className="flex items-center gap-1">
        {onPageSize && (
          <label className="mr-2 flex items-center gap-1.5">
            <span className="hidden sm:inline">Per page</span>
            <select
              value={pageSize}
              onChange={(e) => onPageSize(Number(e.target.value))}
              aria-label="Rows per page"
              className="h-7 rounded-md border border-line/[0.14] bg-ink-900 px-1.5 text-[12.5px] text-ink-200 outline-none focus:border-accent"
            >
              {sizes.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        )}
        {pages > 1 && (
          <>
            <button type="button" className={clsx(btn, "text-ink-300 hover:bg-line/[0.06] disabled:opacity-40 disabled:hover:bg-transparent")} disabled={page === 0} onClick={() => onPage(page - 1)} aria-label="Previous page">
              <ChevronLeft size={14} />
            </button>
            {pageList(page, pages).map((p, i) =>
              p === "…" ? (
                <span key={`e${i}`} className="px-1">
                  …
                </span>
              ) : (
                <button
                  key={p}
                  type="button"
                  onClick={() => onPage(p)}
                  aria-label={`Page ${p + 1}`}
                  aria-current={p === page ? "page" : undefined}
                  className={clsx(btn, p === page ? "bg-accent/10 font-semibold text-accent" : "text-ink-300 hover:bg-line/[0.06] hover:text-ink-100")}
                >
                  {p + 1}
                </button>
              ),
            )}
            <button type="button" className={clsx(btn, "text-ink-300 hover:bg-line/[0.06] disabled:opacity-40 disabled:hover:bg-transparent")} disabled={page >= pages - 1} onClick={() => onPage(page + 1)} aria-label="Next page">
              <ChevronRight size={14} />
            </button>
          </>
        )}
      </div>
    </nav>
  );
}
