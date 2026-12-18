import type { EngineOut } from "./types";

/** A plan's return a year: the compound (annualised) return in the typical simulated future, after fund and advisory
 *  fees and before tax, with its 10th–90th percentile range. Runs made before it was computed only have the average
 *  yearly return, which is higher than the compound one, so the label says which it is. */
export function annualReturn(e: Pick<EngineOut, "expected_net_return" | "annualised_return">): {
  value: number;
  compound: boolean;
  p10?: number;
  p90?: number;
  mean: number;
} {
  const a = e.annualised_return;
  return a ? { value: a.median, compound: true, p10: a.p10, p90: a.p90, mean: a.mean } : { value: e.expected_net_return, compound: false, mean: e.expected_net_return };
}
