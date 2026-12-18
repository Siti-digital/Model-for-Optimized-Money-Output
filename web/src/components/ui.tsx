import { clsx } from "clsx";
import { X } from "lucide-react";
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { productColor } from "../lib/colors";
import { pct } from "../lib/format";

/* ------------------------------------------------------------------------------------------------
   Design-system primitives. Every page is built from these, so spacing, type and colour stay consistent.
   Type scale: page title 22/600 · card title 15/600 · body 14 · secondary 13 · small 12 · micro 11.
   Spacing: 4-px grid; cards p-5 (p-4 on phones); gaps 16 (inside cards) and 20 (between cards).
   Radius: cards 12 · controls 8 · pills full.
   ------------------------------------------------------------------------------------------------ */

export function Card({ className, children, id }: { className?: string; children: ReactNode; id?: string }) {
  return (
    <section id={id} className={clsx("card p-4 sm:p-5", className)}>
      {children}
    </section>
  );
}

export function CardTitle({ icon, title, hint, right }: { icon?: ReactNode; title: ReactNode; hint?: ReactNode; right?: ReactNode }) {
  // The hint runs the full width under the title, so a badge or button on the right never squeezes it.
  return (
    <div className="mb-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          {icon && (
            <div className="mt-0.5 shrink-0 text-ink-400" aria-hidden>
              {icon}
            </div>
          )}
          <h3 className="min-w-0 text-[15px] font-semibold leading-snug text-ink-100">{title}</h3>
        </div>
        {right && <div className="flex shrink-0 flex-wrap items-center gap-2">{right}</div>}
      </div>
      {hint && <p className={clsx("mt-1 max-w-3xl text-[13px] leading-relaxed text-ink-400", icon && "pl-[26px]")}>{hint}</p>}
    </div>
  );
}

export function Stat({
  label,
  value,
  sub,
  tone = "default",
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "default" | "good" | "bad" | "warn";
  className?: string;
}) {
  return (
    <div className={clsx("rounded-lg border border-line/[0.07] bg-ink-850 px-3.5 py-3", className)}>
      <div className="text-xs font-medium text-ink-400">{label}</div>
      <div
        className={clsx(
          "num mt-1 text-lg font-semibold leading-tight",
          tone === "good" && "text-best",
          tone === "bad" && "text-bad",
          tone === "warn" && "text-ci",
          tone === "default" && "text-ink-100",
        )}
      >
        {value}
      </div>
      {sub && <div className="mt-1 text-xs leading-snug text-ink-400">{sub}</div>}
    </div>
  );
}

export type Tone = "good" | "bad" | "warn" | "muted" | "accent";

export function Badge({ tone, children, className }: { tone: Tone; children: ReactNode; className?: string }) {
  return (
    <span
      className={clsx(
        "inline-flex max-w-full items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium leading-snug ring-1 ring-inset",
        tone === "good" && "bg-best/10 text-best ring-best/25",
        tone === "bad" && "bg-bad/10 text-bad ring-bad/25",
        tone === "warn" && "bg-ci/10 text-ci ring-ci/25",
        tone === "muted" && "bg-line/[0.05] text-ink-300 ring-line/10",
        tone === "accent" && "bg-eq/10 text-eq ring-eq/25",
        className,
      )}
    >
      {children}
    </span>
  );
}

/* ------------------------------------------------------------------------------------------------ buttons */

type Variant = "primary" | "secondary" | "ghost" | "accent" | "danger";
type Size = "sm" | "md";

