export type AccountId = "taxable" | "trad_401k" | "trad_ira" | "roth";
export type TaxClass = "equity" | "bond" | "collectible" | "sec1256" | "ordinary_fund" | "annuity" | "muni" | "reit";
export type AssetClass = "equity" | "bond" | "balanced" | "gold" | "commodity";

export interface Product {
  id: string;
  name: string;
  expected_return: number;
  volatility: number;
  expense_ratio: number;
  exit_charge: number;
  asset_class?: AssetClass;
  tax_class?: TaxClass;
  corr_equity?: number;
  open_to_new_money?: boolean;
  single_commodity?: boolean;
  dividend_yield?: number;
  source?: string;
  front_load?: number;
  category?: string;
  vehicle?: string;
  representative_fund?: string;
  assumptions?: ProductAssumptions;
  surrender_schedule?: number[];
  guarantee?: Record<string, unknown>;
}

export type AssumptionMethod = "jpm" | "provider" | "contractual" | "capm";

export interface ProductAssumptions {
  method: AssumptionMethod;
  provider?: string;
  document?: string;
  url?: string;
  as_of?: string;
  horizon?: string;
  compound?: number;
  arithmetic?: number;
  rate?: number;
  volatility?: number;
  beta?: number;
  proxy_ticker?: string;
  history_file?: string;
  window?: string;
  corr_us_large_cap?: number;
  correlation_proxy?: string;
  blend?: Record<string, number>;
  class?: string;
  note?: string;
  [k: string]: unknown;
}

export interface Holding {
  product_id: string;
  value: number;
  cost_basis: number;
  account: AccountId;
}

export interface DBPension {
  annual_benefit: number;
  start_age: number;
  lump_sum: number;
  cola: boolean;
}

export interface Persona {
  name: string;
  age: number;
  retirement_age: number;
  horizon_age: number;
  annual_spending_real: number;
  inflation: number;
  filing_status: "single" | "married_joint";
  state: string;
  state_tax_rate: number;
  annual_income: number;
  annual_401k_contribution: number;
  employer_match: number;
  social_security_fra_benefit: number;
  ss_claim_age: number;
  ss_couple_strategy?: "optimise" | "same_age" | "higher_earner_delays";
  consider_annuity?: boolean;
  db_pension: DBPension | null;
  heir_tax_rate: number;
  risk_answers?: number[] | null;
  max_volatility: number;
  min_volatility?: number;
  equity_min?: number;
  equity_max?: number;
  min_success_probability: number;
  max_commodity_weight: number;
  max_gold_weight: number;
  max_single_commodity_weight: number;
  current_portfolio: Holding[];
}

export interface StateRow {
  code: string;
  name: string;
  income_tax: boolean;
  ss: string;
  pension: { type: string; amount?: number | string | Record<string, number>; min_age?: number };
  ira: { type: string; amount?: number | string | Record<string, number>; min_age?: number };
  early_extra: number;
  ltcg_factor: number;
  note: string;
}

export interface Inputs {
  persona: Persona;
  products: Product[];
  correlations: [string, string, number][];
}

export interface MarketProduct {
  product_id: string;
  asset_class?: string;
  method?: AssumptionMethod;
  basis?: string;
  expected_return: number;
  volatility: number;
  corr_equity: number;
}

export interface MarketSummary {
  source: { name: string; url: string; table: string; as_of: string; horizon: string; [k: string]: unknown };
  inflation: Record<string, unknown>;
  products: MarketProduct[];
  unmapped: string[];
  methods?: Partial<Record<AssumptionMethod, number>>;
  files?: { file: string; group?: string; count?: number }[];
  history_check?: unknown;
}

export interface RiskProfileDef {
  level: number;
  name: string;
  volatility_band: [number, number];
  equity_range: [number, number];
  caps: { commodity: number; gold: number; single_commodity: number };
}

export interface RiskInfo {
  questions: { id: string; text: string; options: string[] }[];
  profiles: RiskProfileDef[];
}

