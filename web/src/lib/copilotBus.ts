/* One copilot for the whole app. Any page opens it with a request: a prompt (sent at once, or put in the box for the
   advisor to finish) and optional context about what the page shows (the scenario, the plan, a product). The page
   never runs AI itself: the copilot does it with its tools and saves the result to the client's record. */

export interface CopilotRequest {
  id: number;
  text: string;
  /** send at once (default) or only fill the input for the advisor to edit */
  send?: boolean;
  /** what the page is about, passed to the copilot with the message */
  context?: Record<string, unknown>;
}

const EVENT = "momo:copilot";
const DONE = "momo:copilot-done";
let seq = 0;

export function askCopilot(text: string, opts: { send?: boolean; context?: Record<string, unknown> } = {}) {
  window.dispatchEvent(new CustomEvent<CopilotRequest>(EVENT, { detail: { id: ++seq, text, send: opts.send ?? true, context: opts.context } }));
}
export function openCopilot() {
  window.dispatchEvent(new CustomEvent<CopilotRequest>(EVENT, { detail: { id: ++seq, text: "", send: false } }));
}
export function onCopilotRequest(fn: (r: CopilotRequest) => void) {
  const h = (e: Event) => fn((e as CustomEvent<CopilotRequest>).detail);
  window.addEventListener(EVENT, h);
  return () => window.removeEventListener(EVENT, h);
}
/** The copilot finished a turn (pages showing saved AI work refresh). */
export function copilotDone() {
  window.dispatchEvent(new Event(DONE));
}
export function onCopilotDone(fn: () => void) {
  window.addEventListener(DONE, fn);
  return () => window.removeEventListener(DONE, fn);
}

const OPEN_SESSION = "momo:copilot-session";
/** Open a past conversation in the copilot panel. */
export function openCopilotSession(id: string) {
  window.dispatchEvent(new CustomEvent<string>(OPEN_SESSION, { detail: id }));
}
export function onOpenCopilotSession(fn: (id: string) => void) {
  const h = (e: Event) => fn((e as CustomEvent<string>).detail);
  window.addEventListener(OPEN_SESSION, h);
  return () => window.removeEventListener(OPEN_SESSION, h);
}