export function Button({
  variant = "secondary",
  size = "md",
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }) {
  return (
    <button
      type="button"
      {...rest}
      className={clsx(
        "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "md" ? "h-9 px-3.5 text-sm" : "h-8 px-2.5 text-[13px]",
        variant === "primary" && "bg-accent text-on-accent shadow-sm hover:brightness-110",
        variant === "secondary" && "border border-line/[0.14] bg-ink-900 text-ink-200 hover:border-line/25 hover:bg-ink-850 hover:text-ink-100",
        variant === "ghost" && "text-ink-300 hover:bg-line/[0.06] hover:text-ink-100",
        variant === "accent" && "border border-eq/35 bg-eq/10 text-eq hover:bg-eq/[0.16]",
        variant === "danger" && "border border-bad/35 bg-bad/10 text-bad hover:bg-bad/[0.16]",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      {...rest}
      className={clsx(
        "grid h-9 w-9 shrink-0 place-items-center rounded-lg text-ink-400 transition-colors hover:bg-line/[0.06] hover:text-ink-100 disabled:opacity-40",
        className,
      )}
    >
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------------------------------------ layout */

export function PageHeader({
  eyebrow,
  title,
  children,
  actions,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-4 flex flex-col gap-3 @2xl:flex-row @2xl:items-end @2xl:justify-between @2xl:gap-6">
      <div className="min-w-0 flex-1">
        {eyebrow && <div className="eyebrow mb-1">{eyebrow}</div>}
        <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-ink-100">{title}</h1>
        {children && <p className="mt-1.5 max-w-3xl text-[13.5px] leading-relaxed text-ink-400">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 @2xl:shrink-0 @2xl:flex-nowrap @2xl:justify-end">{actions}</div>}
    </div>
  );
}

export interface TabDef {
  key: string;
  label: string;
  count?: ReactNode;
  hidden?: boolean;
}

/** Underlined tab bar with roving arrow-key focus. Sits under the page header. */
export function Tabs({ tabs, value, onChange, className }: { tabs: TabDef[]; value: string; onChange: (k: string) => void; className?: string }) {
  const shown = tabs.filter((t) => !t.hidden);
  const ref = useRef<HTMLDivElement>(null);
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    e.stopPropagation();
    const i = shown.findIndex((t) => t.key === value);
    const n = shown[(i + (e.key === "ArrowRight" ? 1 : -1) + shown.length) % shown.length];
    onChange(n.key);
    requestAnimationFrame(() => ref.current?.querySelector<HTMLButtonElement>(`[data-k="${n.key}"]`)?.focus());
  };
  return (
    <div
      ref={ref}
      role="tablist"
      onKeyDown={onKey}
      className={clsx("-mx-1 mb-5 flex gap-1 overflow-x-auto border-b border-line/[0.08] px-1", className)}
    >
      {shown.map((t) => {
        const on = t.key === value;
        return (
          <button
            key={t.key}
            data-k={t.key}
            type="button"
            role="tab"
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)}
            className={clsx(
              "relative -mb-px flex shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 pt-1.5 pb-2.5 text-[13.5px] font-medium transition-colors",
              on ? "border-accent text-ink-100" : "border-transparent text-ink-400 hover:border-line/20 hover:text-ink-200",
            )}
          >
            {t.label}
            {t.count != null && t.count !== 0 && (
              <span className={clsx("num rounded-full px-1.5 text-[11px]", on ? "bg-accent/12 text-accent" : "bg-line/[0.06] text-ink-400")}>{t.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export function Callout({ tone = "muted", icon, title, children, action, className }: { tone?: Tone; icon?: ReactNode; title?: ReactNode; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div
      role={tone === "bad" ? "alert" : undefined}
      className={clsx(
        "flex flex-col gap-3 rounded-xl border px-4 py-3 text-[13px] leading-relaxed sm:flex-row sm:items-center",
        tone === "good" && "border-best/30 bg-best/[0.06]",
        tone === "bad" && "border-bad/30 bg-bad/[0.06]",
        tone === "warn" && "border-ci/30 bg-ci/[0.07]",
        tone === "accent" && "border-eq/30 bg-eq/[0.06]",
        tone === "muted" && "border-line/[0.08] bg-ink-850",
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        {icon && (
          <span
            className={clsx(
              "mt-0.5 shrink-0",
              tone === "good" && "text-best",
              tone === "bad" && "text-bad",
              tone === "warn" && "text-ci",
              tone === "accent" && "text-eq",
              tone === "muted" && "text-ink-400",
            )}
            aria-hidden
          >
            {icon}
          </span>
        )}
        <div className="min-w-0 text-ink-300">
          {title && <div className="font-medium text-ink-100">{title}</div>}
          {children}
        </div>
      </div>
      {action && <div className="flex shrink-0 gap-2">{action}</div>}
    </div>
  );
}

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="card flex flex-col items-center px-6 py-14 text-center">
      {icon && <div className="mb-4 grid h-12 w-12 place-items-center rounded-xl bg-eq/10 text-eq">{icon}</div>}
      <h2 className="text-lg font-semibold text-ink-100">{title}</h2>
      {children && <p className="mt-1.5 max-w-md text-sm leading-relaxed text-ink-400">{children}</p>}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

/** Right-hand slide-over panel (settings, chat). Esc and the backdrop close it; focus moves inside. */
export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = 440,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    setTimeout(() => box.current?.focus(), 30);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus?.();
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink-100/25 backdrop-blur-[1px]" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        tabIndex={-1}
        className="@container flex h-full w-full flex-col border-l border-line/[0.1] bg-ink-900 outline-none focus-visible:outline-none"
        style={{ maxWidth: width, boxShadow: "var(--shadow-2)" }}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line/[0.08] px-5 py-4">
          <div className="min-w-0">
            <h2 id={id} className="text-base font-semibold text-ink-100">
              {title}
            </h2>
            {subtitle && <p className="mt-0.5 text-[13px] text-ink-400">{subtitle}</p>}
          </div>
          <IconButton label="Close" onClick={onClose} className="-mr-2 -mt-1">
            <X size={18} />
          </IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer && <div className="border-t border-line/[0.08] px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
}

/** A list of label/value pairs in two columns. */
export function KV({ rows, className }: { rows: [ReactNode, ReactNode][]; className?: string }) {
  return (
    <dl className={clsx("grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1.5 text-[13px]", className)}>
      {rows.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-ink-400">{k}</dt>
          <dd className="num text-right text-ink-100">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/* ------------------------------------------------------------------------------------------------ form fields */

type FieldKind = "usd" | "pct" | "int";

export function NumberField({
  label,
  value,
  onChange,
  kind,
  step,
  hint,
  disabled,
}: {
  label: ReactNode;
  value: number;
  onChange: (v: number) => void;
  kind: FieldKind;
  step?: number;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  const hintId = useId();
  const shown = kind === "pct" ? +(value * 100).toFixed(4) : value;
  return (
    <label className="group block">
      <span className="text-[13px] font-medium text-ink-300">{label}</span>
      <div className="mt-1.5 flex items-center rounded-lg border border-line/[0.14] bg-ink-900 px-3 transition-colors focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20 hover:border-line/25">
        {kind === "usd" && <span className="num mr-1 text-sm text-ink-400">$</span>}
        <input
          type="number"
          inputMode="decimal"
          disabled={disabled}
          aria-describedby={hint ? hintId : undefined}
          className="num w-full bg-transparent py-2 text-sm text-ink-100 outline-none disabled:opacity-50"
          value={Number.isFinite(shown) ? shown : 0}
          step={step ?? (kind === "pct" ? 0.1 : kind === "usd" ? 1000 : 1)}
          onChange={(e) => {
            const n = parseFloat(e.target.value);
            if (Number.isNaN(n)) return;
            onChange(kind === "pct" ? n / 100 : n);
          }}
        />
        {kind === "pct" && <span className="num ml-1 text-sm text-ink-400">%</span>}
      </div>
      {hint && (
        <span id={hintId} className="mt-1 block text-xs leading-snug text-ink-400">
          {hint}
        </span>
      )}
    </label>
  );
}

export function SelectField<T extends string | number>({
  label,
  value,
  options,
  onChange,
  disabled,
  hint,
}: {
  label: ReactNode;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  disabled?: boolean;
  hint?: ReactNode;
}) {
  return (
    <label className="block">
      <span className="text-[13px] font-medium text-ink-300">{label}</span>
      <select
        disabled={disabled}
        value={String(value)}
        onChange={(e) => {
          const o = options.find((x) => String(x.value) === e.target.value);
          if (o) onChange(o.value);
        }}
        className="mt-1.5 w-full rounded-lg border border-line/[0.14] bg-ink-900 px-2.5 py-2 text-sm text-ink-100 outline-none transition-colors hover:border-line/25 focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
      >
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>
            {o.label}
          </option>
        ))}
      </select>
      {hint && <span className="mt-1 block text-xs leading-snug text-ink-400">{hint}</span>}
    </label>
  );
}

export function Toggle({ label, checked, onChange, disabled }: { label: ReactNode; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="flex items-center gap-2 text-left text-[13px] text-ink-300 transition-colors hover:text-ink-100 disabled:opacity-50"
    >
      <span className={clsx("relative h-5 w-9 shrink-0 rounded-full transition-colors", checked ? "bg-accent" : "bg-ink-600")}>
        <span
          className={clsx("absolute top-0.5 h-4 w-4 rounded-full bg-ink-900 shadow-sm transition-all", checked ? "left-[18px]" : "left-0.5")}
        />
      </span>
      {label}
    </button>
  );
}

/* ------------------------------------------------------------------------------------------------ data viz */

export function AllocationBar({
  weights,
  order,
  height = 10,
  showLabels = false,
}: {
  weights: Record<string, number>;
  order: string[];
  height?: number;
  showLabels?: boolean;
}) {
  const ids = order.filter((id) => (weights[id] ?? 0) > 1e-9);
  return (
    <div>
      <div
        className="flex w-full gap-px overflow-hidden rounded-full bg-ink-700"
        style={{ height }}
        role="img"
        aria-label={ids.map((id) => `${id} ${pct(weights[id] ?? 0)}`).join(", ")}
      >
        {ids.map((id) => (
          <div key={id} className="h-full transition-all duration-700" style={{ width: `${(weights[id] ?? 0) * 100}%`, background: productColor(order, id) }} />
        ))}
      </div>
      {showLabels && (
        <div className="mt-2 flex flex-wrap gap-x-3.5 gap-y-1">
          {ids.map((id) => (
            <div key={id} className="flex items-center gap-1.5 text-xs text-ink-300">
              <span className="h-2 w-2 rounded-full" style={{ background: productColor(order, id) }} />
              {id} <span className="num text-ink-100">{pct(weights[id] ?? 0)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Kept for older call sites: a plain section header inside a page. */
export function StageHeader({ step, title, children }: { step: number; title: string; children: ReactNode }) {
  return (
    <div className="mb-5">
      <div className="eyebrow text-eq">Step {step}</div>
      <h2 className="mt-1 text-xl font-semibold tracking-tight text-ink-100">{title}</h2>
      <p className="mt-1.5 max-w-3xl text-[13.5px] leading-relaxed text-ink-400">{children}</p>
    </div>
  );
}

export function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={clsx(
        "rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
        on ? "bg-eq/15 text-eq ring-eq/40" : "bg-line/[0.03] text-ink-300 ring-line/10 hover:text-ink-100",
      )}
    >
      {children}
    </button>
  );
}

/** Segmented control (2-4 options). */
export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-line/[0.1] bg-ink-850 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={clsx(
            "rounded-md px-3 py-1 text-[13px] font-medium transition-colors",
            value === o.value ? "bg-ink-900 text-ink-100 shadow-sm ring-1 ring-line/10" : "text-ink-400 hover:text-ink-100",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
