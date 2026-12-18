import { clsx } from "clsx";
import { Sparkles } from "lucide-react";
import { askCopilot } from "../lib/copilotBus";

/** A page's shortcut into the one copilot: opens the side panel with this prompt (sent at once unless `edit`). */
export function AskCopilot({
  prompt,
  children,
  edit = false,
  context,
  variant = "chip",
  className,
}: {
  prompt: string;
  children?: React.ReactNode;
  edit?: boolean;
  context?: Record<string, unknown>;
  variant?: "chip" | "button" | "link";
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={() => askCopilot(prompt, { send: !edit, context })}
      title={edit ? "Opens the copilot with this request to finish" : "Asks the copilot"}
      className={clsx(
        "inline-flex items-center gap-1.5 text-left transition-colors",
        variant === "chip" && "rounded-lg border border-line/[0.12] bg-ink-900 px-2.5 py-1.5 text-[12.5px] text-ink-200 hover:border-accent/50 hover:text-ink-100",
        variant === "button" && "h-9 rounded-lg bg-accent/10 px-3 text-[13px] font-medium text-accent hover:bg-accent/15",
        variant === "link" && "text-[12.5px] font-medium text-accent hover:underline",
        className,
      )}
    >
      <Sparkles size={13} className="shrink-0 text-accent" />
      <span>{children ?? prompt}</span>
    </button>
  );
}
