"""Data shapes passed between pipeline stages."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

ACCOUNTS = ("taxable", "trad_401k", "trad_ira", "roth")
ACCOUNT_LABELS = {"taxable": "Taxable", "trad_401k": "401(k)", "trad_ira": "Traditional IRA", "roth": "Roth"}

# How a product is taxed when held in a taxable account (commodities playbook, "Taxation"):
#   equity        qualified dividends + long-term gains on sale
#   bond          interest taxed as ordinary income every year
#   collectible   physically backed metal ETF: no annual tax; gain taxed up to 28% on sale
#   sec1256       futures / K-1 commodity pool: marked to market yearly, 60% long-term / 40% short-term
#   ordinary_fund 1940-Act "no K-1" commodity fund: gains paid out as ordinary dividends yearly
#   annuity       deferred annuity: gain taxed as ordinary income on surrender
TAX_CLASSES = ("equity", "bond", "collectible", "sec1256", "ordinary_fund", "annuity")
ASSET_CLASSES = ("equity", "bond", "balanced", "gold", "commodity")


@dataclass
class Product:
    id: str
    name: str
    expected_return: float  # gross annual nominal, before fees
    volatility: float  # annual std dev
    expense_ratio: float  # annual fee, fraction of value
    exit_charge: float  # one-time, fraction of amount sold (e.g. annuity surrender charge)
    asset_class: str = "equity"
    tax_class: str = "equity"
    corr_equity: float = 1.0  # correlation with US equities (one-factor model)
    open_to_new_money: bool = True  # False: can only be held or sold (e.g. legacy annuity)
    single_commodity: bool = False  # counts toward the single-commodity cap
    dividend_yield: float = 0.0  # equity: qualified dividend yield, taxed yearly in taxable accounts
    source: str = ""

    @property
    def is_commodity(self) -> bool:
        return self.asset_class in ("gold", "commodity")


@dataclass
class Holding:
    product_id: str
    value: float
    cost_basis: float = 0.0  # only matters in the taxable account
    account: str = "taxable"


@dataclass
class DBPension:
    annual_benefit: float  # nominal $/yr once payments start
    start_age: int
    lump_sum: float = 0.0  # nominal lump-sum offer at start age (0 = none)
    cola: bool = False  # True: benefit keeps pace with inflation


@dataclass
class Persona:
    name: str
    age: int
    retirement_age: int
    horizon_age: int
    annual_spending_real: float  # today's dollars, from retirement on (after-tax need)
    inflation: float
    max_volatility: float  # hard limit
    min_success_probability: float  # P(spending met every year to horizon), hard limit
    current_portfolio: List[Holding]
    filing_status: str = "married_joint"
    state: str = "TX"
    state_tax_rate: float = 0.0  # flat effective state rate on taxable income
    annual_income: float = 0.0  # pre-retirement wages, today's dollars
    annual_401k_contribution: float = 0.0  # employee deferral wanted, capped at the legal limit by age
    employer_match: float = 0.0  # $/yr into the 401(k)
    social_security_fra_benefit: float = 0.0  # annual, today's dollars, at full retirement age 67
    ss_claim_age: int = 67
    db_pension: Optional[DBPension] = None
    heir_tax_rate: float = 0.22  # tax heirs pay on inherited pre-tax balances (for after-tax wealth)
    max_commodity_weight: float = 0.10
    max_gold_weight: float = 0.05
    max_single_commodity_weight: float = 0.03

    @property
    def total_value(self) -> float:
        return sum(h.value for h in self.current_portfolio)

    def current_weights(self) -> Dict[str, float]:
        t = self.total_value or 1.0
        out: Dict[str, float] = {}
        for h in self.current_portfolio:
            out[h.product_id] = out.get(h.product_id, 0.0) + h.value / t
        return out

    def account_totals(self) -> Dict[str, float]:
        out = {a: 0.0 for a in ACCOUNTS}
        for h in self.current_portfolio:
            out[h.account] += h.value
        return out

    def account_mix(self, account: str) -> Dict[str, float]:
        hs = [h for h in self.current_portfolio if h.account == account]
        t = sum(h.value for h in hs)
        out: Dict[str, float] = {}
        for h in hs:
            out[h.product_id] = out.get(h.product_id, 0.0) + (h.value / t if t else 0.0)
        return out


@dataclass
class Policy:
    """Decisions besides the allocation (pension playbook levers)."""
    ss_claim_age: int
    db_election: str = "annuity"  # "annuity" | "lump_sum" (rolled to IRA)
    roth_conversion_bracket: Optional[float] = None  # fill taxable income up to top of this bracket, e.g. 0.22
    roth_convert_now_fraction: float = 0.0  # convert this share of the Traditional IRA to Roth in year 1

    def describe(self) -> List[str]:
        out = [f"Claim Social Security at {self.ss_claim_age}"]
        if self.roth_convert_now_fraction:
            out.append(f"Convert {self.roth_convert_now_fraction:.0%} of the Traditional IRA to Roth now")
        if self.db_election == "lump_sum":
            out.append("Take DB lump sum, roll to IRA")
        if self.roth_conversion_bracket:
            out.append(f"Roth conversions to top of {self.roth_conversion_bracket:.0%} bracket")
        return out


@dataclass
class Candidate:
    """A proposed plan (PI): target allocation plus policy. Weights sum to 1."""
    label: str
    weights: Dict[str, float]
    policy: Policy
    is_ci: bool = False  # keep current holdings exactly (per-account mixes)
    stage: str = "A"  # "A" allocation search, "B" policy search
    parent: Optional[str] = None  # stage-B variants: label of the allocation they refine
    # Optional per-account target mixes (partial switches). Accounts not listed keep the current holdings.
    account_weights: Optional[Dict[str, Dict[str, float]]] = None
    # Optional annual advisory fee per account (fraction of the account), e.g. an advisory-program wrap fee.
    advisory_fees: Optional[Dict[str, float]] = None


@dataclass
class EngineResult:
    candidate: Candidate
    switching_cost: float
    tax_cost: float
    exit_cost: float
    portfolio_volatility: float
    median_wealth_real: Dict[int, float]  # age -> median after-tax wealth, today's dollars
    p10_wealth_real: Dict[int, float]
    success_probability: float  # share of paths where spending is met every year to horizon
    lifetime_tax_median: float = 0.0
    penalties_mean: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)
    breakeven_age: Optional[int] = None  # first age median beats CI (set by evaluator)


@dataclass
class Ranked:
    result: EngineResult
    feasible: bool
    reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    rank: Optional[int] = None


def product_from_dict(d: Dict[str, Any]) -> Product:
    allowed = Product.__dataclass_fields__
    return Product(**{k: v for k, v in d.items() if k in allowed})


def persona_from_dict(d: Dict[str, Any]) -> Persona:
    raw = d
    d = {k: v for k, v in d.items() if not k.startswith("_") and k in Persona.__dataclass_fields__}
    d["current_portfolio"] = [Holding(**{k: v for k, v in h.items() if k in Holding.__dataclass_fields__})
                              for h in d["current_portfolio"]]
    db = d.get("db_pension")
    d["db_pension"] = DBPension(**db) if db and db.get("annual_benefit", 0) > 0 else None
    p = Persona(**d)
    # Opt-in settings for the new maths (withdrawal rule, CRRA gamma, contracts, proposed PI, ...).
    # Kept off the dataclass so asdict(persona) - and the golden baseline - is unchanged.
    p.options = dict(raw.get("options") or {})
    p.holding_details = [dict(h) for h in raw.get("current_portfolio", [])]
    return p


def persona_options(p: Persona) -> Dict[str, Any]:
    return getattr(p, "options", {}) or {}


def load_products(path: str) -> Dict[str, Product]:
    with open(path) as f:
        raw = json.load(f)["products"]
    return {p["id"]: product_from_dict(p) for p in raw}


def load_correlations(path: str) -> List[List[Any]]:
    with open(path) as f:
        return json.load(f).get("correlation_overrides", [])


def load_persona(path: str) -> Persona:
    with open(path) as f:
        return persona_from_dict(json.load(f))