export interface Policy {
  core: { ids: string[]; max_weight: number; min_total: number; [k: string]: unknown };
  satellite_max_weight: number;
  satellite_total_max: number;
  min_position: number;
  category_caps: Record<string, number>;
  category_min_risk_level: Record<string, number>;
  excluded_categories: { list: string[]; [k: string]: unknown };
  international_share_of_equity: { min: number; max: number; [k: string]: unknown };
  municipal_bonds_min_taxable_share: { value: number; [k: string]: unknown };
  [k: `_${string}`]: unknown;
}

/** What is sent to the API: a policy, or {enabled:false} to switch it off. */
export type PolicyPayload = Policy | { enabled: false };

export interface PolicyTrace {
  applied: string[];
  relaxed: string | null;
  active: boolean;
  settings: Record<string, unknown> | null;
}

export interface PersonaInfo {
  id: string;
  name: string;
  age?: number;
  state?: string;
  note?: string;
  has_proposal?: boolean;
}

export interface Defaults extends Inputs {
  personas?: PersonaInfo[];
  persona_id?: string;
  policy: Policy;
  states: StateRow[];
  market: MarketSummary;
  risk: RiskInfo;
}

export interface RunOpts {
  mix_method: "frontier" | "grid";
  n_mixes: number;
  step: number;
  scenario?: "base" | "stochastic_cma";
  /** Step 3 settings (src/candidates.STEP3_DEFAULTS): resample draws, transition budgets, stability test. */
  step3?: { resample?: number; stability?: boolean; transition_budgets?: number[] };
}

export interface RiskProfileTrace extends Omit<RiskProfileDef, "level"> {
  source: "questionnaire" | "advisor";
  tolerance: number | null;
  capacity: number | null;
  level: number | null;
  reasons: string[];
}

export interface RiskLimits {
  max_volatility: number;
  min_volatility: number | null;
  equity_min: number | null;
  equity_max: number | null;
  max_commodity_weight: number;
  max_gold_weight: number;
  max_single_commodity_weight: number;
  min_success_probability: number;
}

export interface RiskProfileResult {
  profile: RiskProfileTrace;
  limits: RiskLimits;
}

export interface PolicyDef {
  ss_claim_age: number;
  db_election: "annuity" | "lump_sum";
  roth_conversion_bracket: number | null;
  text: string[];
}

export interface CandidateDef {
  id: string;
  label: string;
  weights: Record<string, number>;
  is_ci: boolean;
  mix_id: string;
  policy: PolicyDef;
}

export interface MixDef {
  id: string;
  label: string;
  is_ci: boolean;
  weights: Record<string, number>;
  point: { volatility: number; expected_return: number; [k: string]: unknown } | null;
}

export interface SwitchRow {
  account: AccountId;
  product_id: string;
  current_value: number;
  target_value_before_costs: number;
  sold: number;
  bought: number;
  gain_fraction: number;
  tax_rate: number;
  tax: number;
  exit: number;
}

export type BandKey = "p10" | "p25" | "p50" | "p75" | "p90";

export interface EngineOut {
  switch: { tax: number; exit: number; total: number; by_product: SwitchRow[]; accounts_after: Record<AccountId, number> };
  start_value: number;
  expected_net_return: number;
  /** compound yearly return across the simulated futures, after fees, before tax (runs from Dec 2026 on) */
  annualised_return?: { median: number; p10: number; p90: number; mean: number; years: number };
  volatility: number;
  success_probability: number;
  median_at: Record<string, number>;
  p10_at: Record<string, number>;
  bands: Record<BandKey, number[]>;
  depleted_share: number[];
  sample_paths: number[][];
  lifetime_tax: number;
  penalties: number;
  tax_by_age: number[];
  rmd_by_age: number[];
  conversion_by_age: number[];
  pension_by_age: number[];
  ss_by_age: number[];
  contrib_by_age: number[];
  accounts_median: Record<AccountId, number[]>;
  conversions_total: number;
  ss_annual: number;
  success_ci: [number, number];
  irmaa_by_age: number[];
  irmaa_total: number;
  rebalance_gains: number;
  fee_rate: number;
  exposures: { equity: number; commodity: number; gold: number; single_commodity: number };
}

