# Valuation and Risk Mathematics for the LPL Engine

Nov 25, 2026 · @Harsh Jain

Part 1 covers two products: index funds and mutual funds, and retirement and pension funds.

## Summary

The final model needs 33 pieces of maths across three groups: return and risk models shared by every product, fund maths (pricing, costs, tax drag, alpha, switching cost), and retirement maths (account taxes, Roth conversions, RMDs, mortality, pension and Social Security valuation, withdrawal rules). 21 of them are "Must" items that are enough for a complete CI vs PI verdict on both products (Section 8).

&#91;embedded content: Maths map · how each section of this doc feeds the engine\]

The same maths is run twice. The **CI** uses the simple version a normal firm would use (historical averages, mean–variance, GBM Monte Carlo). The **PI** uses the advanced version (forward-looking returns, GARCH/Heston/regime paths, mean–CVaR optimisation that pays switching costs). Both are scored on identical scenarios, so a "retain" verdict is a real possible outcome.

From the 20 options and volatility strategies in the Instagram post, 6 become part of the risk model (GARCH, stochastic volatility, tail-risk measurement, volatility risk premium, VIX term structure and ML volatility forecasts, all as forecasting or signals); the rest are trading strategies unsuitable for a retirement client (Section 7).

All 2026 figures (contribution limits, RMD table, Social Security bend points, §417(e) rates) were checked against IRS, SSA and other sources on 25 November 2026.

## 1. Shared foundations (both products use these)

Every later formula is built from six blocks: how returns are measured, how money compounds, how future cash is discounted, how expected returns are estimated, how risk between assets is estimated, and how future paths are simulated.

### 1.1 Measuring returns

```latex
R_t = \frac{P_t + D_t - P_{t-1}}{P_{t-1}}, \qquad r_t = \ln(1 + R_t), \qquad R^{\text{real}}_t = \frac{1 + R_t}{1 + \pi_t} - 1
```

