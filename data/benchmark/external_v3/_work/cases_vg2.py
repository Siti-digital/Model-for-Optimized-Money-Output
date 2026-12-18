"""Further open firm white-paper households.
(1) Vanguard 'Principles for Retirement Income' (2026): the five in-body figure households (Figures 6-10), distinct from the
    appendix case studies already in cases_vendor.py (VG-001..005).
(2) Vanguard research note 'Claiming Social Security early: a spectrum of breakeven and longevity risks' (Feb 2025): Wally (single) and
    the Wanda-and-Wally couple, five scenarios.
(3) T. Rowe Price 'Tax-efficient withdrawal strategies' 2019 edition (Roger Young): Examples 1, 3a, 3b (Example 2 omitted: it is the
    2M/40% taxable household already covered by TP-001 with a 12% rather than 15% heirs' rate)."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

URL_VP = "https://corporate.vanguard.com/content/dam/corp/research/pdf/vanguard_principles_retirement_income.pdf"
URL_SS = "https://corporate.vanguard.com/content/dam/corp/research/pdf/claiming_social_security_early_spectrum_breakeven_longevity_risks.pdf"
URL_TP19 = "https://www.troweprice.com/content/dam/iinvestor/images/Whiteppr_TaxEfficientWith2019_03012019.pdf"
LIC = "(c) Vanguard; facts paraphrased, short quotes only"
STD = [A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW, A_STATE]
A_VG = ("A-alloc", "50% equity (30% EQ + 20% INTL), 50% bonds (35% BD + 15% INTLBD), same mix in every account",
        "Paper: static 50% equities (60% US/40% intl) and 50% bonds (70% US/30% intl). Stated. Holding 'international bonds (30% of the bond half)' now mapped to INTLBD (was proxy BD)")


def mix(total, account, basis_ratio=None):
    out = []
    eq, intl, bonds = round(total * .30), round(total * .20), round(total * .50)
    ibd = round(bonds * .30)  # international bonds = 30% of the bond half (paper: 70/30 US/intl bonds)
    for pid, v in (("EQ", eq), ("INTL", intl), ("BD", bonds - ibd), ("INTLBD", ibd)):
        out.append(acct(pid, v, account, None if basis_ratio is None else v * basis_ratio))
    return out


def VP(n, title, facts, pi, **kw):
    return case(f"VG-{n:03d}", "V3-VG-PRINCIPLES-FIG", family="VG", ctype="vendor_hypothetical", jur="US", date="2026-05-15",
                title="Vanguard Principles for Retirement Income, in-body figure household: " + title, url=URL_VP, facts=facts, pi=pi,
                publisher="Vanguard", planner="Vanguard (VFAM simulation)", licence=LIC, access="open (PDF)",
                notes="single hypothetical investor described only in a figure note (female, age given); same paper as VG-001..005 but a different household; "
                      "date = latest market-data date cited in the paper (2026-05-15); VCMM runs of 2026-02-28 for these figures; benefit figures are not quantified in text unless quoted",
                **kw)


def SS(n, title, facts, pi, **kw):
    return case(f"VG-{n:03d}", "V3-VG-SSCLAIM", family="VG", ctype="vendor_hypothetical", jur="US", date="2025-02-13",
                title="Vanguard research note, claiming Social Security early: " + title, url=URL_SS, facts=facts, pi=pi,
                publisher="Vanguard", planner="Vanguard (J. Passman, B. Wong, G. Harbron; VFAM simulation)", licence=LIC, access="open (PDF)",
                notes="hypothetical households; 2024 federal tax rates, flat 3.07% state tax; glide path 50/50 to 81, 45/55 to 86, 40/60 after (60/40 US/intl stocks, "
                      "70/30 US/intl bonds); median results over 10,000 VCMM scenarios as of 2024-08-31", **kw)


A_SSTAX = ("A-state", "State = TX with state_tax_rate 0.0307 (paper's flat 3.07% state tax; no state named)",
           "The paper assumes 3.07% state income tax without naming a state; the rate is carried, the state label is a placeholder")
A_SSALLOC = ("A-alloc", "50% equity (30% EQ + 20% INTL), 50% bonds (35% BD + 15% INTLBD) in every account (paper's glide path starts at 50/50 and stays there to age 81)",
             "Stated glide path, 60/40 US/international stocks and 70/30 US/international bonds. Holding 'international bonds (30% of the bond half)' now mapped to INTLBD (was proxy BD)")
A_SSRET = ("A-retire", "retirement_age = current age 60 (spending starts now, no earned income)",
           "Paper says spending is 80,000 a year with no current income and no wage; start of spending is not stated")
A_SSCLAIM = ("A-claim", "engine claim age set to the paper's top-ranked claiming age(s) for the scenario",
             "Paper ranks claiming ages; the highest-ranked combination is recorded as the source recommendation")
A_SSHEALTH = ("A-health", "horizon_age 95; health status (poor/average/excellent) not turned into a different horizon",
              "Paper varies life expectancy by health status but gives no numbers; the engine has one horizon")

NOTE_SPLIT = ("A-split", "401(k)/IRA treated as one pre-tax bucket per household where the paper gives one pre-tax figure", "Paper figure note")

CASES = [
    VP(6, "female, 67, SPIA for part of the portfolio (Figure 6)",
       {"age": 67, "sex": "female, retired", "traditional_ira": 300000, "taxable": 200000, "ss_annual": 14400,
        "spending_goal_real": 45000, "essential_needs": 36000, "withdrawal_need": "about 30,000/yr from the portfolio (6%)",
        "allocation": "static 50% equities / 50% bonds"},
       rec("Put the 300,000 traditional IRA (60% of the portfolio) into a single-premium immediate annuity at 6.95%; spending cuts spread over a longer period and "
           "about 70% of the initial spending target is kept at 100; after-tax wealth passes the no-annuity path around age 83",
           outcomes={"spia_premium": 300000, "annuitisation_rate": 0.0695, "share_of_spending_target_kept_at_100": 0.70, "wealth_crossover_age": 83},
           rationale_quotes=["annuities, when used strategically, may offer meaningful peace of mind"]),
       missing=["state", "taxable basis", "pre-annuity success rate"], completeness="complete",
       ci=eci("Vanguard Principles Fig 6: female 67 SPIA", 67, 67, 45000, mix(300000, "trad_ira") + mix(200000, "taxable"), ss=14400, ss_age=67),
       assumptions=[A_VG, A_BASIS] + STD,
       pmap=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", "")],
       stages={"3": "annuitise 60% of the portfolio", "6": "essential-spending floor 36,000"}),
    VP(7, "female, 66/67, work one more year (Figure 7)",
       {"age": "66 (retires at 66, or at 67 after one more year of work)", "sex": "female", "traditional_ira": 450000, "traditional_401k": 400000,
        "roth_ira": 200000, "taxable": 200000, "salary_final_year": 160000, "ss_monthly_at_fra": 1900,
        "spending_real": "65,000 if she retires at 66; 75,158 if she retires at 67", "pension": "present, amount not stated",
        "allocation": "static 50/50"},
       rec("Work one more year and retire at 67 instead of 66: sustainable spending rises from 65,000 to 75,158, about 15% more spending power",
           outcomes={"spending_retire_66": 65000, "spending_retire_67": 75158, "spending_power_gain": 0.15},
           rationale_quotes=["Working an extra year increases spending power in retirement"]),
       missing=["state", "pension amount (stated present, not quantified)", "taxable basis", "401(k) contribution rate"], completeness="partial",
       ci=eci("Vanguard Principles Fig 7: female 66 work one more year", 66, 66, 65000,
              mix(450000, "trad_ira") + mix(400000, "trad_401k") + mix(200000, "roth") + mix(200000, "taxable"), income=160000, ss=22800, ss_age=67),
       assumptions=[A_VG, ("A-pension", "pension ignored (0)", "Paper says pension income exists and is identical in both scenarios but gives no amount; ignoring it understates income"),
                    ("A-retire", "baseline retirement_age 66, spending 65,000; the recommended variant is retirement_age 67 with spending 75,158",
                     "Two scenarios in the paper; the baseline is recorded and the variant is the engine-comparison stage"),
                    ("A-ss", "FRA benefit 1,900 x 12 = 22,800, claimed at 67", "Stated monthly benefit 'claimed at FRA' (FRA is 67 for anyone born 1960 or later; at 66 she cannot be at FRA unless born 1959)"),
                    A_BASIS] + STD,
       stages={"7": "retire 66 vs 67 (retirement-age sensitivity, spending 65,000 vs 75,158)"}),
    VP(8, "female, 66, withdrawal order (Figure 8)",
       {"age": 66, "sex": "female, retired", "traditional_ira": 1000000, "roth_ira": 250000, "taxable": 750000, "ss_monthly_at_fra": 1900,
        "spending_real": 75000, "allocation": "static 50/50"},
       rec("Withdraw from taxable accounts first, then tax-deferred, Roth last, instead of pro rata; this cuts cumulative taxes paid by age 100 by about 14%",
           roth="withdrawal order taxable > tax-deferred > Roth", outcomes={"cumulative_tax_reduction_by_100": 0.14},
           rationale_quotes=["using a tax-efficient withdrawal order reduces cumulative taxes paid by age 100 by about 14%"]),
       missing=["state", "taxable basis"], completeness="complete",
       ci=eci("Vanguard Principles Fig 8: female 66 withdrawal order", 66, 66, 75000,
              mix(1000000, "trad_ira") + mix(250000, "roth") + mix(750000, "taxable"), ss=22800, ss_age=67),
       assumptions=[A_VG, ("A-ss", "FRA benefit 22,800 claimed at 67 (paper: 'claims Social Security at FRA' while retiring at 66)", "FRA for a person aged 66 now is 67, or 66 and 10 months if born in 1959; integer claim age used"),
                    A_BASIS] + STD,
       stages={"7": "taxable-first vs pro-rata withdrawal order"}),
    VP(9, "female, 62, threshold Roth conversions (Figure 9)",
       {"age": 62, "sex": "female, retiring at 62", "traditional_ira": 1500000, "taxable": 500000, "ss_monthly_at_fra": 1900,
        "spending_real": 65000, "allocation": "static 50/50"},
       rec("Convert traditional IRA to Roth every year from 62 until the long-term capital-gains rate on the taxable account reaches 15%; taxes are higher in the "
           "conversion years but cumulative-tax break-even is age 79 and after-tax wealth is higher from early on",
           roth="threshold Roth conversions from age 62 up to the 15% capital-gains bracket each year", outcomes={"cumulative_tax_breakeven_age": 79},
           rationale_quotes=["Many investors begin to see cumulative tax savings by around age 80"]),
       missing=["state", "taxable basis", "size of the wealth gain (figure only)"], completeness="complete",
       ci=eci("Vanguard Principles Fig 9: female 62 Roth conversions", 62, 62, 65000,
              mix(1500000, "trad_ira") + mix(500000, "taxable"), ss=22800, ss_age=67),
       assumptions=[A_VG, ("A-ss", "FRA benefit 22,800 claimed at 67", "Paper: claims at FRA, 1,900/month"), A_BASIS] + STD,
       stages={"2-4 plans": "Roth conversions to the 15% capital-gains bracket"}),
    VP(10, "female, 67, dynamic spending (Figure 10)",
       {"age": 67, "sex": "female, retired", "traditional_401k": 800000, "taxable": 200000, "ss_annual": 21080,
        "spending_goal_real": "65,000 (essential 50,000 + discretionary 15,000)", "allocation": "static 50/50"},
       rec("Use dynamic spending (annual increases capped at 5%, decreases capped at 2.5%) instead of a fixed real amount: avoids the steep cut at about 92 and keeps higher wealth to 100",
           outcomes={"fixed_spending_fails_age": 92, "cap_up": 0.05, "cap_down": 0.025},
           rationale_quotes=["annual increases capped at 5% and decreases capped at 2.5%"]),
       missing=["state", "taxable basis"], completeness="complete",
       ci=eci("Vanguard Principles Fig 10: female 67 dynamic spending", 67, 67, 65000,
              mix(800000, "trad_401k") + mix(200000, "taxable"), ss=21080, ss_age=67),
       assumptions=[A_VG, ("A-ss", "SS 21,080/yr treated as a benefit claimed at 67 (FRA benefit field)", "Stated annual benefit; claim age not stated, 67 (FRA) assumed"), A_BASIS] + STD,
       stages={"6": "spending floor 50,000 essential vs 65,000 goal; dynamic-spending rule is not an engine feature"}),
    # ---- Vanguard SS-claiming research note ----
    SS(11, "Wally, 60, single (no risk of outliving assets)",
       {"age": 60, "sex": "male, single", "assets": 4000000, "mix": "25% taxable / 50% traditional IRA / 25% Roth IRA",
        "pia_monthly": 4000, "annual_expenses": 80000, "median_life_expectancy": 86, "success_rate": "100%"},
       rec("Claim Social Security at 62 rather than 70: median wealth is higher until about 88 (breakeven 88, past his 86 life expectancy); worth a wealth equivalent of 60,000 (11 bp of return)",
           ss="claim at 62, not 70", outcomes={"wealth_equivalent_62_vs_70": 60000, "breakeven_age": 88, "median_wealth_at_90_claim_62": 6824000, "median_wealth_at_90_claim_70": 6865000},
           rationale_quotes=["delaying Social Security for a higher lifetime income offers little benefit"]),
       missing=["state", "taxable basis", "retirement age", "401(k) vs IRA split of the 50%"], completeness="complete",
       ci=eci("Vanguard SS-claiming Wally 60", 60, 60, 80000,
              mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"), ss=48000, ss_age=62,
              state_tax_rate=0.0307),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-ss", "FRA benefit 4,000 x 12 = 48,000 (PIA)", "Stated monthly PIA")],
       stages={"2-4 plans": "SS 62 vs 70 for a very safe household", "3": "50/50 glide path"}),
    SS(12, "Wanda and Wally, both 60 (Scenario 1, average health)",
       {"ages": "60 and 60", "sex": "married couple", "assets": 4000000, "mix": "25% taxable / 50% traditional IRA / 25% Roth IRA (as Wally)",
        "pia_monthly": "4,000 each", "annual_expenses": 80000, "health": "average, both"},
       rec("Both claim Social Security at 62: highest wealth equivalent, 107,000 versus both at 70 (next best Wanda 67 / Wally 62 at 104,000)",
           ss="both claim at 62", outcomes={"wealth_equivalent_vs_both_70": 107000}, rationale_quotes=["Both spouses claiming at age 62 provides the highest wealth equivalent"]),
       missing=["state", "taxable basis", "retirement age", "whether the 4M is the couple's total (text implies yes: 160,000 is '4% of 4,000,000')"], completeness="complete",
       ci=eci("Vanguard SS-claiming couple Scenario 1", 60, 60, 80000, mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"),
              filing="married_joint", ss=48000, ss_age=62, state_tax_rate=0.0307, spouse={"age": 60, "social_security_fra_benefit": 48000, "ss_claim_age": 62}),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_SSHEALTH, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-assets", "4,000,000 is the couple's total, same split as Wally", "Paper: Wanda 'shares the same financial attributes'; Scenario 5 says 160,000 is 4% of 4,000,000")],
       stages={"2-4 plans": "SS claiming for a couple, 9 combinations ranked in the paper"}),
    SS(13, "Wanda and Wally, both 60, excellent health (Scenario 2)",
       {"ages": "60 and 60", "sex": "married couple", "assets": 4000000, "mix": "25/50/25 taxable/traditional/Roth", "pia_monthly": "4,000 each",
        "annual_expenses": 80000, "health": "excellent, both (long life expectancy)"},
       rec("Longer life expectancy favours slightly later claiming: Wanda claims at FRA (67) and Wally at 62; wealth equivalent 84,000 versus both at 70",
           ss="Wanda 67, Wally 62", outcomes={"wealth_equivalent_vs_both_70": 84000}, rationale_quotes=["greater life expectancy"]),
       missing=["state", "taxable basis", "retirement age", "life-expectancy numbers"], completeness="complete",
       ci=eci("Vanguard SS-claiming couple Scenario 2", 60, 60, 80000, mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"),
              filing="married_joint", ss=48000, ss_age=62, state_tax_rate=0.0307, spouse={"age": 60, "social_security_fra_benefit": 48000, "ss_claim_age": 67}),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_SSHEALTH, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-assets", "4,000,000 is the couple's total", "As Scenario 1")],
       stages={"2-4 plans": "SS claiming with long-lived couple"}),
    SS(14, "Wanda 55 (excellent health) and Wally 60 (poor health) (Scenario 3)",
       {"ages": "Wanda 55, Wally 60", "sex": "married couple", "assets": 4000000, "mix": "25/50/25 taxable/traditional/Roth", "pia_monthly": "4,000 each",
        "annual_expenses": 80000, "health": "Wanda excellent, Wally poor"},
       rec("With Wally in poor health both claim at 62 again: wealth equivalent 104,000 versus both at 70 (next best 100,000)",
           ss="both claim at 62", outcomes={"wealth_equivalent_vs_both_70": 104000}, rationale_quotes=["results are similar to those seen in Scenario 1"]),
       missing=["state", "taxable basis", "retirement age", "life-expectancy numbers"], completeness="complete",
       ci=eci("Vanguard SS-claiming couple Scenario 3", 60, 60, 80000, mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"),
              filing="married_joint", ss=48000, ss_age=62, state_tax_rate=0.0307, spouse={"age": 55, "social_security_fra_benefit": 48000, "ss_claim_age": 62}),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_SSHEALTH, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-assets", "4,000,000 is the couple's total", "As Scenario 1"),
                    ("A-spouse", "Wally (60) is the primary person, Wanda (55) the spouse; retirement_age 60 for both", "Engine has one retirement age; a 55-year-old Wanda is treated as retired too")],
       stages={"2-4 plans": "SS claiming with a 5-year age gap and unequal health"}),
    SS(15, "Wanda 55 and Wally 60, lower benefits (Scenario 4: PIA 2,500 and 1,500)",
       {"ages": "Wanda 55, Wally 60", "sex": "married couple", "assets": 4000000, "mix": "25/50/25 taxable/traditional/Roth",
        "pia_monthly": "Wanda 2,500, Wally 1,500", "annual_expenses": 80000, "health": "Wanda excellent, Wally poor"},
       rec("Lower benefits make later claiming more valuable: Wanda claims at FRA (67), Wally at 62; but the wealth equivalent is only 24,000 versus both at 70",
           ss="Wanda 67, Wally 62", outcomes={"wealth_equivalent_vs_both_70": 24000}, rationale_quotes=["later claiming strategies are moving up in the rankings"]),
       missing=["state", "taxable basis", "retirement age", "life-expectancy numbers"], completeness="complete",
       ci=eci("Vanguard SS-claiming couple Scenario 4", 60, 60, 80000, mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"),
              filing="married_joint", ss=18000, ss_age=62, state_tax_rate=0.0307, spouse={"age": 55, "social_security_fra_benefit": 30000, "ss_claim_age": 67}),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_SSHEALTH, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-assets", "4,000,000 is the couple's total", "As Scenario 1"),
                    ("A-ss", "Wally FRA benefit 1,500 x 12 = 18,000; Wanda 2,500 x 12 = 30,000", "Stated PIAs")],
       stages={"2-4 plans": "SS claiming when benefits are smaller"}),
    SS(16, "Wanda 55 and Wally 60, spending doubled to 160,000 (Scenario 5)",
       {"ages": "Wanda 55, Wally 60", "sex": "married couple", "assets": 4000000, "mix": "25/50/25 taxable/traditional/Roth",
        "pia_monthly": "Wanda 2,500, Wally 1,500", "annual_expenses": 160000, "withdrawal_rate": "4% of 4,000,000", "health": "Wanda excellent, Wally poor"},
       rec("At 4% spending longevity risk matters: delay claiming; top strategy Wanda at 70 and Wally at 67 (wealth equivalent 13,000 versus both at 70; most strategies are worse than both at 70)",
           ss="Wanda 70, Wally 67", outcomes={"wealth_equivalent_vs_both_70": 13000}, rationale_quotes=["claiming strategies now favor delaying claiming"]),
       missing=["state", "taxable basis", "retirement age", "life-expectancy numbers"], completeness="complete",
       ci=eci("Vanguard SS-claiming couple Scenario 5", 60, 60, 160000, mix(1000000, "taxable") + mix(2000000, "trad_ira") + mix(1000000, "roth"),
              filing="married_joint", ss=18000, ss_age=67, state_tax_rate=0.0307, spouse={"age": 55, "social_security_fra_benefit": 30000, "ss_claim_age": 70}),
       assumptions=[A_SSALLOC, A_SSRET, A_SSCLAIM, A_SSTAX, A_BASIS, A_SSHEALTH, A_INFL, A_HEIR, A_RISK, A_LAW,
                    ("A-assets", "4,000,000 is the couple's total", "As Scenario 1"),
                    ("A-ss", "Wally FRA benefit 18,000; Wanda 30,000", "Stated PIAs")],
       stages={"2-4 plans": "SS claiming under 4% spending", "6": "withdrawal rate 4%"}),
]

# ---- T. Rowe Price 2019 edition ----
A_TPALLOC = ("A-alloc", "every account held in BAL (balanced fund); taxable cost basis as stated",
             "Paper assumes one constant return for all accounts (6% nominal per its appendix convention) and gives no stock/bond split; BAL is a neutral stand-in, not a source fact")
A_TP65 = ("A-claim", "both spouses retire and claim Social Security at 65 (paper: 'retirement (and Social Security claiming) at age 65'), SS split equally between spouses",
          "Stated; split is the modeller's")


def TP(n, title, facts, pi, notes="", **kw):
    return case(f"TP-{n:03d}", "V3-TP-WITHDRAWAL-2019", family="TP", ctype="vendor_hypothetical", jur="US", date="2019-03-01",
                title="T. Rowe Price tax-efficient withdrawal strategies (2019 edition), " + title, url=URL_TP19, facts=facts, pi=pi,
                publisher="T. Rowe Price", planner="Roger Young, CFP (T. Rowe Price)", licence="(c) T. Rowe Price; facts paraphrased, short quotes only",
                access="open (PDF)", notes=(notes + "; " if notes else "") + "2019 edition of the paper behind TP-001..004; tax law of 2019 (standard deduction after 2018 changes); retirement at 65, 30 years, "
                                           "same return for all accounts, federal tax only; appendix Fig. 7 gives the numbers", **kw)


CASES += [
    TP(5, "Example 1: couple 65/65, 750k, bracket-filling (modest income)",
       {"ages": "65 and 65, 30-year retirement", "portfolio": 750000, "mix": "10% taxable (75% basis) / 60% tax-deferred / 30% Roth",
        "spending_after_tax": 65000, "ss_gross": 29000, "heirs_tax_rate": 0.12, "pre_retirement_income_memo": 100000},
       rec("Fill the 0% ordinary-income bracket with tax-deferred distributions each year and take the rest from Roth or taxable; no federal income tax at all; portfolio lasts 31.6 years "
           "versus 29.8 under conventional order (+6%); heirs get 19,000-63,000 more after tax if death is at 80-95",
           roth="spread tax-deferred distributions to fill the 0% bracket; remainder from Roth/taxable (no conversions)",
           outcomes={"portfolio_years": 31.6, "portfolio_years_conventional": 29.8, "federal_tax_saved": 35000}, rationale_quotes=["fill up a low tax bracket"]),
       missing=["state", "asset allocation", "return/inflation inputs differ from engine"], completeness="complete",
       ci=eci("T. Rowe Price 2019 Example 1 couple 65", 65, 65, 65000, [acct("BAL", 75000, "taxable", 56250), acct("BAL", 450000, "trad_ira"), acct("BAL", 225000, "roth")],
              filing="married_joint", infl=0.03, heir=0.12, ss=14500, ss_age=65, spouse={"age": 65, "social_security_fra_benefit": 14500, "ss_claim_age": 65}),
       assumptions=[A_TPALLOC, A_TP65, ("A-heir", "heir_tax_rate 0.12", "Fig. 7 stated"), ("A-infl", "inflation 3%", "Paper"), A_HORIZON, A_STATE, A_RISK, A_LAW],
       stages={"2-4 plans": "SS at 65", "7": "bracket-filling withdrawal order, low income"}),
    TP(6, "Example 3a: couple 65/65, 2.5M, heirs at 10% (Roth first)",
       {"ages": "65 and 65, 30-year retirement", "portfolio": 2500000, "mix": "50% taxable (25% basis) / 40% tax-deferred / 10% Roth",
        "spending_after_tax": 140000, "ss_gross": 50000, "heirs_tax_rate": 0.10, "pre_retirement_income_memo": 250000},
       rec("Heirs' rate (10%) is below the couple's: do not rush to drain the tax-deferred account; use Roth plus taxable liquidations early to keep gains untaxed, then Roth rather than elective "
           "tax-deferred draws after RMDs; portfolio lasts 46.4 years (+2%), heirs +5% at 95, federal tax 252,000 (16% lower)",
           roth="Roth distributions early and after RMDs; leave tax-deferred to low-bracket heirs; no conversions",
           outcomes={"portfolio_years": 46.4, "heirs_after_tax_at_95": 1228000, "federal_tax": 252000}, rationale_quotes=["we aren't in a hurry to drain the tax-deferred account"]),
       missing=["state", "asset allocation"], completeness="complete",
       ci=eci("T. Rowe Price 2019 Example 3a couple 65", 65, 65, 140000, [acct("BAL", 1250000, "taxable", 312500), acct("BAL", 1000000, "trad_ira"), acct("BAL", 250000, "roth")],
              filing="married_joint", infl=0.03, heir=0.10, ss=25000, ss_age=65, spouse={"age": 65, "social_security_fra_benefit": 25000, "ss_claim_age": 65}),
       assumptions=[A_TPALLOC, A_TP65, ("A-heir", "heir_tax_rate 0.10", "Fig. 7 stated"), ("A-infl", "inflation 3%", "Paper"), A_HORIZON, A_STATE, A_RISK, A_LAW],
       notes="close sibling of TP-003 (same portfolio, SS 50k vs 54k, heirs 10% vs 28%); kept because the recommendation reverses",
       stages={"7": "withdrawal order when heirs' rate is lower than the couple's"}),
    TP(7, "Example 3b: couple 65/65, 2.5M, heirs at 24% (tax-deferred first)",
       {"ages": "65 and 65, 30-year retirement", "portfolio": 2500000, "mix": "50% taxable (25% basis) / 40% tax-deferred / 10% Roth",
        "spending_after_tax": 140000, "ss_gross": 50000, "heirs_tax_rate": 0.24, "pre_retirement_income_memo": 250000},
       rec("Heirs' rate (24%) exceeds the couple's: take untaxed gains early, fill the 10% bracket with tax-deferred draws, then shift to tax-deferred draws once RMDs push income above the "
           "capital-gains threshold, and keep Roth and taxable assets for heirs; portfolio +2%, heirs +7% at 95, federal tax 290,000 (3% lower)",
           roth="deplete tax-deferred first after untaxed-gain years; preserve Roth and taxable for high-bracket heirs",
           outcomes={"portfolio_years": 46.6, "heirs_after_tax_at_95": 1169000, "federal_tax": 290000}, rationale_quotes=["preserves Roth and taxable assets for the highly taxed heirs"]),
       missing=["state", "asset allocation"], completeness="complete",
       ci=eci("T. Rowe Price 2019 Example 3b couple 65", 65, 65, 140000, [acct("BAL", 1250000, "taxable", 312500), acct("BAL", 1000000, "trad_ira"), acct("BAL", 250000, "roth")],
              filing="married_joint", infl=0.03, heir=0.24, ss=25000, ss_age=65, spouse={"age": 65, "social_security_fra_benefit": 25000, "ss_claim_age": 65}),
       assumptions=[A_TPALLOC, A_TP65, ("A-heir", "heir_tax_rate 0.24", "Fig. 7 stated"), ("A-infl", "inflation 3%", "Paper"), A_HORIZON, A_STATE, A_RISK, A_LAW],
       notes="close sibling of TP-003 and TP-006 (heirs 24% vs 28% / 10%)",
       stages={"7": "withdrawal order when heirs' rate exceeds the couple's"}),
]
