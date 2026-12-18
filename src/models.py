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
#   muni          municipal bond fund: interest exempt from federal income tax; gains on sale long-term
#   reit          REIT fund: dividends are ordinary income, 20% of them deductible (IRC 199A); gains long-term
TAX_CLASSES = ("equity", "bond", "collectible", "sec1256", "ordinary_fund", "annuity", "muni", "reit")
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
    dividend_yield: float = 0.0  # equity: qualified dividend yield; reit: ordinary dividend yield (taxable accounts)
    front_load: float = 0.0  # sales charge on money put in (load mutual funds), fraction of amount bought
    source: str = ""
    category: str = ""  # display group, e.g. "US equity", "Core bonds"
    vehicle: str = ""  # ETF, Mutual fund, Variable annuity, Commodity pool
    representative_fund: str = ""
    tax_efficiency: str = ""  # optional registry tag overriding the derived one: efficient | neutral | inefficient | tax_exempt
    surrender_schedule: Optional[List[float]] = None  # surrender charge / CDSC by contract year (index 0 = year 1)
    guarantee: Optional[Dict[str, Any]] = None  # contractual terms (rates, caps, payout) for annuities and deposits
    spread: Optional[float] = None  # half bid-ask spread paid on each trade (None = default by vehicle)
    # Inflation (src/cma.py, from the J.P. Morgan matrix): correlation of the product's return shock with the
    # inflation shock, and pass-through of realised inflation (deviation from its mean) into the nominal return,
    # this year's (TIPS principal indexation) and last year's (cash yields reset)
    corr_inflation: float = 0.0
    inflation_beta: float = 0.0
    inflation_beta_lag: float = 0.0

    @property
    def is_commodity(self) -> bool:
        return self.asset_class in ("gold", "commodity")


@dataclass
class Holding:
    product_id: str
    value: float
    cost_basis: float = 0.0  # only matters in the taxable account
    account: str = "taxable"
    locked: bool = False  # cannot be moved or sold (e.g. an annuitised contract, a fund with a lock-up)
    lots: Optional[List[Dict[str, Any]]] = None  # tax lots: [{"value", "basis", "acquired": "YYYY-MM-DD"}]
    contract_year: Optional[int] = None  # year of the holding's surrender / CDSC schedule (1 = first year)


@dataclass
class DBPension:
    annual_benefit: float  # nominal $/yr once payments start (single-life annuity on the client's life)
    start_age: int
    lump_sum: float = 0.0  # nominal lump-sum offer at start age (0 = none)
    cola: bool = False  # True: benefit keeps pace with inflation
    # joint-and-survivor annuities (paid while the client lives; the spouse keeps 50% / 100% after the client's
    # death). Quoted amounts from the plan; None = derived by actuarial equivalence (src/pension.py).
    joint_50_benefit: Optional[float] = None
    joint_100_benefit: Optional[float] = None