- Use log returns r for modelling (they add up over time), simple returns R for portfolio weights (they add up across assets).
- Real returns remove inflation π; every final output is in real (today's) dollars.
- Annualise monthly data: mean × 12, volatility × √12.

**Arithmetic vs geometric (volatility drag).** The average yearly return overstates what the client actually compounds:

```latex
g \approx a - \tfrac{1}{2}\sigma^2
```

A fund averaging 10% with 25% volatility compounds at about 6.9%. This is why the high-volatility Nasdaq-100 needs a higher average just to keep up.

**Time-weighted vs money-weighted.** Fund performance uses time-weighted return (TWR, chain-links period returns, ignores client deposits). The client's own experience uses money-weighted return (IRR/XIRR on actual cash flows). Report both.

### 1.2 Compounding and fee drag

```latex
V_T = V_0\,(1 + r - c)^T, \qquad \text{Fee drag}(T) = 1 - \left(\frac{1 + r - c}{1 + r}\right)^T
```

c is the all-in annual cost (expense ratio + advisory fee + tax drag). At r = 5.5%, a 1% all-in cost removes about 17% of the final pot over 20 years.

### 1.3 Discounting and present value

```latex
PV = \sum_{t=1}^{T} \frac{CF_t}{(1 + r_t)^t}, \qquad a_{\overline{n}|} = \frac{1 - (1 + r)^{-n}}{r}, \qquad PV_{\text{growing}} = \frac{CF_1}{r - g}\left[1 - \left(\frac{1+g}{1+r}\right)^n\right]
```

Use a term structure r\_t (Treasury or corporate curve) rather than one rate when cash flows are long, as for pensions. Discount nominal cash flows at nominal rates and real cash flows at real (TIPS) rates, never mixed.

### 1.4 Expected-return models (capital market assumptions)

| Model | Formula | Use in the engine |
| --- | --- | --- |
| Historical mean | μ̂ = mean of past returns; standard error = σ / √T | CI (simple firm model). Note: with σ = 16% and 30 years, the error on μ̂ is ±2.9%, larger than most fee differences |
| CAPM | E\[Rᵢ\] = r\_f + βᵢ (E\[R\_m\] − r\_f) | Equilibrium returns, Black–Litterman prior |
| Fama–French 3/5-factor | Rᵢ − r\_f = α + β\_m MKT + s SMB + h HML (+ r RMW + c CMA) + ε | Factor exposure of each fund; testing whether active "alpha" is real |
| Grinold–Kroner | E\[R\] ≈ D/P + buyback yield + g\_real + π + Δ(P/E) | PI (forward-looking equity returns) |
| Bond yield model | E\[R\] ≈ starting yield − expected default loss | PI bond returns |
| Shrinkage (James–Stein) | μ\_shrunk = (1 − k) μ̂ + k μ\_target | Cuts estimation error before optimising |

### 1.5 Estimating risk between assets (covariance)

```latex
\hat\Sigma_{\text{sample}} = \frac{1}{T-1}\sum_t (r_t - \bar r)(r_t - \bar r)^\top, \qquad \sigma^2_t = \lambda\,\sigma^2_{t-1} + (1-\lambda)\,r^2_{t-1}\ \ (\text{EWMA},\ \lambda = 0.94)
```

```latex
\hat\Sigma_{\text{LW}} = \delta\,F + (1 - \delta)\,\hat\Sigma_{\text{sample}} \qquad (\text{Ledoit–Wolf shrinkage toward a structured target } F)
```

Use Ledoit–Wolf for the optimiser (sample covariance makes it unstable), EWMA for current-risk monitoring, and a crisis correlation matrix (estimated on 2000–02, 2008, 2020, 2022 only) for stress tests.

### 1.6 Scenario generators (how the 10,000 future paths are drawn)

| Generator | Equation | Captures | Used for |
| --- | --- | --- | --- |
| Geometric Brownian motion | dS/S = μ dt + σ dW | Average and volatility only | CI (simple firm model) |
| Historical block bootstrap | Resample blocks of real years (block length \~3–5 years) | Real crash sequences, real correlations | Back-test style Monte Carlo |
| GARCH(1,1) | σ²ₜ = ω + α ε²ₜ₋₁ + β σ²ₜ₋₁ | Volatility clustering | PI equity paths |
| Heston stochastic volatility | dS/S = μ dt + √v dW₁ ; dv = κ(θ − v)dt + ξ√v dW₂ ; corr = ρ | Calm and stormy periods; leverage effect (ρ < 0) | PI equity paths; pricing option-like features |
| Merton jump diffusion | dS/S = (μ − λk)dt + σ dW + (J − 1)dN | Sudden crashes | PI stress paths |
| Regime switching (HMM) | P(sₜ = j \| sₜ₋₁ = i) = pᵢⱼ; returns \~ N(μₛ, Σₛ) | Calm / inflation / crisis moods | PI paths; FRED-driven regime probabilities |
| Student-t copula | Joint dependence with ν degrees of freedom | Assets crashing together | PI multi-asset paths |
| Interest rates (Vasicek / CIR) | dr = κ(θ − r)dt + σ dW (CIR: σ√r dW) | Rates that wander but revert | Bond returns, pension discount rates |
| Inflation AR(1) | πₜ = μ\_π + φ(πₜ₋₁ − μ\_π) + εₜ | Persistent inflation | Real returns, COLA, spending |

Every generator must be calibrated on the same data window and must reproduce the CMA mean, so differences between models come from shape (tails, clustering, regimes), not from a different average.

## 2. Risk metrics (shared)

The engine reports four families of risk: how bumpy, how bad the worst cases are, how far from the benchmark, and how likely the client runs out of money. Every metric is computed for CI, PI and RI on the same data and the same simulated paths.

| Family | Metric | Formula | Estimator |
| --- | --- | --- | --- |
| Bumpiness | Volatility | σ = √(1/(T−1) Σ (rₜ − r̄)²), annualised × √12 | Sample, EWMA, GARCH forecast |
|  | Downside deviation | σ\_D = √(mean of min(rₜ − MAR, 0)²) | MAR = 0% or inflation |
|  | Beta | β = Cov(rᵢ, r\_m) / Var(r\_m) | OLS regression |
| Tail | Maximum drawdown | MDD = minₜ (Vₜ / maxₛ≤ₜ Vₛ − 1) | Running peak on the path |
|  | Recovery time | Months from trough back to prior peak | Path |
|  | VaRₐ (parametric) | VaR = −(μ + zₐ σ) | Normal; z₀.₀₅ = −1.645 |
|  | VaRₐ (Cornish–Fisher) | z\_CF = z + (z²−1)S/6 + (z³−3z)K/24 − (2z³−5z)S²/36 | Adjusts for skew S and excess kurtosis K |
|  | VaRₐ (historical) | − (α-quantile of returns) | Empirical or simulated |
|  | CVaRₐ (expected shortfall) | CVaR = −E\[r \| r ≤ −VaR\] | Average of the worst α share of outcomes |
|  | Ulcer index | UI = √(mean of drawdown²) | Depth × duration of losses |
| Relative | Tracking error | TE = σ(r\_P − r\_B) | Active return volatility |
|  | Tracking difference | TD = r̄\_P − r̄\_B | Mostly the expense ratio for index funds |
|  | Information ratio | IR = (r̄\_P − r̄\_B) / TE | Skill per unit of active risk |
|  | Up / down capture | mean(r\_P \| r\_B > 0) / mean(r\_B \| r\_B > 0), same for < 0 | Conditional means |
| Reward per risk | Sharpe | (r̄\_P − r\_f) / σ\_P | Excess over T-bills |
|  | Sortino | (r̄\_P − MAR) / σ\_D | Downside only |
|  | Calmar | CAGR / \|MDD\| | Return per worst fall |
| Goal (retirement) | Probability of ruin | P(Wₜ ≤ 0 before age A) | Share of Monte Carlo paths |
|  | Shortfall | E\[unfunded spending \| ruin\] | Average gap after depletion |
|  | Wealth percentiles | p10, p50, p90 of real after-tax W at 60/70/80/90 | Monte Carlo |
|  | Sustainable spending | Highest spending with P(ruin) ≤ target (e.g. 10%) | Search over spending (Owl Ch. 7) |
|  | Certainty-equivalent spending | CE = U⁻¹(E\[U(c)\]), U(c) = c¹⁻ᵞ/(1−γ) | CRRA utility, γ from risk score |

**Statistical honesty.** A Sharpe ratio from T years has standard error ≈ √((1 + SR²/2) / T). With 10 years of data, a Sharpe of 0.5 has an error of about ±0.33, so two funds whose Sharpe ratios differ by 0.2 are statistically the same. The engine should show confidence bands, not just point values.

**Sequence-of-returns risk.** Average returns hide order. Two paths with the same CAGR can end very differently once withdrawals start, so retirement risk is always judged on full simulated paths, never on mean and σ alone.

## 3. Product 1: index funds and mutual funds

A fund's value to the client is the return of what it holds, minus everything the wrapper costs: fees, loads, tax drag and the cost of leaving. The maths below values each of those pieces, then tests whether an active fund's extra return is real.

### 3.1 Pricing the fund

```latex
\text{NAV}_t = \frac{\sum_i q_i P_{i,t} + \text{cash} + \text{accrued income} - \text{liabilities}}{\text{shares outstanding}}
```

- Mutual funds trade once a day at the next NAV (forward pricing, SEC Rule 22c-1); hard-to-price holdings use fair value (Rule 2a-5).
- ETFs trade all day; one-way cost ≈ ½ spread + |price − NAV| / NAV + commission / trade size.

### 3.2 Share-class and fee maths

```latex
\text{Purchase price} = \frac{\text{NAV}}{1 - L_{\text{front}}}, \qquad \text{Redemption} = \text{NAV}\,(1 - \text{CDSC}(t))
```

```latex
\text{TCO}(H) = L_{\text{front}}V_0 + \sum_{t=1}^{H} \frac{(ER + f_{12b1} + f_{\text{adv}})\,V_t}{(1+r)^t} + \frac{\text{CDSC}(H)\,V_H}{(1+r)^H}
```

Total cost of ownership (TCO) lets the engine compare share classes and wrappers. Example: an A share (5.75% load, 0.60% ER) vs a C share (no load, 1.60% ER incl. 1% 12b-1): the A share wins once the holding period passes about 6 years. Breakpoints lower the load at larger amounts; the engine must apply the right breakpoint, which is a Reg BI check.

### 3.3 Tax drag in a taxable account

```latex
\text{Tax drag} = d_q\,t_{\text{LTCG}} + d_{\text{ord}}\,t_{\text{ord}} + g_{\text{LT}}\,t_{\text{LTCG}} + g_{\text{ST}}\,t_{\text{ord}}, \qquad \text{Tax-cost ratio} = 1 - \frac{1 + R_{\text{after-tax}}}{1 + R_{\text{pre-tax}}}
```

d = qualified and ordinary dividends, g = long- and short-term capital-gain distributions, all as % of NAV. Reinvested distributions raise the cost basis, so part of the drag is a prepayment of tax that would be due on sale anyway; the simulator tracks basis to avoid double counting. In 2025, 57% of equity mutual funds paid a capital gain vs 6% of equity ETFs, so the PI model draws distributions from each fund's own history.

### 3.4 Index fund quality

```latex
TD = \bar r_{\text{fund}} - \bar r_{\text{index}} \approx -ER + \text{securities lending} - \text{cash drag} - \text{trading costs}, \qquad TE = \sigma(r_{\text{fund}} - r_{\text{index}})
```

Two S&P 500 index funds are near-perfect substitutes, so the choice between them is decided by TD, tax efficiency and switching cost, not by return forecasts.

### 3.5 Active mutual funds: is the alpha real?

```latex
r_{f,t} - r_{f,t}^{\text{rf}} = \alpha + \beta_m\,MKT_t + s\,SMB_t + h\,HML_t + r\,RMW_t + c\,CMA_t + \varepsilon_t, \qquad t_\alpha = \frac{\hat\alpha}{SE(\hat\alpha)}
```

- Treat α as zero unless t\_α > 2 over 10+ years, net of fees; adjust for survivorship bias (dead funds are missing from most samples).
- **Returns-based style analysis** finds what a fund really behaves like when holdings are not available (Sharpe 1992):

```latex
\min_{b}\ \Big\| r_f - \sum_k b_k r_k \Big\|^2 \quad \text{s.t.}\ b_k \ge 0,\ \sum_k b_k = 1
```

- **Holdings look-through** (SEC N-PORT): overlap between funds A and B = Σᵢ min(wᵢᴬ, wᵢᴮ); concentration HHI = Σ wᵢ², effective number of holdings = 1 / HHI.

### 3.6 Expected return of a fund (what the optimiser uses)

```latex
E[R_{\text{fund, net}}] = \sum_k b_k\,E[R_k] + \alpha_{\text{credible}} - ER - f_{12b1} - f_{\text{adv}} - \text{tax drag}
```

E\[R\_k\] comes from the asset-class CMA (historical for CI, Grinold–Kroner / yield for PI). Fund-level valuation signals: weighted harmonic P/E = 1 / Σ (wᵢ / PEᵢ), dividend yield, and the fund's top-10 weight.

### 3.7 Switching cost and break-even

```latex
C_{\text{switch}} = e(t)\,V + \sum_{\text{lots}} (P - \text{fee} - B_\ell)\,(t_{\text{LTCG/ord}} + t_{\text{state}}) + \text{NIIT} + \tfrac{1}{2}s\,V + L_{\text{front}}^{\text{new}}V
```

```latex
\text{Find } x:\ \ L_{\text{PI}}(x, T) = L_{\text{CI}}(T), \quad L = \text{after-tax liquidation value at horizon } T
```

- Choose lots by specific identification, highest basis first, long-term before short-term.
- Wash-sale rule: a loss is disallowed if a substantially identical fund is bought within 30 days either side (including in the client's IRA).
- Inside an IRA or 401(k), the tax term is zero.
- Worked example from our research: $50k S&P fund, $10k basis, 1% exit → $10,099 cost in California; the 1% Nasdaq fund needs x ≈ 1.2–2.6% a year to break even.

### 3.8 CI model vs PI model for this product

| Piece | CI (simple firm model) | PI (advanced model) |
| --- | --- | --- |
| Expected return | Historical mean of the fund's category | Look-through × forward CMA + credible α only |
| Costs | Expense ratio | ER + 12b-1 + advisory + load/CDSC + tax drag from distribution history |
| Risk | σ and ρ from history, GBM | GARCH/Heston paths, regimes, t-copula; factor exposures |
| Switching | Not modelled | Lot-level tax, exit schedule, wash sales, break-even |
| Output | One expected return and σ | Full path distribution, TCO, after-tax liquidation value |

## 4. Product 2: retirement accounts and pension funds

Retirement products are valued by two kinds of maths: tax maths for the accounts (401(k), Traditional IRA, Roth, HSA), and actuarial maths for anything paid while a person is alive (defined-benefit pensions, Social Security, annuitised income). Both feed the decumulation model, which decides how to turn savings into income from 60 to 90+.

### 4.1 After-tax value of each account type

```latex
V^{\text{at}}_{\text{taxable}} = V - (V - B)\,t_{\text{cg}}, \qquad V^{\text{at}}_{\text{trad}} = V\,(1 - t_{\text{ret}}), \qquad V^{\text{at}}_{\text{Roth}} = V, \qquad V^{\text{at}}_{\text{HSA}} = V \ (\text{medical use})
```

**Traditional vs Roth equivalence.** Contributing $1 pre-tax grows to (1 + r)ᵀ(1 − t\_ret); contributing (1 − t\_now) after-tax grows to (1 − t\_now)(1 + r)ᵀ. Multiplication is commutative, so the two are equal when t\_now = t\_ret. Roth wins when t\_now < t\_ret, and also when the Roth tax is paid from outside money (that effectively shelters more).

**2026 limits:** 401(k) deferral $24,500, catch-up $8,000 at 50+, $11,250 at ages 60–63; IRA $7,500 + $1,100 catch-up; total employee + employer $72,000 ([IRS](https://www.irs.gov/newsroom/401k-limit-increases-to-24500-for-2026-ira-limit-increases-to-7500), [Foley](https://www.foley.com/insights/publications/2025/11/better-late-than-never-irs-announces-2026-retirement-plan-cost-of-living-adjustm/)). An employer match is an instant return equal to the match rate and should always be captured first.

### 4.2 Roth conversion maths

```latex
\text{Tax}(C) = T(I + C) - T(I) + C\,t_{\text{state}}, \qquad C^{*}_{\text{bracket fill}} = \text{Top of target bracket} - I
```

```latex
\text{NPV}_{\text{conv}} \approx C\,(t_{\text{ret}} - t_{\text{now}}) + \text{value of no RMDs} - \Delta\text{IRMAA}_{t+2} - \text{lost growth on tax paid}
```

Rules the engine must enforce: converted amounts are ordinary income; tax withheld from the IRA before 59½ is also a distribution with a 10% penalty; each conversion has its own 5-year clock; Medicare IRMAA looks at income from two years earlier. Owl solves this as a year-by-year linear programme, which is the right tool.

### 4.3 Required minimum distributions

```latex
RMD_t = \frac{B_{\text{Dec 31},\,t-1}}{DP(\text{age}_t)}
```

DP comes from the IRS Uniform Lifetime Table: 26.5 at 73, 24.6 at 75, 20.2 at 80 ([Capital Group table](https://www.capitalgroup.com/advisor/account-resource-center/irs-uniform-lifetime-table.html)). Start age: 73 if born 1951–1959, 75 if born 1960 or later, so the 50-year-old client starts at 75. The engine projects RMDs on every path, because large Traditional balances push retirees into higher brackets and IRMAA tiers.

**Early access before 59½** (10% penalty unless an exception applies). Substantially equal periodic payments (72(t)) use the amortisation formula: W = B · r / (1 − (1 + r)⁻ⁿ).

### 4.4 Actuarial building blocks

```latex
{}_tp_x = \prod_{k=0}^{t-1}(1 - q_{x+k}), \qquad \ddot a_x = \sum_{t=0}^{\omega - x} v^t\,{}_tp_x, \quad v = \frac{1}{1+i}, \qquad \ddot a^{(12)}_x \approx \ddot a_x - \tfrac{11}{24}
```

- q\_x = probability of dying within a year at age x, from a mortality table. IRS 2026 pension tables use the Society of Actuaries Pri-2012 base rates with improvement scale MP-2021 ([Mercer](https://www.mercer.com/en-us/insights/law-and-policy/irs-releases-2026-mortality-tables-for-defined-benefit-plans/)).
- With a cost-of-living increase g, replace v by (1 + g) / (1 + i).
- Deferred annuity (pension starting in n years): ₙ|äₓ = vⁿ ₙpₓ äₓ₊ₙ.
- Smooth mortality for simulation, Gompertz law: μ(x) = (1/b) e^((x−m)/b), so ₜpₓ = exp\[e^((x−m)/b)(1 − e^(t/b))\]. Advanced (PI): Lee–Carter stochastic mortality, ln mₓ,ₜ = aₓ + bₓ kₜ, to capture longevity improvement risk.

### 4.5 Defined-benefit pension valuation

```latex
PV_{\text{single life}} = 12B\,\ddot a^{(12)}_x, \qquad PV_{\text{J\&S}} = 12B \sum_t v^t \big[\,{}_tp_x + s\,({}_tp_y - {}_tp_x\,{}_tp_y)\big]
```

s = survivor percentage (e.g. 50%, 75%, 100%) for spouse aged y.

**Lump sum vs annuity.** The plan's minimum lump sum uses the IRC §417(e) segment rates (years 0–5, 5–20, 20+) and the IRS unisex mortality table. September 2026 rates: 5.06%, 5.99%, 6.72% ([IRS Notice 2026-65](https://www.irs.gov/pub/irs-drop/n-26-65.pdf)).

```latex
L_{417(e)} = 12B \sum_t \frac{{}_tp_x}{(1 + i_{\text{seg}(t)})^t}, \qquad \text{solve } i^{*}:\ L = 12B \sum_t \frac{{}_tp_x}{(1 + i^{*})^t}
```

Decision inputs: if i\* (the return the client must earn on the lump sum to replicate the pension) is above what a safe portfolio can deliver, keep the annuity; compare also with the price of the same income from a commercial SPIA. Adjust for the client's own health (mortality multiplier), no-COLA inflation erosion, PBGC guarantee limits, bequest wishes. Taking the lump sum is irreversible.

**If analysing a pension fund as an institution** (funded status of the plan the client depends on):

```latex
FR = \frac{A}{L}, \qquad D_L = -\frac{1}{L}\frac{\partial L}{\partial y}, \qquad \sigma_{\text{surplus}} = \sqrt{\sigma_A^2 + \sigma_L^2 - 2\rho_{AL}\sigma_A\sigma_L}
```

Liability-driven investing matches asset duration to D\_L; the hedge ratio = (D\_A A) / (D\_L L).

### 4.6 Social Security

```latex
\text{AIME} = \frac{\text{sum of top 35 indexed annual earnings}}{420}, \qquad \text{PIA}_{2026} = 0.90\min(\text{AIME}, 1286) + 0.32\,[\min(\text{AIME}, 7749) - 1286]^+ + 0.15\,[\text{AIME} - 7749]^+
```

2026 bend points $1,286 and $7,749; maximum taxable earnings $184,500; 2.8% COLA for 2026 ([SSA PIA formula](https://www.ssa.gov/oact/cola/piaformula.html), [SSA automatic adjustments](https://www.ssa.gov/oact/cola/autoAdj.html)).

- **Claiming age** (full retirement age 67 for anyone born 1960+): benefit reduced 5/9 of 1% per month for the first 36 months early and 5/12 of 1% per month beyond; increased 2/3 of 1% per month (8% a year) for each month delayed to 70.
- **Best claiming age** = argmax over 62–70 of Σ benefitₜ · ₜpₓ · vᵗ, including spousal (up to 50% of the worker's PIA) and survivor benefits. Owl's Chapter 9 grid search does this.
- **Tax on benefits:** provisional income = AGI + tax-exempt interest + ½ benefits; up to 50% taxable above $32,000 (MFJ) / $25,000 (single), up to 85% above $44,000 / $34,000.

### 4.7 Decumulation: turning savings into income

| Rule | Formula | Behaviour |
| --- | --- | --- |
| Constant real ("4% rule") | Wₜ = W₀ (1 + π)ᵗ, W₀ = 4% × B₀ | Smooth income, ignores markets; ruin risk |
| Guyton–Klinger guardrails | Cut 10% if Wₜ/Bₜ > 1.2 × initial rate; raise 10% if < 0.8 × | Adapts to markets, keeps income band |
| Variable percentage (amortisation) | Wₜ = Bₜ · r / (1 − (1 + r)⁻ⁿᵗ), nₜ = years left | Never runs out; income varies |
| RMD-based | Wₜ = Bₜ / DP(age) | Simple, tax-aligned |
| Optimised (Owl) | max spending s.t. cash-flow, tax bracket, RMD and Roth constraints (LP/MILP) | Best after-tax outcome; picks account order and conversions |

**Annuitisation value.** An income annuity's payout rate = 1 / äₓ (plus loadings). Mortality credits make lifetime income cheaper than self-insuring to age 100; Yaari (1965) shows a retiree with no bequest motive should annuitise fully under fair pricing. In practice, partial annuitisation covering essential spending is tested as a PI option.

**Glide path.** Target-date funds set equity share e(age) on a linear or S-curve path; the CI firm model uses one, and the PI tests a rising-equity "bond tent" around retirement against it.

### 4.8 CI model vs PI model for this product

| Piece | CI (simple firm model) | PI (advanced model) |
| --- | --- | --- |
| Account taxes | Flat effective rate | Bracket stacking, IRMAA, NIIT, state (Owl) |
| Roth | No conversion or all-at-once | Year-by-year optimised conversions, 5-year clocks |
| RMDs | Rule of thumb | Exact table on every path |
| Pension / Social Security | Fixed income stream, claim at FRA | PV with mortality, COLA scenarios, optimal claim age, lump-sum test at 417(e) rates |
| Longevity | Fixed horizon to 90 | Stochastic lifespan (Gompertz or Lee–Carter), joint life |
| Withdrawals | Constant real 4% | Guardrails or Owl-optimised order and amounts |

## 5. Portfolio formation and optimisation

The CI is formed with the textbook method a normal firm uses (mean–variance with caps); the PI is formed with a downside-focused optimiser that pays switching costs before it moves money. Both then hand the chosen mix to the decumulation model (Section 4.7).

### 5.1 Mean–variance (Markowitz) — used to form the CI

```latex
\mu_P = w^\top\mu, \qquad \sigma^2_P = w^\top\Sigma w, \qquad \max_w\ \frac{w^\top\mu - r_f}{\sqrt{w^\top\Sigma w}}\ \ \text{s.t.}\ \mathbf{1}^\top w = 1,\ w \ge 0,\ w \le w^{\text{cap}}
```

- Efficient frontier: minimise wᵀΣw for each target return; the max-Sharpe (tangency) point is the CI's risky mix, blended with cash to hit the persona's target volatility.
- Two-asset check: stocks 7%/16%, bonds 4%/6%, ρ = 0.1 → 60/40 gives 5.8% return at 10.1% risk.
- Weakness: tiny changes in μ swing weights a lot ("error maximisation"), which is why the PI model replaces it.

### 5.2 Black–Litterman — stable expected returns for the PI

```latex
\pi = \delta\,\Sigma w_{\text{mkt}}, \qquad \mu_{BL} = \big[(\tau\Sigma)^{-1} + P^\top\Omega^{-1}P\big]^{-1}\big[(\tau\Sigma)^{-1}\pi + P^\top\Omega^{-1}q\big]
```

π = returns implied by market weights (reverse optimisation, δ = risk aversion); q = views (from valuation models or the AI layer's Fed views); Ω = uncertainty of each view. Low confidence → views barely move the result.

### 5.3 Mean–CVaR with switching costs — used to form the PI

```latex
\max_{w,\,y,\,z}\ \frac{1}{S}\sum_s W_s(w) - \lambda\Big[\zeta + \frac{1}{(1-\alpha)S}\sum_s u_s\Big] - \sum_h C_h(y_h, z_h)
```

```latex
u_s \ge W^{\text{ref}} - W_s(w) - \zeta,\quad u_s \ge 0,\quad y_h \in [0,1],\ z_h \in \{0,1\},\ y_h \le z_h
```

W\_s = real after-tax wealth on scenario s; y\_h = share of holding h switched; z\_h = whether h is touched (fixed costs, minimum trade size); C\_h = exit fee + lot tax (piecewise-linear brackets) + spread + load. This is a mixed-integer linear programme (Rockafellar–Uryasev linearisation) solved with HiGHS. Constraints: caps by risk profile, account-transfer rules (rollover, conversion, 1035 only), liquidity gates, asset location (tax drag per class per account).

### 5.4 Other allocation models to test against

| Model | Formula | Why include |
| --- | --- | --- |
| Minimum variance | min wᵀΣw | Needs no return forecast |
| Risk parity | wᵢ (Σw)ᵢ = wⱼ (Σw)ⱼ for all i, j | Equal risk budget per asset |
| Hierarchical risk parity | Cluster on correlation, allocate down the tree | Robust when Σ is noisy |
| CRRA utility | max E\[ Σₜ βᵗ cₜ¹⁻ᵞ / (1−γ) \] | Retirement spending happiness; gives certainty-equivalent |
| Kelly (ceiling only) | f\* = (μ − r) / σ² | Upper bound on risky exposure; use ≤ half |
| Resampled frontier (Michaud) | Average weights over bootstrap re-estimates of μ, Σ | Shows which weights are stable |

### 5.5 The decision rule (CI vs PI vs RI)

```latex
NB(m, a) = \text{median}_s\big[W^{\text{at, real}}_{\text{PI}}(a,s) - W^{\text{at, real}}_{\text{CI}}(a,s)\big], \qquad m \in \text{models},\ a \in \{60, 70, 80, 90\}
```

Switch only if NB > 0 in at least 80% of models, the gain in certainty-equivalent spending clears a hurdle (e.g. 2%), and the probability of ruin is not higher; partial if only some holdings clear it; otherwise retain. Report the break-even year and the assumption that would flip the call.

## 6. Validation: proving the maths works

A model is only credible if it is tested on data it did not see, against simple alternatives, under stress, and with honest error bars. These are the tests the final engine runs before any verdict is shown.

| Test | How | Pass condition |
| --- | --- | --- |
| Walk-forward back-test | Build the portfolio with data up to year t only, hold for 1/3/5/10 years, roll t forward | No look-ahead; CI and PI share start dates |
| Bias controls | Include dead funds (survivorship), use point-in-time fees, lag data releases | Documented in the technical report |
| Sharpe difference test | Jobson–Korkie with Memmel correction, or bootstrap of the Sharpe difference | Report p-value; "no significant difference" is a valid result |
| Bootstrap confidence intervals | Resample years (block bootstrap), recompute every metric | Show 90% bands on wealth and ruin probability |
| Cross-model test | Score CI and PI under every scenario generator (GBM, bootstrap, GARCH, Heston, regimes, jumps) | Verdict holds in ≥ 80% of models |
| Historical stress | Replay 2000–02, 2008–09, 2020, 2022 (rates + inflation) starting at age 60 and at age 70 | Ruin and drawdown within persona limits |
| Hypothetical stress | Equity −40%, rates +3%, inflation 6% for 3 years, longevity to 100 | Shown as a table per strategy |
| Sensitivity (tornado) | Move each input ± one realistic step, re-run | List the inputs that flip the verdict |
| Calibration check | Simulated σ, skew, kurtosis, max drawdown vs history | Within tolerance for each asset class |
| Convergence | Monte Carlo error = σ\_estimate / √N; increase N until results move < 0.5% | 10,000 paths usually enough; report it |
| Reconciliation | Hand-calculate one persona's year-1 taxes, fees and RMD | Matches the engine to the dollar |

Model risk is reported, not hidden: every output lists the CMA version, the scenario model, the data window and the known limitations.

## 7. The 20 options and volatility strategies: what to use

Use 6 of the 20 as maths inside the risk model, borrow 3 more as concepts or warning signals, keep 2 for the annuity work later, and leave out the remaining 9. Those 9 are short-horizon trading strategies for options desks; recommending them to a retirement client would fail Reg BI suitability and is outside the problem statement. Their volatility maths, however, makes our scenario generator and risk signals sharper.

| # | Strategy (from the post) | Use? | How it enters our engine |
| --- | --- | --- | --- |
| 18 | GARCH vol forecasting | **Core** | Volatility clustering in PI paths; current-risk forecast (Section 1.6) |
| 19 | Stochastic vol models | **Core** | Heston paths for PI; later prices option-like annuity riders |
| 16 | Tail risk hedging | **Include** | Measure tails (CVaR, drawdown); hedge through allocation (Treasuries, 2–3 years cash buffer); price a protective put with Black–Scholes only to show its cost for a very conservative persona |
| 1 | Vol risk premium | **Signal only** | VRP = VIX²/100² − forecast realised variance; a large positive VRP marks calm regimes, negative marks stress → input to regime probabilities |
| 8 | Term structure carry | **Signal only** | VIX futures curve slope: contango = calm, backwardation = stress → regime input |
| 20 | ML vol "alpha" | **Forecasting only** | HAR-RV or gradient-boosted vol forecasts benchmarked against GARCH; never used to time markets |
| 5 | Variance swaps | Concept | Realised variance definition RV = Σ rₜ² used in metrics; no trading |
| 15 | Dynamic delta hedging | Later (annuities) | Needed to value and hedge guarantees in variable/indexed annuities |
| 6 | Vol surface arbitrage | Later (annuities) | Calibrating Heston to the option surface for rider pricing |
| 4, 7 | Correlation, skew trading | Signal at most | Implied correlation and skew as crisis indicators |
| 2, 3, 9–14, 17 | Gamma scalping, dispersion, VIX roll, put–call parity, box spread, conversion/reversal, market making, earnings vol, 0DTE selling | **No** | Trading strategies needing margin, daily management and options approval; unsuitable for this client |

The extra formulas the model needs from this list:

```latex
\text{HAR-RV:}\ \ RV_{t+1} = \beta_0 + \beta_d RV_t + \beta_w \overline{RV}^{(5)}_t + \beta_m \overline{RV}^{(22)}_t + \varepsilon_{t+1}, \qquad VRP_t = \Big(\tfrac{VIX_t}{100}\Big)^2 - E_t[RV_{t,t+30}]
```

```latex
\text{Black–Scholes put:}\ \ P = K e^{-rT}N(-d_2) - S\,N(-d_1), \quad d_{1,2} = \frac{\ln(S/K) + (r \pm \tfrac12\sigma^2)T}{\sigma\sqrt T}
```

## 8. Learning checklist for the build

Build the "Must" rows first: they are enough for a complete CI vs PI verdict on both products. "Should" rows make the PI model advanced; "Could" rows are extras if time allows.

| # | Topic | Section | Priority | Python tools | Engine output |
| --- | --- | --- | --- | --- | --- |
| 1 | Returns, real returns, volatility drag, TWR vs IRR | 1.1 | Must | numpy, pandas | Clean return series per asset class |
| 2 | Compounding, fee drag, PV, annuity factors | 1.2–1.3 | Must | numpy | Fee drag and PV helpers |
| 3 | Historical CMA + CAPM + Grinold–Kroner + bond yield model | 1.4 | Must | pandas | CMA file (simple and advanced) |
| 4 | Ledoit–Wolf covariance, EWMA | 1.5 | Must | scikit-learn | Σ for optimiser and risk |
| 5 | GBM and block-bootstrap Monte Carlo | 1.6 | Must | numpy | CI scenario set |
| 6 | GARCH(1,1) | 1.6 | Should | arch | PI vol clustering |
| 7 | Heston paths | 1.6 | Should | numpy (Euler, full truncation) | PI paths |
| 8 | Regime HMM on FRED data | 1.6 | Should | hmmlearn | Regime probabilities |
| 9 | Jumps, t-copula | 1.6 | Could | scipy | Crash and co-crash realism |
| 10 | Vasicek/CIR rates, AR(1) inflation | 1.6 | Should | numpy | Discount rates, COLA, real returns |
| 11 | Full risk-metric set incl. Cornish–Fisher VaR, CVaR, Ulcer | 2 | Must | numpy, scipy | Metrics table per strategy |
| 12 | Sharpe standard error, bootstrap bands | 2, 6 | Should | numpy | Confidence bands |
| 13 | NAV, share-class TCO, loads, CDSC | 3.1–3.2 | Must | — | Product cost model |
| 14 | Tax drag from distributions, basis tracking | 3.3 | Must | Owl tax module | After-tax fund returns |
| 15 | Tracking difference / error | 3.4 | Must | pandas | Index fund quality |
| 16 | Fama–French alpha, t-stat, style analysis (QP) | 3.5 | Should | statsmodels, cvxpy | Credible alpha, true exposure |
| 17 | Switching cost, lot selection, wash sales, break-even (Brent) | 3.7 | Must | scipy.optimize | Switching cost and break-even |
| 18 | Account after-tax values, Trad vs Roth | 4.1 | Must | Owl | After-tax wealth |
| 19 | Roth conversion bracket filling, IRMAA | 4.2 | Must | Owl (LP) | Conversion schedule |
| 20 | RMD table, 72(t) | 4.3 | Must | — | RMD path |
| 21 | Survival probabilities, annuity factors, Gompertz | 4.4 | Must | numpy | Life-contingent PVs |
| 22 | Lee–Carter mortality | 4.4 | Could | numpy (SVD) | Longevity risk |
| 23 | DB pension PV, joint & survivor, 417(e) lump sum, implied rate | 4.5 | Must | scipy.optimize | Lump sum vs annuity verdict |
| 24 | Funded ratio, surplus risk, LDI | 4.5 | Could | numpy | Pension-plan health |
| 25 | Social Security AIME/PIA, claiming adjustments, taxation | 4.6 | Must | Owl | Benefit stream, best claim age |
| 26 | Withdrawal rules (4%, guardrails, VPW, RMD, Owl LP) | 4.7 | Must | Owl, numpy | Spending paths, ruin probability |
| 27 | Mean–variance with caps (CI formation) | 5.1 | Must | cvxpy / PyPortfolioOpt | CI weights |
| 28 | Black–Litterman | 5.2 | Should | PyPortfolioOpt | PI expected returns |
| 29 | Mean–CVaR MILP with switching costs | 5.3 | Must | highspy / cvxpy | PI weights and switch fractions |
| 30 | Risk parity, HRP, CRRA, resampling | 5.4 | Could | Riskfolio-Lib | Robustness checks |
| 31 | Decision rule and break-even | 5.5 | Must | — | Switch / partial / retain |
| 32 | Walk-forward back-test, stress, sensitivity | 6 | Must | pandas | Validation tables |
| 33 | HAR-RV, VRP, VIX term-structure signals | 7 | Could | statsmodels | Regime inputs |

## Sources

2026 retirement figures

- [IRS: 401(k) limit increases to $24,500 for 2026, IRA limit to $7,500](https://www.irs.gov/newsroom/401k-limit-increases-to-24500-for-2026-ira-limit-increases-to-7500)
- [Foley: IRS 2026 retirement plan cost-of-living adjustments](https://www.foley.com/insights/publications/2025/11/better-late-than-never-irs-announces-2026-retirement-plan-cost-of-living-adjustm/)
- [Capital Group: IRS Uniform Lifetime Table](https://www.capitalgroup.com/advisor/account-resource-center/irs-uniform-lifetime-table.html)
- [IRS Notice 2026-65: segment rates and yield curve, September 2026](https://www.irs.gov/pub/irs-drop/n-26-65.pdf)
- [Mercer: IRS 2026 mortality tables for defined benefit plans (Notice 2025-40)](https://www.mercer.com/en-us/insights/law-and-policy/irs-releases-2026-mortality-tables-for-defined-benefit-plans/)
- [SSA: PIA formula bend points 2026](https://www.ssa.gov/oact/cola/piaformula.html)
- [SSA: automatically adjusted program amounts](https://www.ssa.gov/oact/cola/autoAdj.html)
- [CRS: Social Security benefit calculation overview (Jan 2026)](https://www.everycrsreport.com/files/2026-01-26_IF11747_a84fdbec3f2ccabeec199bc3415c38ca7b193001.html)
- [Motley Fool: 2.8% COLA for 2026](https://www.fool.com/retirement/2025/11/05/heres-the-maximum-possible-social-security-benefit/)

Fund data and earlier research

- [SSGA: ETFs vs mutual funds capital gains distributions, 2025](https://www.ssga.com/us/en/intermediary/insights/tax-efficiency-is-structural-etfs-continue-to-issue-fewer-capital-gains-than-mutual-funds)
- [Funds Research for a US Client](https://claude.ai/artifact/AcLHDpssVdT6cXFa4uqbmX) (switching-cost example, tax rules, risk figures)
- [Master Optimiser Engine spec](https://claude.ai/artifact/NPdHLaUdAEzAVmZAHudLRJ) (architecture, Owl, AI layer)
- [Owl: Optimal Wealth Lab](https://github.com/mdlacasse/Owl) (tax, Roth, RMD, Social Security and withdrawal optimisation)

Standard references for the models (textbook results, no 2026 figures)

- Markowitz (1952) portfolio selection; Sharpe (1964) CAPM; Black & Litterman (1992); Rockafellar & Uryasev (2000) CVaR optimisation; Ledoit & Wolf (2004) covariance shrinkage
- Fama & French (1993, 2015) factor models; Sharpe (1992) returns-based style analysis
- Bollerslev (1986) GARCH; Heston (1993) stochastic volatility; Merton (1976) jump diffusion; Corsi (2009) HAR-RV
- Yaari (1965) annuitisation; Lee & Carter (1992) mortality; Guyton & Klinger (2006) withdrawal guardrails; Grinold & Kroner (2002) expected returns
