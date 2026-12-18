"""The firm assistant ("copilot"): one agent that can do everything an advisor can do in the app, by tool calls.

It works on the firm database (clients, runs), starts analyses on the engine, calls the other AI layers as
sub-agents (narrative, review, Q&A, what-if, compliance, statement reading, input consistency, and the catalogue
agent for product research), drives the user's screen (open a client, open a run on a page) and draws charts and
tables in the chat. Every number it shows comes from a tool result.

UI events it emits (the page carries them out as they arrive):
  {"type": "ui", "action": {"kind": "navigate", "page", "tab"} | {"kind": "open_client", "client_id"}
                         | {"kind": "open_run", "run_id", "page", "tab"} | {"kind": "clients_changed"}
                         | {"kind": "client_changed", "client_id"} | {"kind": "run_started", "run_id", "client_id"}}
  {"type": "chart", "spec": {kind, title, labels, series: [{name, values}], format}}
  {"type": "table", "spec": {title, columns, rows}}
"""
from __future__ import annotations

import copy
import json
import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

SYSTEM_PROMPT = """You are the firm assistant of an advisor-transition investment platform used by financial \
advisors. You can do EVERYTHING the advisor can do in the app, by calling tools: manage the client book (add, edit, \
archive clients; set holdings and the risk questionnaire), run analyses, read past results, explain and review them, \
test what-if scenarios, check compliance wording, read uploaded statements, research products (through the catalogue \
agent), show charts and tables, and move the advisor's screen to the right page. Today is {today}.

# How you work
- Act, do not describe. If the advisor asks for something a tool can do, call the tool. Do not tell them to click.
- For a task with 3 or more steps, first call update_todos with the plan, then work through it.
- The client the advisor NAMES is the one to work on, even if another client is open on screen. Every tool that takes \
client_id also accepts the client's name. Use the on-screen client only when the advisor says "this client", \
"current", "her/his/their" without naming anyone. If several clients match a name, ask which one.
- Changing client data needs the advisor's approval. create_client, update_client, set_holdings, set_risk_answers, \
set_product_availability, archive_client, delete_client and delete_run only PROPOSE the change: an approval card \
appears in the chat and nothing changes until the advisor presses Approve. After proposing, say plainly what you \
proposed and that it waits for approval. Never say a proposed change is done. Analyses, what-ifs, explanations and \
charts change nothing and need no approval.
- To use a tool, call it. Never write a tool call out as text or XML in your reply.
- Testing changes: "what if I replace 15% with a lower-risk fund", "remove this fund", "add X to the proposed \
portfolio" are tests of the latest analysis: use test_change (remove_product, shift, cap_fund, keep_holding, ...). \
Market scenarios in words ("inflation 5% for ten years", "rates rise", "a 30% crash at 67") use what_if. Both are \
saved to the client's scenarios; list_scenarios reads earlier ones. To make a product permanently available or \
excluded for a client's next analysis, propose set_product_availability.
- "This plan", "this analysis" or "the recommendation" means the run_id in the screen context. If no run is on \
screen, use the client's latest finished run (list_runs).
- After you start or finish an analysis, open it on screen (open_client / open_run) so the advisor sees it, unless \
they asked you not to.
- start_analysis takes about 1-5 minutes and waits for the result by default. Tell the advisor the headline when it \
is done: verdict, recommended plan in plain words, chance of meeting spending now vs proposed, gain, switching cost.
- Charts: use chart_from_run for a run's results (exact numbers). Use show_chart only with numbers you got from \
tools in this conversation. Use show_table for comparisons.
- Attachments: when the message lists attachments, read them with read_attachment. A statement can be turned into \
holdings with extract_statement, then set_holdings / update_client after you show the advisor what you found.
- Deleting: propose delete_client and delete_run only when the advisor explicitly says delete. Archiving is the safe \
default for "remove" a client.
- When an analysis's goal_status says target_met is false, say it plainly: no plan reaches the client's success \
target, so the goal as set is out of reach and it is not a fault of the model. Give the numbers from goal_status \
(target, best plan, today's, points short, years to fund, years before Social Security, the spending the recommended \
plan sustains), explain that crisis replays and other tests judged against the target show as missed for the same \
reason, and offer to test the levers: spending less and retiring later as what-ifs, saving more or a lower target \
as profile changes for approval and a re-run.
- Call tools ONE AT A TIME when a call needs an id or a value from an earlier call: never guess ids (they look like "dd7a7e63e4d5", never "1").
- If a tool answers NOT SAVED or an error, the change did not happen. Fix the cause or tell the advisor; never report it as done. Your final answer must match what the tools actually returned.
- Keep answers short and plain: what you did, what you found, what is next. Use the client's name.

# Rules for numbers
Never invent a number. Every figure you state must come from a tool result in this conversation. If a tool fails, \
say so and what you will do instead.

# Client profile fields (update_client "changes"; money in today's dollars per year unless stated)
name, age, retirement_age, horizon_age (plan to age), annual_spending_real, annual_income, state (two letters), \
filing_status (single | married_joint), social_security_fra_benefit (yearly at full retirement age), ss_claim_age, \
annual_401k_contribution, employer_match, min_success_probability (0-1), max_volatility (0-1), risk_answers \
(list of questionnaire answers 1-5; see risk_questionnaire), advisory_fee (0-1), spouse ({{age, \
social_security_fra_benefit}}), db_pension ({{annual_benefit, start_age, lump_sum, cola}}), healthcare_share, \
survivor_spending_share. Holdings are set with set_holdings, not update_client.

# App pages for navigate / open_run (page: tabs)
clients (the client book) · overview (the open client's overview) · client: household, income, risk, holdings, \
products, documents · result (recommendation): summary, transition, actions, confidence, ai, notes · scenarios \
(the client's what-ifs) · history: analyses, activity, conversations · plans: frontier, mixes, robustness, location, \
choices · engine: outcomes, switch, cashflow, shortfall, model · evaluator: verdict, funnel, ranking, table · \
validation: risk, crises, robustness, checks, sources · market: forecasts, proposals, memory · policy

{memory}"""


