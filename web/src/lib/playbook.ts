// Small copies of playbook tables used for hints on the inputs screen (the engine has the full rules).

const EQUITY: [number, number, number, number][] = [
  [0, 29, 0.85, 0.95], [30, 39, 0.85, 0.9], [40, 49, 0.75, 0.85], [50, 59, 0.6, 0.75],
  [60, 64, 0.45, 0.6], [65, 72, 0.4, 0.55], [73, 200, 0.3, 0.5],
];
const COMMODITY: [number, number, number, number][] = [
  [0, 29, 0.03, 0.1], [30, 49, 0.05, 0.1], [50, 59, 0.05, 0.08], [60, 70, 0.03, 0.07], [71, 200, 0.02, 0.05],
];

const pick = (t: [number, number, number, number][], age: number): [number, number] => {
  const r = t.find(([lo, hi]) => age >= lo && age <= hi) ?? t[t.length - 1];
  return [r[2], r[3]];
};

export const equityGuideline = (age: number) => pick(EQUITY, age);
export const commodityGuideline = (age: number) => pick(COMMODITY, age);

export const deferralLimit = (age: number) => (age >= 60 && age <= 63 ? 24500 + 11250 : age >= 50 ? 24500 + 8000 : 24500);

export const rmdStartAge = (age: number) => (2026 - age >= 1960 ? 75 : 73);

export const SS_FACTOR: Record<number, number> = { 62: 0.7, 63: 0.75, 64: 0.8, 65: 0.8667, 66: 0.9333, 67: 1, 68: 1.08, 69: 1.16, 70: 1.24 };
