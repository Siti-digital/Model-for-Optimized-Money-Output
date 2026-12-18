"""Aggregate the per-case results (evaluation/results/*.json) into summary.json and charts (evaluation/figures/).

Adds two naive baselines on the same independent metrics (forecast and real history): equal weight across the core
index funds (PortBench's finding: most automated allocators fail to beat equal weight) and a 60/40 fund mix.
    python evaluation/aggregate.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))
RES = ROOT / "evaluation" / "results"
FIG = ROOT / "evaluation" / "figures"

import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix  # noqa: E402
import run_evaluation as rv  # noqa: E402

CASE_IDS = ["A1", "A2", "A3", "A4", "B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11"]
# Vanguard Target Retirement, stated on workplace.vanguard.com/investment/strategies/tdf-your-options.html (Dec 2026):
# 90% stocks at 20, reduction from 40, 50% at the target date (the Income and Growth Trust freezes it), 30% at 72.
VANGUARD_AT_65 = 0.50
BASELINES = {"Equal weight, 8 core funds": {p: 1 / 8 for p in rv.CORE_UNIVERSE},
             "60/40 (EQ/BND)": {"EQ": 0.6, "BND": 0.4}}


def main():
    FIG.mkdir(parents=True, exist_ok=True)
    items, ov, _ = load_universe()
    products = pt.products_from_list(items)
    order = list(products)
    corr = correlation_matrix(products, order, ov)
    raw = {p["id"]: p for p in items}
    base = {k: rv.metrics(w, products, order, corr, raw) for k, w in BASELINES.items()}
    cases = [json.loads((RES / f"{c}.json").read_text()) for c in CASE_IDS if (RES / f"{c}.json").exists()]
    rows = []
    for d in cases:
        if "error" in d:
            rows.append({"case": d["case"], "error": d["error"]})
            continue
        h_ci, h_pi = d["ci"]["history"] or {}, d["pi"]["history"] or {}
        rows.append({
            "case": d["case"], "description": d["description"], "verdict": d["engine"]["verdict"],
            "crash": bool(d.get("engine_crash")), "recommended": d["engine"]["recommended"],
            "risk_level": d["client"]["risk_level"], "equity_ci": d["ci"]["equity_share"], "equity_pi": d["pi"]["equity_share"],
            "turnover": d["turnover"], "switching_cost": d["engine"]["switching_cost"],
            "switching_cost_pct": d["engine"]["switching_cost"] / d["client"]["total"],
            "success_ci": d["engine"]["success_current"], "success_pi": d["engine"]["success"],
            "effn_ci": d["ci"]["effective_n"], "effn_pi": d["pi"]["effective_n"],
            "fee_ci": d["ci"]["fund_fee"], "fee_pi": d["pi"]["fund_fee"],
            "vol_fc_ci": d["ci"]["forecast"]["volatility"], "vol_fc_pi": d["pi"]["forecast"]["volatility"],
            "ret_fc_ci": d["ci"]["forecast"]["expected_return"], "ret_fc_pi": d["pi"]["forecast"]["expected_return"],
            "hist_window_pi": f"{h_pi.get('start')}..{h_pi.get('end')}" if h_pi else None,
            "hist_ret_pi": h_pi.get("annual_return"), "hist_vol_pi": h_pi.get("volatility"),
            "hist_dd_pi": h_pi.get("max_drawdown"), "hist_rpv_pi": h_pi.get("return_per_vol"),
            "hist_ret_ci": h_ci.get("annual_return"), "hist_vol_ci": h_ci.get("volatility"),
            "hist_dd_ci": h_ci.get("max_drawdown"), "hist_rpv_ci": h_ci.get("return_per_vol"),
            "pi_breaks_limits": [k for k, v in d["pi_compliance"].items() if not v],
            "ci_breaks_limits": [k for k, v in d["ci_compliance"].items() if not v],
            "pi_weights": {k: v for k, v in d["pi"]["weights"].items() if v >= 0.005},
            "reference": d.get("reference"), "llm": d.get("llm_review"), "gain_split": d.get("gain_split"),
            "owl_dropped": bool(d.get("owl_dropped")),
            "scope": d["engine"].get("scope"), "risk_fit_volatility": d["engine"].get("risk_fit_volatility"),
            "gain_range_across_forecasts": d["engine"].get("gain_range_across_forecasts"),
            "engine_history": d["engine"].get("history"),
        })
    key = lambda w: tuple(sorted((k, round(v, 3)) for k, v in w.items()))  # noqa: E731
    pis = [key(r["pi_weights"]) for r in rows if "error" not in r]
    distinct = len(set(pis))
    by_level = {}
    for r in rows:
        if "error" not in r:
            by_level.setdefault(r["risk_level"], []).append((r["case"], key(r["pi_weights"])))
    per_level = {lvl: {"cases": [c for c, _ in v], "distinct_pis": len({k for _, k in v})} for lvl, v in by_level.items()}
    stability = seed_stability()
    before = compare_with(RES.parent / "results_v1", rows)
    summary = {"n_cases": len(rows), "distinct_pis": distinct, "distinct_by_risk_level": per_level,
               "seed_stability": stability, "baselines": base, "before_plan": before, "cases": rows}
    (RES / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    charts(rows, base, stability, before)
    print(f"{len(rows)} cases, {distinct} distinct PIs")
    for r in rows:
        if "error" in r:
            print(r["case"], "ERROR", r["error"])
            continue
        print(f"{r['case']:4s} {r['verdict']:20s} L{r['risk_level']} eq {r['equity_ci']:.0%}->{r['equity_pi']:.0%} "
              f"turn {r['turnover']:.0%} cost {r['switching_cost_pct']:.1%} succ {r['success_ci']:.0%}->{r['success_pi']:.0%} "
              f"effN {r['effn_ci']:.1f}->{r['effn_pi']:.1f} fee {r['fee_ci']:.2%}->{r['fee_pi']:.2%} "
              f"hist r/v {fmt(r['hist_rpv_ci'])}->{fmt(r['hist_rpv_pi'])} dd {fmt(r['hist_dd_ci'], '%')}->{fmt(r['hist_dd_pi'], '%')} "
              f"breaks {r['pi_breaks_limits'] or '-'}")
    for r in rows:
        g = r.get("gain_split") if "error" not in r else None
        if g and g.get("from_retirement_choices") is not None:
            print(f"  gain {r['case']}: total {g['total_gain']:+,.0f} = choices {g['from_retirement_choices']:+,.0f} + investments "
                  f"{g['from_investments']:+,.0f} (investments {fmt(g['share_from_investments'], '%')})")
    print("distinct PIs by risk level:", {k: v["distinct_pis"] for k, v in per_level.items()},
          {k: v["cases"] for k, v in per_level.items()})
    for s_ in stability:
        print(f"  seeds {s_['case']}: same verdict {s_['same_verdict']} {s_['verdicts']} max TVD {s_['max_pairwise_tvd']:.0%} "
              f"equity {s_['equity_range'][0]:.0%}-{s_['equity_range'][1]:.0%}")
    for b in before:
        print(f"  plan {b['case']:4s} equity {b['equity_before']:.0%}->{b['equity_after']:.0%} vol {b['vol_before']:.1%}->"
              f"{b['vol_after']:.1%} turnover {b['turnover_before']:.0%}->{b['turnover_after']:.0%} hist r/v "
              f"{fmt(b['hist_rpv_before'])}->{fmt(b['hist_rpv_after'])} dd {fmt(b['hist_dd_before'], '%')}->"
              f"{fmt(b['hist_dd_after'], '%')} z {fmt(b['z_before'])}->{fmt(b['z_after'])} {b['verdict_before']}->{b['verdict_after']}")
    for r in rows:
        if "error" in r:
            continue
        hw = [w for w in (r.get("engine_history") or {}).get("windows", []) if w["years"] == 10]
        gr = r.get("gain_range_across_forecasts") or {}
        print(f"  {r['case']:4s} scope {r.get('scope')} fit vol {fmt(r.get('risk_fit_volatility'), '%')} gain range "
              f"{fmt(gr.get('min'), '%')}..{fmt(gr.get('max'), '%')} 10y windows beating today "
              f"{fmt(hw[0]['share_beating_current'], '%') if hw else '-'}")
    for k, m in base.items():
        h = m["history"] or {}
        print(f"BASE {k}: eq {m['equity_share']:.0%} fc vol {m['forecast']['volatility']:.1%} ret {m['forecast']['expected_return']:.2%} "
              f"hist r/v {fmt(h.get('return_per_vol'))} dd {fmt(h.get('max_drawdown'), '%')} window {h.get('start')}..{h.get('end')}")


def compare_with(folder, rows):
    """Per case: the pre-improvement-plan result (results_v1/) against the current one."""
    out = []
    for r in rows:
        f = folder / f"{r['case']}.json"
        if "error" in r or not f.exists():
            continue
        d = json.loads(f.read_text())
        ref = d.get("reference") or {}
        h = (d["pi"].get("history") or {})
        out.append({"case": r["case"], "equity_before": d["pi"]["equity_share"], "equity_after": r["equity_pi"],
                    "vol_before": d["pi"]["forecast"]["volatility"], "vol_after": r["vol_fc_pi"],
                    "turnover_before": d["turnover"], "turnover_after": r["turnover"],
                    "hist_rpv_before": h.get("return_per_vol"), "hist_rpv_after": r["hist_rpv_pi"],
                    "hist_dd_before": h.get("max_drawdown"), "hist_dd_after": r["hist_dd_pi"],
                    "verdict_before": d["engine"]["verdict"], "verdict_after": r["verdict"],
                    "z_before": ref.get("z"), "z_after": (r.get("reference") or {}).get("z"),
                    "weights_tvd": rv.weight_distance(d["pi"]["weights"], {k: v for k, v in r["pi_weights"].items()})})
    return out


def seed_stability():
    """Same client, different simulated futures (seeds 42, 7, 1234): does the verdict hold, how far apart are the PIs?"""
    out = []
    for f in sorted((RES / "seed7").glob("*.json")) if (RES / "seed7").exists() else []:
        runs = {}
        for sd, folder in ((42, RES), (7, RES / "seed7"), (1234, RES / "seed1234")):
            g = folder / f.name
            if g.exists():
                d = json.loads(g.read_text())
                if "error" not in d:
                    runs[sd] = d
        if len(runs) < 2:
            continue
        ws = {sd: d["pi"]["weights"] for sd, d in runs.items()}
        sds = sorted(ws)
        tvds = [0.5 * sum(abs(ws[a].get(k, 0) - ws[b].get(k, 0)) for k in set(ws[a]) | set(ws[b]))
                for i, a in enumerate(sds) for b in sds[i + 1:]]
        eqs = [d["pi"]["equity_share"] for d in runs.values()]
        out.append({"case": f.stem, "seeds": sds, "verdicts": {sd: runs[sd]["engine"]["verdict"] for sd in sds},
                    "same_verdict": len({runs[sd]["engine"]["verdict"] for sd in sds}) == 1,
                    "recommended": {sd: runs[sd]["engine"]["recommended"] for sd in sds},
                    "max_pairwise_tvd": max(tvds), "equity_range": [min(eqs), max(eqs)],
                    "turnover": {sd: runs[sd]["turnover"] for sd in sds}})
    return out


def fmt(x, kind=""):
    if x is None:
        return "n/a"
    return f"{x:.0%}" if kind == "%" else f"{x:.2f}"


def charts(rows, base, stability=(), before=()):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in rows if "error" not in r]
    ink, mute, a, b, warn = "#1f2937", "#9ca3af", "#2563eb", "#f59e0b", "#dc2626"

    # 1. Survey reference: engine stock share vs advisors' distribution
    ref = [r for r in ok if r["reference"]]
    if ref:
        fig, ax = plt.subplots(figsize=(7.5, 3.6))
        for i, r in enumerate(ref):
            m, s = r["reference"]["mean"], r["reference"]["sd"]
            ax.plot([m - s, m + s], [i, i], color=mute, lw=6, solid_capstyle="butt", alpha=0.5)
            ax.plot(m, i, "|", color=ink, ms=16, mew=2)
            ms = r["reference"].get("morningstar")
            if ms is not None:
                ax.plot(ms, i, "D", color=mute, ms=6)
            ax.plot(VANGUARD_AT_65, i, "s", color=b, ms=6)  # Vanguard Target Retirement at the target date
            ax.plot(r["equity_pi"], i, "o", color=warn if r["pi_breaks_limits"] else a, ms=9)
        short = {"A1": "A1 · moderate risk, $350k", "A2": "A2 · low risk as level 1", "A3": "A3 · low risk as level 2", "A4": "A4 · $1,000/mo pension, $275k"}
        ax.set_yticks(range(len(ref)), [short.get(r["case"], r["case"]).replace("$", r"\$") for r in ref], fontsize=8)
        ax.set_xlim(0, 1)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_xlabel("Stock share of investable assets")
        ax.set_title("Engine PI (dot) vs 400 advisors: mean (bar) ± 1 SD (band)\ndiamond = Morningstar target-date path at 65; square = Vanguard Target Retirement at 65 (50%)", fontsize=9)
        ax.invert_yaxis()
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(FIG / "survey_reference.png", dpi=150, bbox_inches="tight")
        plt.close(fig)

    # 2. Real history: return per unit of volatility, CI vs PI, with baselines
    h = [r for r in ok if r["hist_rpv_pi"] is not None and r["hist_rpv_ci"] is not None]
    if h:
        fig, ax = plt.subplots(figsize=(7.5, 4))
        x = np.arange(len(h))
        ax.bar(x - 0.2, [r["hist_rpv_ci"] for r in h], 0.4, color=mute, label="Current (CI)")
        ax.bar(x + 0.2, [r["hist_rpv_pi"] for r in h], 0.4, color=a, label="Proposed (PI)")
        for (k, m), c in zip(base.items(), (b, ink)):
            if m["history"]:
                ax.axhline(m["history"]["return_per_vol"], color=c, ls="--", lw=1, label=f"Baseline: {k}")
        ax.set_xticks(x, [r["case"] for r in h])
        ax.set_ylabel("Annual return / volatility (real history)")
        ax.set_title("Real monthly history on each pair's common window (net of fund fees, gross of tax)", fontsize=9)
        ax.legend(fontsize=7, frameon=False)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(FIG / "history_return_per_vol.png", dpi=150)
        plt.close(fig)

    # 3. Change made vs need for change: turnover against how far the CI was from the client's limits
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    x = np.arange(len(ok))
    ax.bar(x, [r["turnover"] for r in ok], color=[b if r["case"] in ("B3", "B4") else a for r in ok])
    ax.set_xticks(x, [r["case"] for r in ok])
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_ylabel("Turnover (share of portfolio traded)")
    ax.set_title("How much the engine changes each portfolio (amber = CI already suitable)", fontsize=9)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIG / "turnover.png", dpi=150)
    plt.close(fig)

    # 4. Where the claimed gain comes from: retirement choices vs changing the investments
    gs = [r for r in ok if r.get("gain_split") and r["gain_split"].get("from_retirement_choices") is not None
          and r["gain_split"]["ce_today"]]
    if gs:
        fig, ax = plt.subplots(figsize=(7.5, 3.8))
        x = np.arange(len(gs))
        ch = [r["gain_split"]["from_retirement_choices"] / r["gain_split"]["ce_today"] for r in gs]
        inv = [r["gain_split"]["from_investments"] / r["gain_split"]["ce_today"] for r in gs]
        ax.bar(x, ch, color=mute, label="Retirement choices (keep today's investments)")
        ax.bar(x, inv, bottom=[max(c, 0) for c in ch], color=a, label="Changing the investments")
        ax.axhline(0, color=ink, lw=0.8)
        ax.set_xticks(x, [r["case"] for r in gs])
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_ylabel("Gain in risk-adjusted spending vs today")
        ax.set_title("Where the engine's claimed gain comes from", fontsize=9)
        ax.legend(fontsize=7, frameon=False)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(FIG / "gain_split.png", dpi=150)
        plt.close(fig)

    # 5. Stability across simulated futures
    if stability:
        fig, ax = plt.subplots(figsize=(7.5, 3.4))
        x = np.arange(len(stability))
        ax.bar(x, [s["max_pairwise_tvd"] for s in stability],
               color=[a if s["same_verdict"] else warn for s in stability])
        ax.set_xticks(x, [s["case"] for s in stability])
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_ylabel("Largest difference between PIs (TVD)")
        ax.set_title("Same client, three sets of simulated futures (red = verdict changed)", fontsize=9)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(FIG / "seed_stability.png", dpi=150)
        plt.close(fig)

    # 6. Before and after the improvement plan: the plan's volatility per client
    if before:
        fig, ax = plt.subplots(figsize=(7.5, 3.8))
        for i, r in enumerate(before):
            ax.plot([r["vol_before"], r["vol_after"]], [i, i], color=mute, lw=2)
            ax.plot(r["vol_before"], i, "o", color=mute, ms=7)
            ax.plot(r["vol_after"], i, "o", color=a, ms=8)
        ax.set_yticks(range(len(before)), [r["case"] for r in before], fontsize=8)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_xlabel("Forecast volatility of the proposed portfolio")
        ax.set_title("Before (grey) and after (blue) the improvement plan", fontsize=9)
        ax.invert_yaxis()
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(FIG / "before_after.png", dpi=150, bbox_inches="tight")
        plt.close(fig)


if __name__ == "__main__":
    main()
