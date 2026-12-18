// Types for the asset-location mapper (src/location.py) and the step-3 candidates table (src/candidates.py).

export type LocAccount = "taxable" | "trad_401k" | "trad_ira" | "roth";

export interface LocationResult {
  accounts: Record<
    LocAccount,
    {
      balance: number;
      movable: number;
      locked: Record<string, number>;
      holdings: Record<string, number>;
      weights: Record<string, number>;
    }
  >;
  household: Record<string, number>;
  target: Record<string, number>;
  max_deviation: number;
  within_tolerance: boolean;
  movable_total: number;
  locked_total: number;
  tags: Record<string, { tag: string; drag: number; why: string }>;
  muni_test: {
    present: boolean;
    federal_bracket?: number;
    reference_bond?: string | null;
    better?: boolean;
    funds?: { id: string; after_fee_return: number; tax_equivalent: number; taxable_bond: number; better: boolean }[];
  };
  steps: { step: string; product: string; account: string; amount: number }[];
  notes: string[];
}

export interface CandidateRow {
  id: string;
  type: "CI" | "PI" | "frontier" | "transition" | "house" | "grid";
  label?: string;
  weights: Record<string, number>;
  expected_return: number | null;
  volatility: number | null;
  level?: number;
  note?: string;
  skipped?: boolean;
  duplicate_of?: string;
  target_volatility?: number;
}

/** The parts of trace.optimizer added for step 3 and asset location (read with a narrow cast). */
export interface OptimizerExtras {
  candidates_table?: CandidateRow[];
  location?: Record<string, LocationResult>;
  mixes: { id: string; candidate_id?: string; name?: string; type?: string; is_ci: boolean }[];
}
