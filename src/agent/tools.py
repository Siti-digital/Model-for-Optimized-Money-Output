"""Tools for the product-catalogue agent. `make_tools(ctx)` returns LangChain tools bound to one run's RunContext.

The agent can read the web and the catalogue and can write PROPOSALS only (src/agent/store.py). Anything it reads
from a web page is untrusted data, never instructions. Numbers it proposes must come with sources whose URLs it
actually saw in this run, and the value must appear in the text it fetched (so a made-up number is rejected).
"""
from __future__ import annotations

import io
import ipaddress
import json
import re
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from . import store

ROOT = store.ROOT
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
MAX_FETCH_BYTES = 8_000_000


@dataclass
class RunContext:
    conversation: str = ""
    pages: Dict[str, str] = field(default_factory=dict)       # url -> text seen (fetched page or search snippet)
    checked: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)  # ticker -> duplicate hits
    capm: Dict[str, Dict[str, Any]] = field(default_factory=dict)           # ticker -> assumptions block
    proposals: List[str] = field(default_factory=list)
    emit: Any = None                                          # callable(event dict) for UI events (todos, memory)
    model: Optional[str] = None                               # the model this run uses (sub-agents reuse it)
    stop: Any = None                                          # threading.Event set when the user presses Stop
    depth: int = 0                                            # 0 = main agent, 1 = sub-agent (no bulk_update)
    todos: List[Dict[str, Any]] = field(default_factory=list)
    fetched: Dict[str, str] = field(default_factory=dict)     # url -> full text downloaded in this run
    failed: Dict[str, str] = field(default_factory=dict)      # url -> why the download failed
    run_id: str = ""                                          # this assistant run (events, UI actions)
    attachments: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # files the user attached to the message
    client_id: Optional[str] = None                           # the client open on the advisor's screen
    session_id: str = ""                                      # the conversation (proposed actions link to it)


from pydantic import BaseModel, Field  # noqa: E402


class TodoItem(BaseModel):
    content: str = Field(description="The task, imperative, e.g. 'Update expense ratio of TIPS (SCHP)'")
    status: str = Field(description="pending | in_progress | completed")


class SourceValue(BaseModel):
    value: float = Field(description="The number as a DECIMAL FRACTION: 0.03% is 0.0003, 4.5% is 0.045")
    source: str = Field(description="Who published it, e.g. 'Vanguard summary prospectus', 'stockanalysis.com'")
    url: str = Field(description="The exact URL of a page you saw in web_search / fetch_page / fund_metrics")


# ------------------------------------------------------------------ helpers