export type RuleId = "volatility" | "success" | "equity" | "commodity" | "gold" | "single_commodity";

export interface RuleCheck {
  rule: RuleId;
  value: number;
  threshold: number | [number, number];
  pass: boolean;
}

export interface Check {
  feasible: boolean;
  rank: number | null;
  breakeven_age: number | null;
  reasons: string[];
  warnings: string[];
  rules: RuleCheck[];
  objective: number | null;
  gap_se: number | null;
  tied_with_best: boolean;
}

export interface AdvisorNote {
  title: string;
  text: string;
  source: string;
}

export interface Trace {
  meta: {
    n_paths: number;
    seed: number;
    years: number;
    ages: number[];
    units: string;
    product_order: string[];
    accounts: { id: AccountId; label: string }[];
    rmd_start_age: number;
  };
  inputs: {
    persona: Persona;
    products: Product[];
    total_value: number;
    current_weights: Record<string, number>;
    account_totals: Record<AccountId, number>;
    state: { code: string; name: string; income_tax: boolean; note: string };
    tax_rules: {
      brackets: { up_to: number | null; rate: number }[];
      standard_deduction: number;
      ltcg_thresholds: [number, number];
      [k: string]: unknown;
    };
    client_rates: { ordinary: number; ltcg: number; niit: number; state: number; state_ltcg: number };
    deferral_limit_now: number;
    risk_profile: RiskProfileTrace;
    market: MarketSummary;
    guidelines: { equity: [number, number]; commodity: [number, number] };
    correlation: { order: string[]; matrix: number[][] };
  };
  assumptions: string[];
  optimizer: {
    method: "frontier" | "grid";
    step: number | null;
    sleeves: { gold: number; broad: number; single: number }[];
    frontier: {
      policy?: PolicyTrace;
      vol_min: number;
      vol_max: number;
      band: [number, number];
      curve: { volatility: number; expected_return: number }[];
      points: { target_volatility: number; volatility: number; expected_return: number }[];
    } | null;
    mixes: MixDef[];
    policy_levers: { ss_claim_ages: number[]; db_elections: string[]; roth_conversion_brackets: (number | null)[] };
    n_policies: number;
    candidates: CandidateDef[];
  };
  engine: Record<string, EngineOut>;
  evaluator: {
    rules: { rule: RuleId; label: string; op: string; threshold: number | [number, number] }[];
    objective: string;
    metric: "ce_spending" | "p10_wealth" | "success";
    n_tied: number;
    tie_rule: { bootstrap: number; band: number; z?: number; quantile: number; tie_test?: string; tie_break?: string; objective?: string; crra?: number; success_tolerance?: number };
    fallback: boolean;
    checks: Record<string, Check>;
    ranking: string[];
  };
  recommendation: {
    best_id: string;
    ci_id: string;
    keep_current: boolean;
    actions: string[];
    explanation: string[];
    could_change: string[];
    advisor_notes: AdvisorNote[];
    suitability: string[];
    stress: StressTest | null;
  };
}

export interface StressTest {
  scenario: { id: string; name: string; years: string[]; returns: Record<string, number[]>; sources: Record<string, string> };
  verified: boolean;
  start_age: number;
  plans: Record<string, { success_probability: number; success_ci: [number, number]; median: number; p10: number }>;
}

export const ACCOUNT_LABEL: Record<AccountId, string> = {
  taxable: "Taxable",
  trad_401k: "401(k)",
  trad_ira: "Traditional IRA",
  roth: "Roth",
};

export const TAX_CLASS_LABEL: Record<TaxClass, string> = {
  equity: "Equity (LTCG)",
  bond: "Bond (ordinary yearly)",
  collectible: "Collectible (≤28%)",
  sec1256: "§1256 60/40 yearly",
  ordinary_fund: "1940-Act (ordinary yearly)",
  annuity: "Annuity (ordinary)",
  muni: "Municipal (tax-exempt interest)",
  reit: "REIT (ordinary dividends, 20% deductible)",
};