@dataclass
class Spouse:
    age: int
    social_security_fra_benefit: float = 0.0  # own record, annual, today's dollars, at full retirement age 67
    ss_claim_age: int = 67
    sex: str = "unisex"  # "male" | "female" | "unisex" (life-table average; used when not stated)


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
    # Risk profile (src/risk.py). With answers, the limits above are set from the profile.
    risk_answers: Optional[List[int]] = None  # 5 answers, each 1-5
    risk_level: Optional[int] = None  # 1-5, set from the risk profile (used by the investment policy)
    proposed_portfolio: Optional[Dict[str, float]] = None  # optional PI: product id -> weight (sums to 1)
    # more client proposals to compare (the brief: "one or more PI options"): [{"label": str, "weights": {id: w}}]
    additional_proposals: Optional[List[Dict[str, Any]]] = None
    spending_rule: str = "fixed_real"  # "fixed_real" or "guardrails" (src/withdrawals.py)
    guardrails: Optional[Dict[str, float]] = None  # upper, lower, adjust, floor, ceiling (fractions)
    withdrawal_strategy: str = "taxable_first"  # the client's current withdrawal order (the base policy)
    withdrawal_options: Optional[List[str]] = None  # strategies to test; None = every one that applies
    evaluation_age: int = 90  # the evaluator judges "money lasts" and wealth at this age (capped at horizon_age)
    min_volatility: float = 0.0  # bottom of the profile's volatility band (where candidate mixes start)
    equity_min: float = 0.0  # equity share range allowed by the profile (hard limit)
    equity_max: float = 1.0
    # Couple: the spouse, the client's sex for the life table, and the survivor's spending after the first death
    sex: str = "unisex"
    spouse: Optional[Spouse] = None
    survivor_spending_share: float = 0.71  # OECD square-root equivalence scale: one person needs 1/sqrt(2) of a couple
    # couple's Social Security rule (src/social_security.claiming_options): "optimise" | "same_age" |
    # "higher_earner_delays" - an advisor/client preference, not a forecast
    ss_couple_strategy: str = "optimise"
    # lifetime income annuity (src/annuity.py): tested only when the client asks for it. Benchmark (v12, 89 published
    # cases): picked by default, it matched the planners' annuity advice in 1 of 12 cases and was added in 26 where
    # they did not suggest one, so it is the client's choice, not the engine's default
    consider_annuity: bool = False
    model_mortality: bool = True  # with a spouse: draw the first death on each path (the survivor lives to horizon)
    conversion_irmaa_cap: bool = True  # from 63, Roth conversions stop below the first IRMAA threshold
    pre_medicare_coverage: str = "aca"  # retired before 65: "aca" (Marketplace, src/aca.py) or "none" (not modelled)
    aca_benchmark_annual: Optional[float] = None  # the household's own benchmark-premium quote ($/yr, today's $)
    conversion_aca_cap: bool = True  # on the Marketplace, Roth conversions stop below the 400%-of-poverty cliff
    # Step 6: the market model and costs the simulation applies (src/engine.py, market_shocks)
    advisory_fee: float = 0.0  # annual advisory fee on invested assets (fraction); 0 until the firm's rate is set
    inflation_model: str = "stochastic"  # "stochastic" (AR(1), correlated with returns) or "fixed" (persona.inflation)
    return_distribution: str = "normal"  # "normal" or "student_t" (fat tails, crashes hit every asset together)
    t_df: float = 5.0  # degrees of freedom for student_t
    antithetic: bool = True  # pair every simulated future with its mirror image (less Monte Carlo noise)
    # firm-wide defaults (docs/decision_register.json): BLS 65+ budget share, CMS health spending vs GDP projections
    healthcare_share: float = 0.122  # share of retirement spending that is health care (grows faster than CPI)
    healthcare_excess_inflation: float = 0.015  # health-care cost growth above CPI, per year
    ltc: Optional[Dict[str, float]] = None  # long-term care event: {"annual_cost", "years", "probability", "start_age"}
    # From the team's earlier engine (personas in data/personas/)
    vpw_real_rate: float = 0.03  # real rate for spending_rule "variable_percentage"
    advisory_fee_current: Optional[float] = None  # fee on TODAY's plan; None = the same as advisory_fee
    proposed_account_weights: Optional[Dict[str, Dict[str, float]]] = None  # a PI given per account
    liquidity_need_months: float = 6.0  # months of spending kept outside retirement accounts (advisor note)
    risk_tolerance: Optional[str] = None  # conservative / moderate / aggressive (sets risk aversion if given)
    crra_gamma: Optional[float] = None  # risk aversion for certainty-equivalent spending; None = from the profile
    notes: Optional[List[str]] = None  # the persona's stated assumptions
    # Social Security trust fund: None = scheduled benefits (SSA's convention); e.g. {"year": 2034, "payable": 0.81}
    # = only that share of every benefit is paid from that year (2025 Trustees Report, OASDI combined funds)
    ss_payable: Optional[Dict[str, float]] = None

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
    withdrawal: str = "taxable_first"  # retirement withdrawal strategy (src/withdrawals.py)
    spouse_ss_claim_age: Optional[int] = None  # the spouse's claiming age (None: the spouse's own default)
    annuity_share: float = 0.0  # share of savings moved from IRA/401(k) into a lifetime income annuity (src/annuity.py)

    def describe(self) -> List[str]:
        out = [f"Claim Social Security at {self.ss_claim_age}"]
        if self.spouse_ss_claim_age:
            out[0] += f"; spouse claims at {self.spouse_ss_claim_age}"
        if self.db_election == "lump_sum":
            out.append("Take DB lump sum, roll to IRA")
        elif self.db_election in ("joint_50", "joint_100"):
            out.append(f"Pension as a joint-and-{'50' if self.db_election == 'joint_50' else '100'}% survivor annuity")
        if self.roth_conversion_bracket:
            out.append(f"Roth conversions to top of {self.roth_conversion_bracket:.0%} bracket")
        if self.withdrawal != "taxable_first":
            from withdrawals import describe
            out.append(f"Withdrawals: {describe(self.withdrawal)}")
        if self.annuity_share:
            out.append(f"Buy a lifetime income annuity with {self.annuity_share:.0%} of savings (from the IRA/401(k)) "
                       f"at retirement")
        return out


@dataclass
class Candidate:
    """A proposed plan (PI): target allocation plus policy. Weights sum to 1."""
    label: str
    weights: Dict[str, float]
    policy: Policy
    is_ci: bool = False  # keep current holdings exactly (per-account mixes)
    mix: str = ""  # label of the mix this plan uses ("Current (CI)" for the client's holdings)
    # per-account target weights from asset location (src/location.account_targets); None = the household mix in
    # every account (the engine's former convention, kept for callers that do not supply location)
    account_weights: Optional[Dict[str, Dict[str, float]]] = None
    # glide path: the mix moves linearly from `weights` to glide["end_weights"] over glide["years"] years, then
    # stays; glide["end_account_weights"] is the end mix per account (asset location). None = a fixed mix.
    glide: Optional[Dict[str, Any]] = None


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
    breakeven_age: Optional[int] = None  # age from which the paired median stays ahead of the CI (evaluator)


@dataclass
class Ranked:
    result: EngineResult
    feasible: bool
    reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    rank: Optional[int] = None
    objective: float = 0.0  # value of the ranking metric (see evaluator.py)
    gap_se: float = 0.0  # Monte Carlo standard error of (best - this plan) on that metric
    tied_with_best: bool = False  # statistically indistinguishable from the best plan


def product_from_dict(d: Dict[str, Any]) -> Product:
    allowed = Product.__dataclass_fields__
    return Product(**{k: v for k, v in d.items() if k in allowed})


def persona_from_dict(d: Dict[str, Any]) -> Persona:
    d = {k: v for k, v in d.items() if not k.startswith("_") and k in Persona.__dataclass_fields__}
    d["current_portfolio"] = [Holding(**h) for h in d["current_portfolio"]]
    db = d.get("db_pension")
    d["db_pension"] = DBPension(**db) if db and db.get("annual_benefit", 0) > 0 else None
    sp = d.get("spouse")
    d["spouse"] = Spouse(**{k: v for k, v in sp.items() if k in Spouse.__dataclass_fields__}) if sp else None
    return Persona(**d)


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
