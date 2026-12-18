import { Component, type ErrorInfo, type ReactNode } from "react";

/** Shows a render error (with its message and component stack) instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode; label?: string }, { error: Error | null; info: string }> {
  state = { error: null as Error | null, info: "" };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Render error", error, info.componentStack);
    this.setState({ info: info.componentStack ?? "" });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="m-4 rounded-xl border border-bad/40 bg-bad/[0.08] p-4 text-sm text-bad">
        <div className="font-semibold">{this.props.label ?? "This part of the page"} crashed while drawing.</div>
        <div className="mt-1 font-mono text-xs">{String(this.state.error.message || this.state.error)}</div>
        {this.state.info && (
          <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap text-[11px] text-ink-300">{this.state.info}</pre>
        )}
        <button
          onClick={() => this.setState({ error: null, info: "" })}
          className="mt-3 rounded-lg border border-line/15 px-3 py-1 text-xs text-ink-100 hover:bg-line/5"
        >
          Try again
        </button>
      </div>
    );
  }
}