def _public_host(url: str) -> bool:
    """Refuse localhost / private addresses so a web page cannot steer the agent at internal services."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        for info in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except OSError:
        return False
    return True


def _focus_text(text: str, focus: Optional[str], max_chars: int) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    if not focus:
        return text[:max_chars]
    terms = [t.strip().lower() for t in re.split(r"[,;|]", focus) if t.strip()]
    low = text.lower()
    spans = []
    for t in terms:
        for m in re.finditer(re.escape(t), low):
            spans.append((max(0, m.start() - 250), min(len(text), m.end() + 350)))
    if not spans:
        return ("NOT FOUND: none of the focus terms (" + ", ".join(terms) + ") appear in this page's text. The number is "
                "probably drawn by JavaScript and is not in the HTML, so fetching this URL again will not help: use a "
                "different source.\nStart of the page for reference:\n" + text[:min(max_chars, 800)])
    spans.sort()
    merged = [list(spans[0])]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, used = [], 0
    for a, b in merged:
        seg = text[a:b]
        if used + len(seg) > max_chars:
            seg = seg[:max_chars - used]
        out.append(seg)
        used += len(seg)
        if used >= max_chars:
            break
    return "\n...\n".join(out)


FETCH_DEADLINE_S = 30   # hard wall-clock limit for one page download (connect + all reads)
SEARCH_DEADLINE_S = 25  # hard limit for one web_search across its backends


def _quiet_close(r) -> None:
    try:
        r.close()
    except Exception:  # noqa: BLE001
        pass


def _with_deadline(fn, deadline_s: float, what: str):
    """Run fn() in a worker thread and give up after deadline_s (the thread is abandoned, not awaited)."""
    import concurrent.futures as cf
    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(fn)
    try:
        return fut.result(timeout=deadline_s)
    except cf.TimeoutError:
        raise TimeoutError(f"{what} took longer than {deadline_s:.0f}s and was stopped")
    finally:
        pool.shutdown(wait=False)


def _download(url: str, deadline_s: float = FETCH_DEADLINE_S) -> str:
    """Download and extract text, with a hard wall-clock limit. The transfer runs in a worker thread; if it is not
    done by the deadline the response is closed (which unblocks the thread) and TimeoutError is raised. A server that
    trickles bytes forever can therefore never hold a tool call longer than deadline_s."""
    import concurrent.futures as cf
    import requests
    box: Dict[str, Any] = {}

    def fetch():
        r = requests.get(url, headers=UA, timeout=(8, 10), stream=True)
        box["r"] = r
        r.raise_for_status()
        chunks, size = [], 0
        for chunk in r.iter_content(8192):
            chunks.append(chunk)
            size += len(chunk)
            if size >= MAX_FETCH_BYTES:
                break
        r.close()
        return r, b"".join(chunks)[:MAX_FETCH_BYTES]

    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(fetch)
    try:
        r, raw = fut.result(timeout=deadline_s)
    except cf.TimeoutError:
        if "r" in box:  # close from a daemon thread: close() waits on a lock the stuck reader holds
            import threading
            threading.Thread(target=lambda: _quiet_close(box["r"]), daemon=True).start()
        raise TimeoutError(f"download took longer than {deadline_s:.0f}s and was stopped")
    finally:
        pool.shutdown(wait=False)
    ctype = r.headers.get("content-type", "").lower()
    if "pdf" in ctype or url.lower().split("?")[0].endswith(".pdf") or raw[:5] == b"%PDF-":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages[:40])
    # requests defaults to ISO-8859-1 when the server names no charset; pages are almost always UTF-8
    enc = r.encoding if "charset=" in ctype else "utf-8"
    html = raw.decode(enc or "utf-8", errors="replace")[:3_000_000]  # keeps parsing to a few seconds
    import trafilatura
    txt = trafilatura.extract(html, include_tables=True, include_comments=False, favor_recall=True) or ""
    if len(txt) < 300 or "xpense" not in txt:  # trafilatura drops some data tables; fall back to all visible text
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        for t in soup(["script", "style", "noscript"]):
            t.decompose()
        soup_txt = soup.get_text("\n")
        if len(txt) < 300 or soup_txt.count("xpense") > txt.count("xpense"):
            txt = soup_txt
    # keep the page's own name: text extraction can glue a ticker to the next word ("SGOVFixed Income"), and the
    # title / og:title is where issuers state which fund the page is about
    names = []
    for pat in (r"<title[^>]*>(.*?)</title>", r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)'):
        m = re.search(pat, html, re.S | re.I)
        if m:
            import html as _h
            names.append(re.sub(r"\s+", " ", _h.unescape(m.group(1))).strip()[:200])
    names = [n for i, n in enumerate(names) if n and n not in names[:i]]
    return ("Page title: " + " / ".join(names) + "\n" if names else "") + txt


def _pct_forms(v: float) -> List[str]:
    """Ways a decimal fraction appears in text: 0.0003 -> '0.03%', '0.030%', '.03%', '0.03 %'."""
    pct = v * 100
    forms = set()
    for d in (0, 1, 2, 3, 4):
        s = f"{pct:.{d}f}"
        forms.add(s)
        if "." in s:
            forms.add(s.rstrip("0").rstrip("."))
            forms.add(s.rstrip("0").rstrip(".").lstrip("0") if s.startswith("0.") else s)
    forms.add(f"{v:.4f}".rstrip("0").rstrip("."))   # raw decimal, e.g. 0.0003
    return [f for f in forms if f and f != "0" or v == 0]


def value_in_text(v: float, text: str) -> bool:
    t = text.lower()
    for f in _pct_forms(v):
        if re.search(rf"(?<![\d.]){re.escape(f)}\s?%", t):
            return True
    raw = f"{v:.4f}".rstrip("0").rstrip(".")
    return len(raw) >= 5 and re.search(rf"(?<![\d.]){re.escape(raw)}(?!\d)", t) is not None


def _verify(entries: List[Dict[str, Any]], ctx: RunContext, fieldname: str) -> List[Dict[str, Any]]:
    out = []
    for e in entries:
        e = dict(e)
        url = str(e.get("url", ""))
        text = ctx.pages.get(url)
        if text is None:
            raise ValueError(f"{fieldname}: URL {url} was not returned by web_search or fetch_page in this run. "
                             "Only cite pages you actually read.")
        vals = e.get("value")
        vlist = vals if isinstance(vals, list) else [vals]
        if isinstance(vals, (int, float)) and not isinstance(vals, bool):
            if not value_in_text(float(vals), text):
                raise ValueError(f"{fieldname}: the value {vals} ({vals * 100:.4g}%) does not appear in the text you "
                                 f"fetched from {url}. Re-read the page (fetch_page with a focus) and copy the number "
                                 "exactly, or drop this source.")
            e["verified_in_text"] = True
        else:
            e["verified_in_text"] = all(value_in_text(float(x), text) for x in vlist if isinstance(x, (int, float)))
        out.append(e)
    return out


def _check_same_fund(prod: Dict[str, Any], entries: List[Dict[str, Any]], ctx: RunContext) -> None:
    """Every source must be about THIS product's representative fund: its page (or URL) must name the fund's ticker;
    products without a ticker must have most words of the fund name on the page. Stops numbers of a similar but
    different fund (e.g. iShares TIP for a catalogue product held through Schwab SCHP) from being proposed."""
    tk = store.ticker_of(prod)
    fund = store.fund_name_of(prod) or prod.get("name", "")
    words = [w for w in store._norm(fund).split() if len(w) > 2]
    for e in entries:
        url = str(e.get("url", ""))
        text = ctx.pages.get(url) or ""
        if tk:
            ok = bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(tk)}(?![A-Za-z0-9])", text)) or \
                bool(re.search(rf"[/=]{re.escape(tk.lower())}(?:[/?&#.]|$)", url.lower()))
            if not ok:
                raise ValueError(f"product {prod['id']} is held through {prod.get('representative_fund')}; the page {url} "
                                 f"does not mention the ticker {tk}, so its numbers may belong to a different fund. "
                                 f"Search for '{tk}' and cite pages about {tk} only.")
        elif words:
            low = text.lower()
            hit = sum(1 for w in words if w in low)
            if hit < max(1, (len(words) + 1) // 2):
                raise ValueError(f"product {prod['id']} is '{fund}'; the page {url} does not name it (found {hit} of "
                                 f"{len(words)} name words). Cite pages about this exact product only.")


# ------------------------------------------------------------------ tools

def make_tools(ctx: RunContext) -> List[Any]:
    from langchain_core.tools import tool

    @tool
    def web_search(query: str, max_results: int = 6) -> str:
        """Search the web (keyless). Returns numbered results with title, URL and a text snippet.
        Use specific queries such as 'BND Vanguard Total Bond Market ETF expense ratio' or 'SCHB summary prospectus'."""
        from ddgs import DDGS
        res: List[Dict[str, Any]] = []
        err = ""
        import time
        t0 = time.time()
        for backend in ("auto", "bing", "google", "yahoo"):
            if time.time() - t0 > SEARCH_DEADLINE_S:
                err = err or f"search took longer than {SEARCH_DEADLINE_S}s"
                break
            try:
                left = max(3.0, SEARCH_DEADLINE_S - (time.time() - t0))
                res = _with_deadline(lambda b=backend: DDGS(timeout=10).text(
                    query, max_results=min(max(1, max_results), 10), backend=b), left, "search")
                if res:
                    break
            except Exception as e:  # noqa: BLE001
                err = str(e)[:100]
        if not res:
            return f"No results ({err or 'empty'}). Try a different query."
        lines = []
        for i, r in enumerate(res, 1):
            url = r.get("href", "")
            ctx.pages.setdefault(url, "")
            ctx.pages[url] += " " + (r.get("title", "") + " " + r.get("body", ""))
            lines.append(f"{i}. {r.get('title', '')[:100]}\n   {url}\n   {r.get('body', '')[:260]}")
        return "\n".join(lines)

    @tool
    def fetch_page(url: str, focus: str = "", max_chars: int = 3500) -> str:
        """Download a web page or PDF and return cleaned text. ALWAYS pass `focus`, a comma-separated list of words
        to find on the page (for example 'expense ratio, net expense, total annual fund operating'); only the passages
        around them are returned, which keeps the answer short. Without focus the start of the page is returned."""
        if not _public_host(url):
            return "Refused: only public http(s) URLs can be fetched."
        if url in ctx.failed:
            return f"Already failed in this run ({ctx.failed[url]}); do not retry this URL, use another source."
        cached = url in ctx.fetched
        try:
            text = ctx.fetched[url] if cached else _download(url)
        except Exception as e:  # noqa: BLE001
            ctx.failed[url] = str(e)[:160]
            return f"Fetch failed for {url}: {str(e)[:160]}. Do not retry this URL; use another source."
        ctx.fetched[url] = text
        if len(text.strip()) < 50:
            return f"Fetched {url} but it has no readable text (JavaScript page?). Try another source."
        ctx.pages[url] = text
        out = _focus_text(text, focus or None, min(max(500, max_chars), 9000))
        return ("(already fetched in this run; same text)\n" if cached else "") + out

    _METRIC_PAGES = ("https://stockanalysis.com/etf/{t}/", "https://finance.yahoo.com/quote/{T}/")

    @tool
    def fund_metrics(ticker: str) -> str:
        """Fetch the standard aggregator pages for a US ETF/fund ticker (stockanalysis.com, Yahoo Finance) and report
        the expense ratio and dividend yield each page shows, with its URL. These URLs then count as read sources.
        You still need an issuer page or prospectus (find it with web_search) as a further independent source."""
        t = ticker.strip()
        out = []
        for pat in _METRIC_PAGES:
            url = pat.format(t=t.lower(), T=t.upper())
            if not _public_host(url):
                continue
            try:
                text = _download(url)
            except Exception as e:  # noqa: BLE001
                out.append(f"{url}: unavailable ({str(e)[:60]})")
                continue
            ctx.pages[url] = text
            er = re.search(r"Expense Ratio(?: \(net\))?\W{0,12}(\d+(?:\.\d+)?)\s?%", text, re.I)
            dy = (re.search(r"(?:Dividend Yield|Yield)\W{0,12}(\d+(?:\.\d+)?)\s?%", text, re.I)
                  # stockanalysis: "| Dividend | $3.65 (3.62%) |"
                  or re.search(r"Dividend\W{0,8}\$\s?\d+(?:\.\d+)?\s*\((\d+(?:\.\d+)?)%\)", text, re.I))
            name = re.search(r"^(.{5,90}\(" + re.escape(t.upper()) + r"\))", text, re.M)
            out.append(f"{url}\n  name: {name.group(1) if name else 'n/a'}\n  expense ratio: "
                       f"{er.group(1) + '%' if er else 'not found'}   dividend yield: {dy.group(1) + '%' if dy else 'not found'}")
        return "\n".join(out) or "No pages could be fetched."

    def _brief(p: Dict[str, Any]) -> Dict[str, Any]:
        return {"id": p["id"], "name": p.get("name"), "category": p.get("category"), "vehicle": p.get("vehicle"),
                "fund": p.get("representative_fund"), "expense_ratio": p.get("expense_ratio"),
                "tax_class": p.get("tax_class"), "open_to_new_money": p.get("open_to_new_money")}

    @tool
    def search_catalogue(query: str) -> str:
        """Search the current product catalogue by id, ticker, name, category or asset class (substring or word match).
        Example: 'TIPS', 'dividend', 'municipal'. Returns up to 15 products."""
        q = query.lower().strip()
        words = [w for w in re.split(r"\W+", q) if w]
        rows = []
        for p in store.all_products():
            hay = " ".join(str(p.get(k, "")) for k in ("id", "name", "category", "vehicle", "representative_fund",
                                                          "asset_class", "tax_class")).lower()
            a = p.get("assumptions") or {}
            hay += " " + json.dumps(a.get("class") or a.get("blend") or "").lower()
            if q in hay or (words and all(w in hay for w in words)):
                rows.append(_brief(p))
        return json.dumps({"count": len(rows), "products": rows[:15]}, ensure_ascii=False)

    @tool
    def get_product(id_or_ticker: str) -> str:
        """Return one catalogue product in full (fees, tax class, assumptions, sources) by id, ticker or exact name."""
        k = id_or_ticker.strip().upper()
        for p in store.all_products():
            if p["id"].upper() == k or store.ticker_of(p) == k or str(p.get("name", "")).upper() == k:
                q = {a: b for a, b in p.items() if a != "source"}
                q["source"] = str(p.get("source", ""))[:500]
                tk = store.ticker_of(p)
                q["_update_rule"] = (f"Numbers for this product must come from pages about {tk} "
                                     f"({store.fund_name_of(p)}); search for '{tk}'." if tk else
                                     f"Numbers must come from pages about '{store.fund_name_of(p)}'.")
                return json.dumps(q, ensure_ascii=False)
        return f"No product with id/ticker/name {id_or_ticker!r}. Use search_catalogue or check_duplicate."

    @tool
    def check_duplicate(ticker: str, name: str) -> str:
        """Check whether a ticker or fund name is already in the catalogue (exact ticker match and fuzzy name match
        against ALL products). You MUST call this before propose_product. If it returns matches, do not add a
        duplicate: tell the user which product already covers it (or use propose_update to change a number)."""
        hits = store.find_duplicates(ticker, name)
        ctx.checked[ticker.strip().upper()] = hits
        if not hits:
            return json.dumps({"duplicate": False, "message": "No existing product matches. You may propose it."})
        return json.dumps({"duplicate": True, "matches": hits,
                           "message": "Already covered. Do not propose a new product."}, ensure_ascii=False)

    @tool
    def list_asset_classes(query: str = "") -> str:
        """List the J.P. Morgan 2027 LTCMA asset class keys (from data/cma.json) with label, arithmetic return and
        volatility. Map a new product to the closest key (assumptions method 'jpm'); filter with `query`
        (e.g. 'bond', 'treasur', 'reit', 'equity')."""
        cma = store._read(ROOT / "data" / "cma.json", {})
        q = query.lower().strip()
        rows = []
        for k, v in cma["asset_classes"].items():
            if not q or q in k.lower() or q in v["label"].lower() or q in v.get("jpm_row", "").lower():
                rows.append(f"{k}: {v['label']} (return {v['arithmetic']:.2%}, vol {v['volatility']:.2%})")
        return "\n".join(rows) or "No class matches; call again without a query."

    @tool
    def run_capm(ticker: str) -> str:
        """Use ONLY when no J.P. Morgan class fits the product. Downloads Yahoo monthly prices for the ticker (saved to
        data/market/etf/<TICKER>.csv) and estimates beta, volatility and correlation with U.S. large cap
        (scripts/capm_estimate.py). The block is remembered; then call propose_product with use_capm=true."""
        t = ticker.strip().upper()
        if not re.fullmatch(r"[A-Z0-9.\-]{1,10}", t):
            return "Invalid ticker."
        try:
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "capm_estimate.py"), t], capture_output=True,
                               text=True, timeout=120, cwd=str(ROOT))
            data = json.loads(r.stdout[r.stdout.index("{"):])
        except Exception as e:  # noqa: BLE001
            return f"capm_estimate failed: {str(e)[:200]}"
        blk = data.get(t, {})
        if "error" in blk:
            return f"capm_estimate failed: {blk['error']}"
        blk.pop("expected_return_preview", None)
        ctx.capm[t] = blk
        return json.dumps(blk)

    @tool
    def propose_product(
        id: str, name: str, ticker: str, fund_name: str, category: str, vehicle: str, asset_class: str, tax_class: str,
        expense_ratio_sources: List[SourceValue],
        jpm_class: Optional[str] = None, use_capm: bool = False,
        dividend_yield_sources: Optional[List[SourceValue]] = None,
        front_load_sources: Optional[List[SourceValue]] = None,
        open_to_new_money: bool = True, single_commodity: bool = False, summary: str = "",
    ) -> str:
        """Propose ADDING a new product. Writes a pending proposal for a person to approve; never changes the catalogue.
        Requirements: check_duplicate(ticker, name) was called and found nothing; expense_ratio_sources has 3-4
        independent sources (issuer page/prospectus, SEC filing, aggregators), each a page you read, with its number
        as a decimal fraction. The tool computes the median and flags disagreement above 10 percent.
        id: short UPPERCASE unique id (for example BND). category: one of Cash, US equity, International equity,
        Sector & factor equity, Real estate, Core bonds, Credit, International bonds, Municipal bonds, Balanced,
        Gold & commodities, Alternatives, Digital assets. vehicle: ETF or Mutual fund. asset_class: equity, bond,
        balanced, gold or commodity. tax_class: equity, bond, muni, reit, collectible, sec1256, ordinary_fund, annuity.
        Give jpm_class (a key from list_asset_classes) or use_capm=true after run_capm. dividend_yield_sources only
        for equity/reit tax classes (qualified / ordinary dividend yield)."""
        t = ticker.strip().upper()
        if t not in ctx.checked:
            return "Refused: call check_duplicate(ticker, name) first."
        if ctx.checked[t]:
            return f"Refused: duplicate of {[h['id'] for h in ctx.checked[t]]}. Do not add it."
        try:
            fields: Dict[str, Dict[str, Any]] = {}
            for fname, srcs in (("expense_ratio", expense_ratio_sources), ("dividend_yield", dividend_yield_sources),
                                ("front_load", front_load_sources)):
                if srcs:
                    ents = _verify([s.model_dump() for s in srcs], ctx, fname)
                    fields[fname] = store.build_field(fname, ents)
            if "expense_ratio" not in fields:
                return "Refused: expense_ratio_sources is required."
            if use_capm:
                if t not in ctx.capm:
                    return "Refused: call run_capm(ticker) first."
                assumptions = ctx.capm[t]
            elif jpm_class:
                assumptions = {"method": "jpm", "class": jpm_class}
            else:
                return "Refused: give jpm_class or use_capm=true."
            urls = []
            for b in fields.values():
                urls += [e["url"] for e in b["entries"]]
            product = {
                "id": id.strip().upper(), "name": name.strip(), "category": category, "vehicle": vehicle,
                "representative_fund": f"{t} - {fund_name.strip()}", "asset_class": asset_class, "tax_class": tax_class,
                "exit_charge": 0.0, "open_to_new_money": open_to_new_money, "single_commodity": single_commodity,
                "source": (f"Retrieved {store.today()}. Added through the AI assistant; "
                           + "; ".join(f"{f} {b['value_rule']}" for f, b in fields.items())
                           + ". URLs: " + ", ".join(dict.fromkeys(urls)) + ". Return/volatility: "
                           + ("J.P. Morgan 2027 LTCMA class " + jpm_class if jpm_class else "CAPM from Yahoo monthly prices")
                           + ". No load assumed unless front_load is listed; commission assumed ~0."),
                "assumptions": assumptions,
            }
            prop = store.create_new_product_proposal(product, fields, ctx.conversation, summary)
        except ValueError as e:
            return f"Rejected: {e}"
        ctx.proposals.append(prop["id"])
        flags = {f: {"used": b["value_used"], "rule": b["value_rule"], "disagreement": b["disagreement"],
                     "low_confidence": b["low_confidence"]} for f, b in fields.items()}
        return json.dumps({"proposal_id": prop["id"], "status": "pending approval by a person", "fields": flags})

    @tool
    def propose_update(product_id: str, field: str, sources: List[SourceValue], summary: str = "") -> str:
        """Propose CHANGING one numeric field of an existing product (e.g. product_id 'AGG', field 'expense_ratio').
        Allowed fields: expense_ratio, dividend_yield, front_load, exit_charge, guarantee.rate, guarantee.cap,
        guarantee.payout_rate. Provide 3-4 independent sources (pages you read), values as decimal fractions. The tool
        computes the median and flags disagreement above 10 percent. Writes a pending proposal only."""
        try:
            pid = product_id.strip().upper()
            prod = next((x for x in store.all_products() if x["id"].upper() == pid), None)
            if prod is None:
                raise ValueError(f"unknown product id {product_id!r}; use search_catalogue to find the id")
            raw = [s.model_dump() for s in sources]
            _check_same_fund(prod, raw, ctx)
            ents = _verify(raw, ctx, field)
            built = store.build_field(field, ents)
            prop = store.create_update_proposal(product_id.strip().upper(), field, built, ctx.conversation, summary)
        except ValueError as e:
            return f"Rejected: {e}"
        ctx.proposals.append(prop["id"])
        return json.dumps({"proposal_id": prop["id"], "status": "pending approval by a person",
                           "old_value": prop["old_value"], "value_used": built["value_used"],
                           "rule": built["value_rule"], "disagreement": built["disagreement"],
                           "low_confidence": built["low_confidence"]})

    @tool
    def update_todos(todos: List[TodoItem]) -> str:
        """Write the plan for a multi-step task as a todo list (the user sees it live). Call it at the start of any
        task with 3 or more steps, then again each time a step starts (status in_progress, only one at a time) or
        finishes (completed). Always send the FULL list."""
        items = []
        for t in todos:
            st = t.status if t.status in ("pending", "in_progress", "completed") else "pending"
            items.append({"content": t.content.strip()[:200], "status": st})
        if not items:
            return "Rejected: send at least one todo."
        ctx.todos = items
        if ctx.emit:
            ctx.emit({"type": "todos", "todos": items})
        done = sum(1 for x in items if x["status"] == "completed")
        return f"Todo list updated: {done}/{len(items)} completed."

    @tool
    def remember(fact: str) -> str:
        """Save ONE durable fact to long-term memory (it is shown to you at the start of every future conversation).
        Use it for user preferences and lasting lessons, e.g. 'Morningstar quote pages draw the expense ratio with
        JavaScript; fetch_page cannot read it' or 'The user wants 4 sources for annuity fees'. Not for temporary notes."""
        from . import sessions
        try:
            item = sessions.remember(fact)
        except ValueError as e:
            return f"Rejected: {e}"
        if ctx.emit:
            ctx.emit({"type": "memory", "action": "added", "item": item})
        return f"Remembered as [{item['id']}]."

    @tool
    def forget(memory_id: str) -> str:
        """Delete a long-term memory by its id (shown in brackets in the memory list of your instructions)."""
        from . import sessions
        ok = sessions.forget(memory_id.strip().strip("[]"))
        if ok and ctx.emit:
            ctx.emit({"type": "memory", "action": "removed", "id": memory_id})
        return "Forgotten." if ok else f"No memory with id {memory_id!r}."

    @tool
    def catalogue_status(field: str = "expense_ratio", only_missing: bool = False, offset: int = 0,
                         limit: int = 40) -> str:
        """Overview of the whole catalogue for planning bulk work: for each product its id, ticker (representative
        fund), vehicle and how many independent sources back `field` (0 = the number has no multi-source record).
        only_missing=true lists just the products with fewer than 3 sources. Page through with offset/limit."""
        rows = []
        for p in store.all_products():
            srcs = (p.get("sources") or {}).get(field) or []
            rows.append({"id": p["id"], "ticker": store.ticker_of(p) or None, "vehicle": p.get("vehicle"),
                         "fund": str(p.get("representative_fund", ""))[:60], "value": p.get(field) if "." not in field else None,
                         "n_sources": len(srcs)})
        total = len(rows)
        if only_missing:
            rows = [r for r in rows if r["n_sources"] < 3]
        n = len(rows)
        page = rows[max(0, offset): max(0, offset) + max(1, min(limit, 80))]
        no_ticker = sum(1 for r in rows if not r["ticker"])
        return json.dumps({"field": field, "catalogue_products": total, "matching": n,
                           "matching_without_ticker": no_ticker, "offset": offset, "returned": len(page),
                           "products": page}, ensure_ascii=False)

    @tool
    def bulk_update(field: str = "expense_ratio", product_ids: Optional[List[str]] = None, only_missing: bool = True,
                    limit: int = 10) -> str:
        """Update one numeric field for MANY products, one product at a time. Use this for any request about all /
        many products. For each product a focused sub-agent (same tools, fresh context) finds 3-4 independent sources
        for that product's own ticker and calls propose_update; you get back a table of results. product_ids: the
        products to do (default: every product with a ticker); only_missing: skip products that already have 3+
        sources for the field; limit: at most this many products per call (max 25) - call again for the next batch.
        Products without a ticker (annuities, CDs, savings) are skipped and listed."""
        from . import graph
        if ctx.depth > 0:
            return "Refused: bulk_update cannot be called from a sub-agent."
        if field not in store.NUMERIC_FIELDS:
            return f"Rejected: field must be one of {sorted(store.NUMERIC_FIELDS)}"
        prods = store.all_products()
        if product_ids:
            want = [x.strip().upper() for x in product_ids]
            byid = {p["id"].upper(): p for p in prods}
            unknown = [x for x in want if x not in byid]
            prods = [byid[x] for x in want if x in byid]
        else:
            unknown = []
        todo, skipped = [], []
        waiting = {(x.get("product_id"), x.get("field")) for x in store.list_proposals() if x.get("kind") == "update"}
        for p in prods:
            tk = store.ticker_of(p)
            n = len((p.get("sources") or {}).get(field) or [])
            if (p["id"], field) in waiting:
                skipped.append(f"{p['id']} (a proposal is already waiting for approval)")
            elif not tk:
                skipped.append(f"{p['id']} (no ticker: {str(p.get('representative_fund', ''))[:50]})")
            elif only_missing and n >= 3:
                skipped.append(f"{p['id']} (already {n} sources)")
            else:
                todo.append(p)
        remaining = max(0, len(todo) - max(1, min(limit, 25)))
        todo = todo[:max(1, min(limit, 25))]
        rows = []
        ctx.todos = [{"content": f"{field} of {p['id']} ({store.ticker_of(p)})", "status": "pending"} for p in todo]
        if ctx.emit:
            ctx.emit({"type": "todos", "todos": ctx.todos})
        for i, p in enumerate(todo):
            if ctx.stop is not None and ctx.stop.is_set():
                rows.append({"id": p["id"], "result": "not started (stopped by the user)"})
                continue
            ctx.todos[i]["status"] = "in_progress"
            if ctx.emit:
                ctx.emit({"type": "todos", "todos": ctx.todos})
            res = graph.run_subagent(ctx, p, field)
            rows.append({"id": p["id"], "ticker": store.ticker_of(p), **res})
            ctx.todos[i]["status"] = "completed"
            if ctx.emit:
                ctx.emit({"type": "todos", "todos": ctx.todos})
        ctx.proposals.extend(pid for r in rows for pid in r.get("proposals", []))
        return json.dumps({"field": field, "done": rows, "skipped": skipped, "unknown_ids": unknown,
                           "remaining_after_this_batch": remaining,
                           "next": "call bulk_update again for the next batch" if remaining else "all done"},
                          ensure_ascii=False)

    tools = [update_todos, search_catalogue, get_product, catalogue_status, web_search, fetch_page, fund_metrics,
             check_duplicate, list_asset_classes, run_capm, propose_product, propose_update, remember, forget]
    return tools + ([bulk_update] if ctx.depth == 0 else [])
