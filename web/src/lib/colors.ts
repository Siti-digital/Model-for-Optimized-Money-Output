// Chart and series colours. Recharts needs real colour values, so these follow the active theme
// (set from App via setChartTheme). Reading C.x during render always gives the current theme's value.

export type Theme = "light" | "dark";

const PALETTES = {
  light: {
    eq: "#5847d8", bd: "#0a7a6d", ci: "#b26a00", best: "#0b7a4b", bad: "#c42f48",
    muted: "#5f6779", grid: "rgba(27,34,48,0.08)", axis: "#5f6779", strong: "#111520", soft: "#3f9f86",
    surface: "#ffffff", label: "#3d4453",
    ss: "#2563eb", pension: "#0a7a6d", rmd: "#9333ea", conv: "#a16207",
    series: [
      "#5847d8", "#0a7a6d", "#2563eb", "#a16207", "#be185d", "#c2410c", "#4d7c0f", "#a21caf", "#0e7490", "#b45309",
      "#7c3aed", "#047857", "#1d4ed8", "#9f1239", "#ca8a04", "#0369a1", "#65a30d", "#c026d3", "#0f766e", "#dc2626",
      "#6d28d9", "#15803d", "#1e40af", "#be123c",
    ],
    funnel: ["#5847d8", "#0a7a6d", "#2563eb", "#ca8a04", "#c2410c", "#be185d"],
    accounts: { taxable: "#2563eb", trad_401k: "#5847d8", trad_ira: "#9333ea", roth: "#0b7a4b" },
  },
  dark: {
    eq: "#9d92fa", bd: "#3fd0bd", ci: "#f0b55a", best: "#4fd39e", bad: "#f7849b",
    muted: "#9aa3b5", grid: "rgba(255,255,255,0.06)", axis: "#9aa3b5", strong: "#eef1f6", soft: "#6ee7b7",
    surface: "#11141b", label: "#d3d8e1",
    ss: "#60a5fa", pension: "#2dd4bf", rmd: "#c084fc", conv: "#facc15",
    series: [
      "#9d92fa", "#3fd0bd", "#60a5fa", "#facc15", "#f472b6", "#fb923c", "#a3e635", "#e879f9", "#22d3ee", "#fbbf24",
      "#c4b5fd", "#34d399", "#93c5fd", "#fda4af", "#fde047", "#7dd3fc", "#bef264", "#f0abfc", "#5eead4", "#f87171",
      "#d8b4fe", "#86efac", "#bfdbfe", "#fecdd3",
    ],
    funnel: ["#9d92fa", "#3fd0bd", "#60a5fa", "#facc15", "#fb923c", "#f472b6"],
    accounts: { taxable: "#60a5fa", trad_401k: "#9d92fa", trad_ira: "#c084fc", roth: "#4fd39e" },
  },
} as const;

let current: Theme = "light";

export function setChartTheme(t: Theme) {
  current = t;
}
export const chartTheme = () => current;

const p = () => PALETTES[current];

export const C = {
  get eq() { return p().eq; },
  get bd() { return p().bd; },
  get ci() { return p().ci; },
  get best() { return p().best; },
  get bad() { return p().bad; },
  get muted() { return p().muted; },
  get grid() { return p().grid; },
  get axis() { return p().axis; },
  get strong() { return p().strong; },
  get soft() { return p().soft; },
  get surface() { return p().surface; },
  get label() { return p().label; },
  get ss() { return p().ss; },
  get pension() { return p().pension; },
  get rmd() { return p().rmd; },
  get conv() { return p().conv; },
  get funnel() { return p().funnel as readonly string[]; },
};

export const productColor = (order: string[], id: string) => {
  const s = p().series;
  return s[Math.max(0, order.indexOf(id)) % s.length];
};

export const ACCOUNT_COLOR: Record<string, string> = new Proxy({} as Record<string, string>, {
  get: (_t, key: string) => (p().accounts as Record<string, string>)[key],
});