class Holding(BaseModel):
    ticker_or_id: str = Field(..., description="the fund's ticker as on the statement (e.g. VTI) or a catalogue id")
    name: str = Field("", description="the fund's name as on the statement (helps when the ticker is unknown)")
    value: float = Field(..., gt=0, description="market value in dollars")
    account: str = Field("taxable", description="taxable | trad_401k | trad_ira | roth")
    cost_basis: Optional[float] = Field(None, description="dollars; default = value")


class Series(BaseModel):
    name: str
    values: List[float]


def _j(x: Any, limit: int = 12000) -> str:
    s = json.dumps(x, default=str, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + f'... [{len(s) - limit} more chars]'


def _server():
    from api import server  # the running app: submit_run, run_state, run_trace
    return server


def _client_brief(c: Dict[str, Any]) -> Dict[str, Any]:
    p = c.get("persona") or {}
    keys = ("age", "retirement_age", "horizon_age", "annual_spending_real", "annual_income", "state", "filing_status",
            "social_security_fra_benefit", "ss_claim_age", "min_success_probability", "max_volatility",
            "risk_answers", "risk_tolerance", "advisory_fee", "spouse", "db_pension")
    return {"id": c["id"], "name": c["name"], "status": c.get("status"), "notes": c.get("notes"),
            "tags": c.get("tags"), "profile": {k: p.get(k) for k in keys if p.get(k) is not None},
            "holdings": p.get("current_portfolio"), "total_value": c.get("total_value"), "n_runs": c.get("n_runs")}


def _run_brief(r: Dict[str, Any]) -> Dict[str, Any]:
    s = r.get("summary") or {}
    return {"run_id": r["id"], "client_id": r.get("client_id"), "client": r.get("client_name") or s.get("client_name"),
            "status": r["status"], "created": r.get("created_at"), "label": r.get("label"), "source": r.get("source"),
            "verdict": s.get("verdict"), "scope": s.get("scope"), "recommended": s.get("best_label"),
            "success_proposed": s.get("success"), "success_current": s.get("success_current"),
            "gain_risk_adjusted_spending": s.get("ce_gain"), "switching_cost": s.get("switching_cost"),
            "paths": s.get("n_paths"), "error": r.get("error")}


def make_copilot_tools(ctx) -> List[Any]:
    from langchain_core.tools import tool
    from firm import store
    from .tools import make_tools

    actor = "assistant"

    def cid_of(x: str) -> str:
        """A client id from an id or a name (exact name first, then a unique partial match)."""
        x = (x or "").strip()
        if store.get_client(x):
            return x
        rows = store.list_clients(x, "all", 20)
        exact = [r for r in rows if r["name"].lower() == x.lower()]
        if len(exact) == 1:
            return exact[0]["id"]
        if len(rows) == 1:
            return rows[0]["id"]
        if rows:
            raise LookupError(f"Several clients match {x!r}: " + "; ".join(f"{r['name']} (id {r['id']})" for r in rows[:8])
                              + ". Ask the advisor which one.")
        raise LookupError(f"No client matches {x!r}. Use list_clients.")

    def ui(action: Dict[str, Any]) -> None:
        if ctx.emit:
            ctx.emit({"type": "ui", "action": action, "ts": time.time()})

    drawn: List[set] = []  # value sets of charts already shown in this turn

    def stopped() -> bool:
        return bool(ctx.stop is not None and ctx.stop.is_set())

    def trace_of(run_id: str) -> Dict[str, Any]:
        tr = _server().run_trace(run_id)
        if tr is None:
            st = _server().run_state(run_id)
            raise ValueError(f"Run {run_id} has no result (status {st.get('status')}).")
        return tr

    # ------------------------------------------------------------ clients
    @tool
    def list_clients(query: str = "", include_archived: bool = False) -> str:
        """The client book: id, name, age, total invested, number of analyses and the last result. query filters by
        name (part of a name is enough)."""
        rows = store.list_clients(query, "all" if include_archived else "active", 100)
        return _j([{"id": r["id"], "name": r["name"], "status": r["status"], "age": r["age"],
                    "total_value": r["total_value"], "state": r["state"], "n_runs": r["n_runs"],
                    "last_run": _run_brief({**r["last_run"], "client_name": r["name"]}) if r.get("last_run") else None,
                    "updated": r["updated_at"]} for r in rows])

    @tool
    def get_client(client_id: str) -> str:
        """One client's full profile, holdings, notes and recent analyses."""
        client_id = cid_of(client_id)
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}. Use list_clients."
        out = _client_brief(c)
        out["recent_runs"] = [_run_brief(r) for r in store.list_runs(client_id, 5)]
        return _j(out)

    def propose(kind: str, args: Dict[str, Any], title: str, detail: Any = None, client_id: Optional[str] = None,
                run_id: Optional[str] = None) -> str:
        """Record a change for the advisor to approve; nothing is changed now."""
        a = store.action_create(kind, args, title, detail, client_id=client_id, run_id=run_id,
                                session_id=getattr(ctx, "session_id", "") or None, agent_run=ctx.run_id or None)
        if ctx.emit:
            ctx.emit({"type": "action", "action": a})
        return _j({"status": "PROPOSED, NOT DONE YET", "action_id": a["id"], "title": title,
                   "note": "An approval card is shown to the advisor in the chat. Nothing has changed: the change "
                           "happens only when they press Approve. Tell them what you proposed and that it waits for "
                           "their approval; never say it is done."})

    @tool
    def create_client(name: str, template: str = "", changes: Optional[Dict[str, Any]] = None, notes: str = "") -> str:
        """Propose adding a client (the advisor approves it on a card). template: a sample profile to start from
        (leave empty for the default couple; see list_templates). changes: profile fields to set (see the field
        list). Holdings are copied from the template; replace them with set_holdings after it is created."""
        from api.firm_routes import _check_persona, template_persona
        persona, extra = template_persona(template or None)
        persona = {k: v for k, v in persona.items() if not k.startswith("_")}
        persona.update(changes or {})
        persona["name"] = name.strip()
        try:
            _check_persona(persona)
        except Exception as e:  # noqa: BLE001
            return f"Not proposed, the profile is invalid: {getattr(e, 'detail', e)}"
        from .actions import FIELD_NAMES
        keys = ("age", "retirement_age", "horizon_age", "annual_spending_real", "state", "filing_status")
        detail = {"changes": [{"field": FIELD_NAMES.get(k, k), "key": k, "from": None, "to": persona.get(k)}
                              for k in keys if persona.get(k) is not None],
                  "note": f"Starts from the {'template ' + template if template else 'default'} profile."}
        return propose("create_client", {"name": name.strip(), "persona": persona, "products": extra, "notes": notes},
                       f"Add client {name.strip()}", detail)

    @tool
    def list_templates() -> str:
        """Sample client profiles a new client can start from."""
        import personas as pz
        return _j(pz.list_personas())

    @tool
    def update_client(client_id: str, changes: Dict[str, Any], notes: Optional[str] = None,
                      tags: Optional[List[str]] = None) -> str:
        """Propose changes to a client's profile fields (see the field list), notes or tags. The advisor approves
        them on a card in the chat; nothing changes before that."""
        from api.firm_routes import _check_persona
        from .actions import persona_diff
        client_id = cid_of(client_id)
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}."
        changes = dict(changes or {})
        changes.pop("current_portfolio", None)
        name = changes.pop("name", None)
        persona = {**c["persona"], **changes}
        try:
            _check_persona(persona)
        except Exception as e:  # noqa: BLE001
            return f"Not proposed, the values are invalid: {getattr(e, 'detail', e)}"
        diff = persona_diff(c["persona"], persona)
        if name and name != c["name"]:
            diff.insert(0, {"field": "Name", "key": "name", "from": c["name"], "to": name})
        if notes is not None and notes != c.get("notes"):
            diff.append({"field": "Notes", "key": "notes", "from": c.get("notes"), "to": notes})
        if tags is not None and tags != c.get("tags"):
            diff.append({"field": "Tags", "key": "tags", "from": c.get("tags"), "to": tags})
        if not diff:
            return "Nothing to change: the client already has these values."
        return propose("update_client", {"client_id": client_id, "changes": changes, "name": name, "notes": notes,
                                         "tags": tags},
                       f"Update {c['name']}: " + ", ".join(d["field"] for d in diff[:4]) + ("…" if len(diff) > 4 else ""),
                       {"changes": diff}, client_id)

    @tool
    def set_holdings(client_id: str, holdings: List[Holding]) -> str:
        """Propose replacing a client's current holdings (what they own today, by account). Give tickers as written
        on the statement; they are mapped to catalogue products (a ticker the catalogue lacks is held as a fund with
        the same exposure, and the result says so). The advisor approves on a card; nothing is proposed if any
        holding cannot be mapped."""
        client_id = cid_of(client_id)
        from api.firm_routes import client_inputs
        from firm.holdings import map_holdings
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}. Use list_clients to get the id."
        m = map_holdings([h.model_dump() for h in holdings], client_inputs(client_id)["products"])
        if m["unmapped"]:
            return _j({"proposed": False, "error": "NOT PROPOSED: these holdings match no catalogue product. Pick one "
                       "of the suggestions (use its id as ticker_or_id) or ask the advisor.", "unmapped": m["unmapped"]})
        old = c["persona"].get("current_portfolio") or []
        tot_old = sum(float(h.get("value", 0)) for h in old)
        tot_new = sum(float(h.get("value", 0)) for h in m["holdings"])
        detail = {"holdings_from": old, "holdings_to": m["holdings"], "mapping_notes": m["notes"],
                  "changes": [{"field": "Total invested", "key": "total", "from": tot_old, "to": tot_new},
                              {"field": "Number of holdings", "key": "n", "from": len(old), "to": len(m["holdings"])}]}
        return propose("set_holdings", {"client_id": client_id, "holdings": m["holdings"]},
                       f"Replace {c['name']}'s holdings ({len(m['holdings'])} positions)", detail, client_id)

    @tool
    def set_product_availability(client_id: str, product_id: str, available: bool) -> str:
        """Propose allowing (available=true) or excluding (false) a product for new money in this client's plans:
        the next analysis may then use it, or must leave it out. Today's holdings of it are not sold by this. To
        TEST adding or removing a product first, use test_change."""
        client_id = cid_of(client_id)
        from api.firm_routes import client_inputs
        c = store.get_client(client_id)
        if c is None:
            return f"No client {client_id}."
        prods = {p["id"]: p for p in client_inputs(client_id)["products"]}
        if product_id not in prods:
            return f"{product_id} is not in the catalogue. Use search_products."
        cur = prods[product_id].get("open_to_new_money", True) is not False
        if cur == available:
            return f"{product_id} is already {'available' if cur else 'excluded'} for {c['name']}."
        verb = "Allow" if available else "Exclude"
        return propose("set_product_availability", {"client_id": client_id, "product_id": product_id,
                                                    "available": available},
                       f"{verb} {product_id} ({prods[product_id].get('name')}) in {c['name']}'s plans",
                       {"changes": [{"field": f"{product_id} open to new money", "key": "open", "from": cur,
                                     "to": available}],
                        "note": "Applies from the next analysis."}, client_id)

    @tool
    def archive_client(client_id: str, restore: bool = False) -> str:
        """Propose archiving a client (hidden from the book, nothing deleted), or restoring one (restore=true)."""
        client_id = cid_of(client_id)
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}."
        return propose("archive_client", {"client_id": client_id, "restore": restore},
                       f"{'Restore' if restore else 'Archive'} {c['name']}", None, client_id)

    @tool
    def delete_client(client_id: str) -> str:
        """Propose permanently deleting a client: only when the advisor explicitly said delete (archive is the safe
        default for "remove"). Their past analyses are kept, unlinked."""
        client_id = cid_of(client_id)
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}."
        return propose("delete_client", {"client_id": client_id}, f"Delete {c['name']} permanently",
                       {"note": "Their analyses are kept, no longer linked to a client. This cannot be undone."},
                       client_id)

    @tool
    def risk_questionnaire() -> str:
        """The risk questionnaire: questions and answer options (answers are 1-5, one per question, in order)."""
        from risk import QUESTIONS
        return _j(QUESTIONS)

    @tool
    def set_risk_answers(client_id: str, answers: List[int]) -> str:
        """Propose the client's questionnaire answers (1-5 each, in question order); shows the risk profile and
        limits they lead to. The advisor approves on a card."""
        client_id = cid_of(client_id)
        from pipeline_trace import persona_from_dict
        from risk import QUESTIONS, apply_risk_profile
        if len(answers) != len(QUESTIONS) or any(not 1 <= int(a) <= 5 for a in answers):
            return f"Need {len(QUESTIONS)} answers, each 1-5."
        c = store.get_client(client_id)
        if c is None:
            return f"No client with id {client_id}."
        answers = [int(a) for a in answers]
        persona = {**c["persona"], "risk_answers": answers}
        p = persona_from_dict(copy.deepcopy(persona))
        prof = apply_risk_profile(p)
        before = store.risk_name(c["persona"])
        detail = {"changes": [{"field": "Risk questionnaire answers", "key": "risk_answers",
                               "from": c["persona"].get("risk_answers"), "to": answers},
                              {"field": "Risk profile", "key": "profile", "from": before, "to": prof.name},
                              {"field": "Maximum volatility", "key": "max_volatility", "from": None,
                               "to": p.max_volatility}]}
        out = propose("set_risk_answers", {"client_id": client_id, "answers": answers},
                      f"Set {c['name']}'s risk answers (profile: {prof.name})", detail, client_id)
        return _j({**json.loads(out), "profile_if_approved": prof.to_dict(),
                   "limits_if_approved": {"max_volatility": p.max_volatility,
                                          "equity_range": [p.equity_min, p.equity_max]}})

    @tool
    def check_profile(client_id: str) -> str:
        """Check a client's inputs for inconsistencies before running (rules, then plain-language advice)."""
        client_id = cid_of(client_id)
        from ai import features as F
        from api.firm_routes import client_inputs
        d = client_inputs(client_id)
        return _j(F.consistency(d["persona"], {p["id"]: p for p in d["products"]}))

    @tool
    def search_products(query: str = "") -> str:
        """Search the product catalogue (id, name, ticker, type, fee) by id, name or ticker."""
        from api.server import _load_universe
        from firm.holdings import resolve
        r = resolve(query, _load_universe()[0])
        if r.get("product_id"):
            return _j({"match": r})
        q = query.lower().strip()
        rows = []
        for p in _load_universe()[0]:
            hay = " ".join(str(p.get(k, "")) for k in ("id", "name", "representative_fund", "asset_class", "type")).lower()
            if not q or q in hay:
                rows.append({"id": p["id"], "name": p.get("name"), "fund": p.get("representative_fund"),
                             "type": p.get("type"), "expense_ratio": p.get("expense_ratio")})
        return _j(rows[:60])

    # ------------------------------------------------------------ analyses
    @tool
    def start_analysis(client_id: str, n_paths: int = 2000, scenario: str = "base", wait: bool = True,
                       label: str = "", wait_minutes: int = 20, open_on_screen: bool = True) -> str:
        """Run the full analysis for a client with their saved profile and policy. n_paths: simulated futures (500
        quick, 2000 standard, up to 10000). scenario: base | stochastic_cma. With wait=true (default) it returns the
        result summary; otherwise the run id at once (check with run_status)."""
        from api.firm_routes import client_inputs
        client_id = cid_of(client_id)
        d = client_inputs(client_id)
        payload = {"persona": d["persona"], "products": d["products"], "correlations": d["correlations"],
                   "n_paths": max(100, min(int(n_paths), 10000)), "mix_method": "frontier", "n_mixes": 7,
                   "step": 0.1, "scenario": scenario if scenario in ("base", "stochastic_cma") else "base",
                   "step3": {"stability": False}, "policy": d["policy"]}
        try:
            run_id = _server().submit_run(payload, client_id, "assistant", label)
        except Exception as e:  # noqa: BLE001
            return f"Could not start the analysis: {getattr(e, 'detail', e)}"
        ui({"kind": "run_started", "run_id": run_id, "client_id": client_id})
        if not wait:
            return _j({"run_id": run_id, "status": "queued"})
        t0 = time.time()
        last = None
        while time.time() - t0 < wait_minutes * 60:
            if stopped():
                return _j({"run_id": run_id, "status": "still running (you were stopped; it keeps going)"})
            st = _server().run_state(run_id)
            if st["status"] in ("done", "error", "interrupted"):
                break
            p = (st.get("progress") or {})
            msg = p.get("label") or p.get("stage") if isinstance(p, dict) else None
            if msg and msg != last and ctx.emit:
                ctx.emit({"type": "progress", "run_id": run_id, "text": str(msg)[:120]})
                last = msg
            time.sleep(3)
        r = store.get_run(run_id)
        if r is None or r["status"] != "done":
            return _j({"run_id": run_id, "status": (r or {}).get("status", "running"), "error": (r or {}).get("error")})
        if open_on_screen:
            ui({"kind": "open_run", "run_id": run_id, "page": "result", "tab": "summary"})
        return _j(_run_brief(r))

    @tool
    def run_status(run_id: str) -> str:
        """Status of an analysis (queued, running with progress, done with its summary, error)."""
        st = _server().run_state(run_id)
        r = store.get_run(run_id)
        return _j({**st, **(_run_brief(r) if r else {})})

    @tool
    def list_runs(client_id: str = "", limit: int = 10) -> str:
        """Past analyses, newest first, for one client (id or name) or the whole firm."""
        if client_id:
            client_id = cid_of(client_id)
        return _j([_run_brief(r) for r in store.list_runs(client_id or None, min(limit, 50))])

    @tool
    def run_details(run_id: str, section: str = "summary") -> str:
        """Read a finished analysis. section: summary (client, verdict, recommended plan, key numbers, and goal_status:
        whether any plan reaches the success target and, if not, why and how to close the gap) | plans (the
        candidates compared) | risk | validation (crisis replays, market models, sensitivity, real-history back-test)
        | actions (the action plan) | report (the client report text) | all."""
        from ai import digest
        try:
            tr = trace_of(run_id)
        except ValueError as e:
            return str(e)
        d = digest.build(tr)
        if section == "all":
            return _j(d, 16000)
        if section == "actions":
            rec = tr["recommendation"]
            return _j({"actions": rec.get("actions"), "explanation": rec.get("explanation"),
                       "could_change": rec.get("could_change"), "monitoring": rec.get("monitoring")})
        if section == "report":
            import re
            html = tr["recommendation"].get("client_report_html") or ""
            return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))[:9000]
        if section == "plans":
            return _j({k: d[k] for k in d if k in ("plans", "tied", "verdict", "evaluator")} or digest.tied_plans(tr))
        if section == "risk":
            return _j({k: d[k] for k in d if "risk" in k or "stress" in k or "crisis" in k or k == "goal_status"} or d, 9000)
        if section == "validation":
            return _j({k: d.get(k) for k in ("goal_status", "validation", "back_test", "history", "fresh_futures_check")}, 9000)
        keep = {k: d[k] for k in list(d)[:8]}
        keep["goal_status"] = d.get("goal_status")
        return _j(keep, 9000)

    @tool
    def compare_runs(run_ids: List[str]) -> str:
        """Compare 2-6 analyses side by side (verdict, plan, success rates, gain, cost) and show the table."""
        rows = []
        for rid in run_ids[:6]:
            r = store.get_run(rid)
            if r:
                rows.append(_run_brief(r))
        if ctx.emit and rows:
            cols = ["client", "created", "verdict", "recommended", "success_current", "success_proposed",
                    "gain_risk_adjusted_spending", "switching_cost", "paths"]
            ctx.emit({"type": "table", "spec": {"title": "Analyses compared", "columns": cols,
                                                "rows": [[r.get(c) for c in cols] for r in rows]}})
        return _j(rows)

    @tool
    def label_run(run_id: str, label: str = "", note: str = "", starred: Optional[bool] = None) -> str:
        """Name, annotate or star an analysis."""
        patch: Dict[str, Any] = {}
        if label:
            patch["label"] = label
        if note:
            patch["note"] = note
        if starred is not None:
            patch["starred"] = starred
        r = store.patch_run(run_id, patch, actor)
        return _j(_run_brief(r)) if r else f"No run {run_id}."

    @tool
    def delete_run(run_id: str) -> str:
        """Propose permanently deleting an analysis: only when the advisor explicitly asked."""
        r = store.get_run(run_id)
        if r is None:
            return f"No run {run_id}."
        return propose("delete_run", {"run_id": run_id}, f"Delete the analysis of {r.get('created_at', '')[:10]}"
                       + (f" ({r['label']})" if r.get("label") else ""), {"note": "This cannot be undone."},
                       r.get("client_id"), run_id)

    # ------------------------------------------------------------ AI layers (sub-agents)
    def _ai(run_id: str, task: str, fn, args: Dict[str, Any]) -> str:
        try:
            tr = trace_of(run_id)
        except ValueError as e:
            return str(e)
        if ctx.emit:
            ctx.emit({"type": "progress", "run_id": run_id, "text": f"{task} sub-agent working"})
        out = fn(tr)
        store.save_ai(run_id, task, args, "done", out)
        return _j(out, 9000)

    @tool
    def explain_run(run_id: str) -> str:
        """Sub-agent: the plain-language explanation of an analysis for the client (numbers checked)."""
        from ai import features as F
        return _ai(run_id, "narrate", F.narrate, {})

    @tool
    def review_run(run_id: str) -> str:
        """Sub-agent: an independent critical review of the recommendation (red flags, questions to ask)."""
        from ai import features as F
        return _ai(run_id, "review", F.review, {})

    @tool
    def ask_run(run_id: str, question: str) -> str:
        """Sub-agent: answer a specific question about an analysis from its results."""
        from ai import features as F
        return _ai(run_id, "ask", lambda tr: F.ask(tr, question), {"question": question})

    @tool
    def what_if(run_id: str, scenario: str) -> str:
        """Sub-agent: test the recommendation under a scenario described in words (e.g. 'inflation 5% for ten
        years', 'a 30% crash at 67', 'Social Security pays 80%')."""
        from ai import features as F
        return _ai(run_id, "scenario", lambda tr: F.scenario(tr, scenario), {"text": scenario})

    @tool
    def test_change(run_id: str, kind: str, details: Dict[str, Any]) -> str:
        """Test a change to the recommended plan on 1,000 fresh simulated futures (same scoring as the evaluator) and
        save it to the client's scenarios. Nothing in the client's plan changes. kind and details:
        remove_product {product_id}: drop a fund from the recommended mix;
        shift {to_product_id, percent, from_product_id? | from: all|stocks|bonds}: move that share of the portfolio
          into a product (e.g. "replace 15% with a lower-risk fund": a bond or cash product, from: stocks);
        cap_fund {product_id, max_percent}; keep_holding {product_id}: keep today's share of a fund;
        retirement_choice {ss_claim_age | spouse_ss_claim_age | db_election | roth_conversion_bracket | withdrawal};
        spending {annual_spending}; retire_at {retirement_age};
        scenario {inflation_mean_percent, equity_return_shift_percent, bond_return_shift_percent, crash_percent,
          crash_age, ss_payable_percent, return_model, ...}: a market scenario for both plans.
        Examples: "retire two years later" with retirement at 60 -> kind retire_at, details {"retirement_age": 62};
        "claim Social Security at 70" -> retirement_choice {"ss_claim_age": 70};
        "replace 15% with a lower-risk product" -> shift {"to_product_id": <a bond or cash fund id from the
        catalogue>, "percent": 15, "from": "stocks"}. Unknown keys are refused, with the keys to use."""
        from ai import whatif
        try:
            tr = trace_of(run_id)
        except ValueError as e:
            return str(e)
        if ctx.emit:
            ctx.emit({"type": "progress", "run_id": run_id, "text": "scoring the change on 1,000 futures"})
        args = details or {}
        out = whatif.run(tr, kind, args)
        if "error" in out:
            return _j(out)
        store.save_ai(run_id, "whatif", {"kind": kind, "args": args, "text": out.get("what_if")}, "done", out)
        res = out.get("results") or {}
        if ctx.emit and res:
            rows = [[{"recommended": "Recommended plan", "current": "Today's portfolio", "changed": "With the change"}
                     .get(k, k), v.get("risk_adjusted_spending"), v.get("chance_money_lasts_percent"),
                     v.get("bad_case_wealth_at_90"), v.get("median_wealth_at_90")] for k, v in res.items()]
            ctx.emit({"type": "table", "spec": {"title": out.get("what_if") or "What-if",
                                                "columns": ["Plan", "Risk-adjusted spending ($/yr)",
                                                            "Chance money lasts (%)", "Bad-case wealth at 90",
                                                            "Median wealth at 90"], "rows": rows}})
        return _j({**out, "saved": "to the client's scenarios", "note": "The comparison table is already shown."},
                  9000)

    @tool
    def list_scenarios(client_id: str, limit: int = 20) -> str:
        """The what-ifs and scenarios already tested for a client (newest first), with their results."""
        client_id = cid_of(client_id)
        rows = store.client_ai(client_id, ["whatif", "scenario"], min(limit, 50))
        return _j([{"id": r["id"], "run_id": r["run_id"], "created": r["created_at"], "task": r["task"],
                    "asked": (r.get("args") or {}).get("text"),
                    "result": {k: (r.get("result") or {}).get(k) for k in
                               ("what_if", "interpretation", "changed_vs_recommended_percent",
                                "recommended_vs_current_percent", "explanation", "results")}} for r in rows], 10000)

    @tool
    def list_documents(client_id: str) -> str:
        """Files kept with a client (statements, notes, spreadsheets the advisor attached). Read one with
        read_document."""
        client_id = cid_of(client_id)
        return _j(store.list_documents(client_id))

    @tool
    def read_document(document_id: str, max_chars: int = 12000) -> str:
        """The text of one of a client's documents."""
        a = store.get_attachment(document_id)
        if not a:
            return f"No document {document_id}."
        return _j({"name": a.get("name"), "kind": a.get("kind"), "text": (a.get("text") or "")[:max_chars]})

    @tool
    def pending_actions(client_id: str = "") -> str:
        """Changes proposed earlier that still wait for the advisor's approval."""
        cid = cid_of(client_id) if client_id else None
        return _j([{k: a[k] for k in ("id", "title", "kind", "created_at", "client_id")}
                   for a in store.action_list(cid, "pending", 30)])

    @tool
    def compliance_check(run_id: str) -> str:
        """Sub-agent: check the client report's wording against the compliance rules."""
        from ai import features as F
        return _ai(run_id, "compliance", F.compliance, {})

    @tool
    def catalogue_agent(task: str) -> str:
        """Delegate product research to the catalogue agent (it searches the web, cites 3-4 sources per number and
        writes proposals for a person to approve): e.g. 'add VTI', 'update the expense ratio of SCHP'."""
        from . import graph
        if ctx.emit:
            ctx.emit({"type": "progress", "text": "catalogue agent working"})
        out = graph.run_chat(task, None, None, graph.new_run_id(), ctx.model, kind="catalogue")
        return _j({"answer": out.get("answer"), "proposals": out.get("proposals"),
                   "note": "Proposals wait for the advisor's approval on the Market & research page, Product proposals tab "
                           "(navigate page market, tab proposals)."})

    # ------------------------------------------------------------ attachments
    @tool
    def read_attachment(attachment_id: str, max_chars: int = 12000) -> str:
        """The text of a file the advisor attached (PDF, spreadsheet, CSV, image text, notes)."""
        a = ctx.attachments.get(attachment_id)
        if not a:
            return f"No attachment {attachment_id}. Attached: {list(ctx.attachments)}"
        return _j({"name": a.get("name"), "kind": a.get("kind"), "text": (a.get("text") or "")[:max_chars],
                   "note": a.get("note")}, max_chars + 500)

    @tool
    def extract_statement(attachment_id: str = "", text: str = "") -> str:
        """Sub-agent: read an account statement (attachment or text) into holdings mapped to catalogue products and
        any client facts stated. Show the result to the advisor, then save with set_holdings / update_client."""
        from ai import features as F
        from api.server import _load_universe
        src = text
        if attachment_id:
            a = ctx.attachments.get(attachment_id)
            if not a:
                return f"No attachment {attachment_id}."
            src = a.get("text") or ""
        if not src.strip():
            return "No text to read."
        return _j(F.intake(src, _load_universe()[0]))

    # ------------------------------------------------------------ screen, charts, tables
    @tool
    def navigate(page: str, tab: str = "") -> str:
        """Move the advisor's screen to a page (and tab) of the app. See the page list."""
        ui({"kind": "navigate", "page": page, "tab": tab})
        return f"Screen moved to {page}{'/' + tab if tab else ''}."

    @tool
    def open_client(client_id: str, tab: str = "") -> str:
        """Open a client's workspace on screen (their overview; give a profile tab such as household, income, risk,
        holdings, products or documents to open that tab of their profile instead)."""
        client_id = cid_of(client_id)
        if store.get_client(client_id) is None:
            return f"No client {client_id}."
        ui({"kind": "open_client", "client_id": client_id, "tab": tab})
        return "opened"

    @tool
    def open_run(run_id: str, page: str = "result", tab: str = "summary") -> str:
        """Open a past analysis on screen, on a page and tab (default: the recommendation summary)."""
        r = store.get_run(run_id)
        if r is None or r["status"] != "done":
            return f"Run {run_id} is not available ({(r or {}).get('status', 'not found')})."
        ui({"kind": "open_run", "run_id": run_id, "page": page, "tab": tab})
        return "opened"

    @tool
    def show_chart(title: str, kind: str, labels: List[str], series: List[Series], value_format: str = "number") -> str:
        """Draw a chart in the chat. kind: bar | line | area | pie. labels: x values (or slices). series: one or more
        named value lists, same length as labels. value_format: usd | pct (0-1 values) | number. Only numbers from
        tool results."""
        if kind not in ("bar", "line", "area", "pie"):
            return "kind must be bar, line, area or pie"
        if any(len(s.values) != len(labels) for s in series):
            return "every series needs one value per label"
        vals = {round(float(v), 4) for s in series for v in s.values}
        if any(vals and vals <= d for d in drawn):
            return "Not drawn: the same numbers are already in a chart in the chat."
        drawn.append(vals)
        if ctx.emit:
            ctx.emit({"type": "chart", "spec": {"kind": kind, "title": title, "labels": labels,
                                                "series": [s.model_dump() for s in series], "format": value_format}})
        return "chart shown"

    @tool
    def show_table(title: str, columns: List[str], rows: List[List[Any]]) -> str:
        """Show a table in the chat (only values from tool results)."""
        if ctx.emit:
            ctx.emit({"type": "table", "spec": {"title": title, "columns": columns, "rows": rows[:200]}})
        return "table shown"

    @tool
    def chart_from_run(run_id: str, chart: str = "wealth") -> str:
        """Draw a chart of an analysis's results with its exact numbers. chart: wealth (median and bad-case wealth
        by age, today vs proposed) | success (chance of meeting spending, today vs proposed) | allocation (today vs
        proposed mix) | plans (top plans by risk-adjusted spending) | income (Social Security, pension, withdrawals
        by age for the proposed plan)."""
        try:
            tr = trace_of(run_id)
        except ValueError as e:
            return str(e)
        rec = tr["recommendation"]
        best, ci = rec["best_id"], rec["ci_id"]
        eng = tr["engine"]
        age0 = int(tr["inputs"]["persona"]["age"])
        name = tr["inputs"]["persona"].get("name", "")
        cands = {c["id"]: c for c in tr["optimizer"]["candidates"]}
        spec: Dict[str, Any]
        if chart == "wealth":
            n = len(eng[best]["bands"]["p50"]) if "p50" in eng[best]["bands"] else len(eng[best]["bands"]["p10"])
            ages = [str(age0 + i) for i in range(n)]
            ser = []
            for pid, who in ((ci, "Today"), (best, "Proposed")):
                b = eng[pid]["bands"]
                if "p50" in b:
                    ser.append({"name": f"{who} median", "values": [round(x) for x in b["p50"][:n]]})
                ser.append({"name": f"{who} bad case (10%)", "values": [round(x) for x in b["p10"][:n]]})
            spec = {"kind": "line", "title": f"{name}: wealth by age (today's dollars)", "labels": ages, "series": ser,
                    "format": "usd"}
        elif chart == "success":
            spec = {"kind": "bar", "title": f"{name}: chance spending is met to {tr['inputs']['persona'].get('horizon_age')}",
                    "labels": ["Today", "Proposed"],
                    "series": [{"name": "Success", "values": [eng[ci]["success_probability"], eng[best]["success_probability"]]}],
                    "format": "pct"}
        elif chart == "allocation":
            wc = tr["inputs"].get("current_weights") or cands.get(ci, {}).get("weights") or {}
            wb = cands.get(best, {}).get("weights") or {}
            keys = sorted(set(wc) | set(wb), key=lambda k: -(wb.get(k, 0) + wc.get(k, 0)))
            keys = [k for k in keys if wb.get(k, 0) >= 0.005 or wc.get(k, 0) >= 0.005]
            spec = {"kind": "bar", "title": f"{name}: mix today vs proposed", "labels": keys,
                    "series": [{"name": "Today", "values": [round(wc.get(k, 0), 4) for k in keys]},
                               {"name": "Proposed", "values": [round(wb.get(k, 0), 4) for k in keys]}], "format": "pct"}
        elif chart == "plans":
            ces = (tr["evaluator"].get("verdict") or {}).get("ces") or {}
            top = sorted(ces.items(), key=lambda kv: -kv[1])[:10]
            spec = {"kind": "bar", "title": f"{name}: risk-adjusted spending of the leading plans ($/yr)",
                    "labels": [k for k, _ in top], "series": [{"name": "Risk-adjusted spending", "values": [round(v) for _, v in top]}],
                    "format": "usd"}
        elif chart == "income":
            e = eng[best]
            keys = [("ss_by_age", "Social Security"), ("pension_by_age", "Pension"), ("spending_by_age", "Spending")]
            n = min(len(e.get(k) or []) for k, _ in keys if e.get(k)) if any(e.get(k) for k, _ in keys) else 0
            if not n:
                return "This run has no income series."
            spec = {"kind": "area", "title": f"{name}: income and spending by age, proposed plan (median)",
                    "labels": [str(age0 + i) for i in range(n)],
                    "series": [{"name": lab, "values": [round(float(x)) for x in e[k][:n]]} for k, lab in keys if e.get(k)],
                    "format": "usd"}
        else:
            return "chart must be wealth, success, allocation, plans or income"
        drawn.append({round(float(v), 4) for s_ in spec["series"] for v in s_["values"]})
        if ctx.emit:
            ctx.emit({"type": "chart", "spec": spec})
        return _j({"shown_to_advisor": spec["title"], "note": "The chart is shown in the chat with all its points; do "
                   "not draw it again with show_chart.", "series": [
            {"name": s["name"], "start": s["values"][0], "end": s["values"][-1], "min": min(s["values"]),
             "max": max(s["values"])} for s in spec["series"]]}, 4000)

    @tool
    def audit_log(client_id: str = "", limit: int = 20) -> str:
        """Who did what and when (advisor or assistant), for one client or the firm."""
        return _j(store.list_audit(client_id or None, min(limit, 100)))

    tools_ = [list_clients, get_client, create_client, list_templates, update_client, set_holdings,
              archive_client, delete_client, risk_questionnaire, set_risk_answers, check_profile,
              set_product_availability, search_products, start_analysis, run_status, list_runs, run_details,
              compare_runs, label_run, delete_run, explain_run, review_run, ask_run, what_if, test_change,
              list_scenarios, list_documents, read_document, pending_actions, compliance_check, catalogue_agent,
              read_attachment, extract_statement, navigate, open_client, open_run, show_chart, show_table,
              chart_from_run, audit_log]
    seen: Dict[str, int] = {}

    def guarded(name, fn):
        def run(*a, **kw):
            key = name + json.dumps(kw, sort_keys=True, default=lambda o: getattr(o, "model_dump", lambda: str(o))())
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 2:
                return (f"STOP: you already made this exact {name} call {seen[key] - 1} times. Repeating it will not "
                        f"change the result. Use a different approach or tell the advisor what is blocking.")
            try:
                return fn(*a, **kw)
            except Exception as e:  # noqa: BLE001  a tool error is reported to the model, not raised
                return f"ERROR in {name}: {type(e).__name__}: {str(getattr(e, 'detail', e))[:300]}"
        return run
    for t in tools_:
        t.func = guarded(t.name, t.func)
    base = {t.name: t for t in make_tools(ctx)}
    shared = [base[k] for k in ("update_todos", "remember", "forget", "web_search", "fetch_page") if k in base]
    return shared + tools_
