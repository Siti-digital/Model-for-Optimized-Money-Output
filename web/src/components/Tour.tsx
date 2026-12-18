import { ChevronLeft, ChevronRight, Pause, Play, X } from "lucide-react";
import { useEffect } from "react";
import type { PageKey } from "../lib/nav";
import { Button, IconButton } from "./ui";

/* Guided tour: walks a first-time user through the app one screen at a time, in plain language. With a result it
   follows the 8-step pipeline; without one it shows where to enter the client and how to start. "Play" advances
   automatically (the walkthrough). */

export interface TourStep {
  page: PageKey;
  tab?: string;
  title: string;
  body: string;
}

export const TOUR_BEFORE_RUN: TourStep[] = [
  { page: "clients", title: "Your client book", body: "Every household you advise, with its money, risk profile, latest analysis and what needs attention. Click a client to open their workspace." },
  { page: "overview", title: "The client's workspace", body: "Who the client is, what they hold, the latest recommendation, what needs attention, your notes and recent activity. Everything you do for this client is kept here." },
  { page: "client", tab: "household", title: "Profile & holdings", body: "Ages, spending, income, risk answers and holdings. Changes save as you type." },
  { page: "client", tab: "risk", title: "Risk profile", body: "The questionnaire sets the client's risk level, which becomes a hard volatility cap and an equity range for every plan." },
  { page: "client", tab: "products", title: "Products for this client", body: "The products the plans may use. Changes you make here are saved for this client only." },
  { page: "overview", title: "Run the analysis", body: "Press Run analysis (top right). The Recommendation, scenarios and analysis details open when the result arrives. The copilot (Ctrl+K) can do any of this for you." },
];

export const TOUR_AFTER_RUN: TourStep[] = [
  { page: "overview", title: "The answer at a glance", body: "The verdict, what changes for the client and the key numbers, next to your notes and what needs attention." },
  { page: "result", tab: "summary", title: "The recommendation", body: "What to do, why, and what could change the answer, compared directly with keeping today's portfolio." },
  { page: "result", tab: "transition", title: "The transition", body: "Exactly what is sold and bought, in which account, and what it costs in tax and exit charges." },
  { page: "result", tab: "ai", title: "AI review", body: "The copilot explains the plan, gives a second opinion and checks the client report for compliance. Every number it writes is checked against the run, and the results are saved." },
  { page: "scenarios", title: "What-if scenarios", body: "Test a change before deciding: replace part of the portfolio, retire later, a market crash. The copilot runs it on the engine and saves it here." },
  { page: "plans", tab: "frontier", title: "How the plan was chosen: candidates", body: "From the market assumptions the engine builds the best mixes for the client's risk level, alongside house models and today's portfolio, then pairs each with every retirement choice." },
  { page: "engine", tab: "outcomes", title: "Thousands of futures", body: "Each plan is simulated year by year with taxes, RMDs and income. All plans face the same futures, so differences come from the plan, not luck." },
  { page: "evaluator", tab: "verdict", title: "Keep or switch?", body: "Plans that break a limit are dropped; survivors are ranked by risk-adjusted spending. The winner must beat today's plan by a clear hurdle before a switch is recommended." },
  { page: "history", tab: "analyses", title: "History", body: "Every analysis, change, document and copilot conversation for this client, kept." },
];

export function TourCard({
  steps,
  index,
  playing,
  onIndex,
  onPlaying,
  onClose,
  onRun,
}: {
  steps: TourStep[];
  index: number;
  playing: boolean;
  onIndex: (i: number) => void;
  onPlaying: (p: boolean) => void;
  onClose: () => void;
  onRun?: () => void;
}) {
  const s = steps[index];
  const last = index >= steps.length - 1;
  useEffect(() => {
    if (!playing) return;
    if (last) {
      onPlaying(false);
      return;
    }
    const t = setTimeout(() => onIndex(index + 1), 7000);
    return () => clearTimeout(t);
  }, [playing, index, last, onIndex, onPlaying]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (!s) return null;
  return (
    <div
      role="dialog"
      aria-label="Guided tour"
      className="pop fixed right-4 bottom-4 left-4 z-[45] overflow-hidden sm:left-auto sm:w-[400px] lg:right-6 lg:bottom-6"
    >
      {playing && <div key={index} className="h-0.5 origin-left animate-[tour_7s_linear] bg-accent" />}
      <div className="p-4">
        <div className="mb-1 flex items-center justify-between gap-2">
          <span className="eyebrow text-accent">
            Guided tour · {index + 1} of {steps.length}
          </span>
          <IconButton label="Close tour" onClick={onClose} className="-mr-2 -mt-1 h-8 w-8">
            <X size={16} />
          </IconButton>
        </div>
        <h2 className="text-[15px] font-semibold text-ink-100">{s.title}</h2>
        <p className="mt-1 text-[13px] leading-relaxed text-ink-300">{s.body}</p>
        <div className="mt-3.5 flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => onIndex(index - 1)} disabled={index === 0} aria-label="Previous">
            <ChevronLeft size={15} /> Back
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onPlaying(!playing)} aria-label={playing ? "Pause" : "Play automatically"}>
            {playing ? <Pause size={14} /> : <Play size={14} />} {playing ? "Pause" : "Autoplay"}
          </Button>
          <div className="ml-auto flex gap-2">
            {last && onRun ? (
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  onClose();
                  onRun();
                }}
              >
                Run the analysis
              </Button>
            ) : last ? (
              <Button size="sm" variant="primary" onClick={onClose}>
                Finish
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={() => onIndex(index + 1)}>
                Next <ChevronRight size={15} />
              </Button>
            )}
          </div>
        </div>
        <div className="mt-3 flex gap-1" aria-hidden>
          {steps.map((_, i) => (
            <button
              key={i}
              type="button"
              tabIndex={-1}
              onClick={() => onIndex(i)}
              className={"h-1 flex-1 rounded-full transition-colors " + (i <= index ? "bg-accent" : "bg-ink-700")}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
