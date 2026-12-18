"""Firm / vendor worked households (white papers, sample plans). Hypothetical households with stated facts and the firm's
recommended strategies. Vanguard 'Principles for retirement income' (2026) case studies 1-5 (pages 35-45)."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

URL_VG = "https://corporate.vanguard.com/content/dam/corp/research/pdf/vanguard_principles_retirement_income.pdf"
LIC = "(c) Vanguard; facts paraphrased, short quotes only"
STD = [A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW, A_STATE]
A_VGALLOC = ("A-alloc", "50% equity (30% EQ + 20% INTL), 50% bonds all BD, same mix in every account",
             "Paper: static 50% equities (60% US/40% international) and 50% bonds (70% US/30% international); the engine has no international-bond product so all bonds map to BD")


def VG(n, title, date_page, facts, pi, **kw):
    cid = f"VG-{n:03d}"
    return case(cid, "V3-VG-PRINCIPLES", family="VG", ctype="vendor_hypothetical", jur="US", date="2026-05-15",
                title="Vanguard Principles for Retirement Income, case study: " + title, url=URL_VG, facts=facts, pi=pi,
                publisher="Vanguard", planner="Vanguard (VFAM simulation)", licence=LIC, access="open (PDF)",
                notes="hypothetical households 'inspired by' RAND HRS survey data; date = latest market-data date cited (2026-05-15); "
                      "household facts rounded in text, unrounded in the figure notes (used here)", **kw)


CASES = [
    VG(1, "Noel, 59, single pre-retiree", "p36-37",
       {"age": 59, "marital": "single male", "salary": 49572, "k401_traditional": 37586, "taxable": 18724, "retire_age": 67,
        "ss": "1,717/month at FRA (about 20,600/yr)", "spending_real": "35,353 (essential 28,282 + discretionary 7,071)",
        "allocation": "static 50% equities (60% US/40% intl), 50% bonds (70% US/30% intl)"},
       rec("Work two years longer, delay Social Security two years (to 69), and use dynamic spending after 72; essential spending then covered to 95 instead of failing by 75",
           ss="claim at 69 instead of 67 (FRA)", outcomes={"essential_spending_met_to_age": 95, "baseline_essential_fails_at_age": 75},
           roth=None, rationale_quotes=["Delaying Social Security locks in a higher amount of inflation-protected income"]),
       missing=["state", "401(k) contribution rate", "taxable basis"], completeness="complete",
       ci=eci("Vanguard Noel 59", 59, 67, 35353, [acct("EQ", 11276, "trad_401k"), acct("INTL", 7517, "trad_401k"), acct("BD", 18793, "trad_401k"),
              acct("EQ", 5617, "taxable"), acct("INTL", 3745, "taxable"), acct("BD", 9362, "taxable")], income=49572, ss=20604, ss_age=67),
       assumptions=[A_VGALLOC, ("A-contrib", "401(k) contribution 0", "Paper gives projected savings of 120,000 at 67 but no contribution rate; 0 understates saving"),
                    ("A-ss", "FRA benefit 1,717 x 12 = 20,604", "Stated monthly benefit at FRA"), A_BASIS] + STD,
       stages={"2-4 plans": "SS 67 vs 69, retire 67 vs 69", "3": "static 50/50"}),
    VG(2, "Raj and Rani, both 58 (Roth conversions and withdrawal order)", "p38-39",
       {"ages": "58 and 58", "marital": "married", "combined_salary": 185383, "k401_traditional": 287448, "taxable": 176594, "retire_age": 67,
        "ss_combined": "5,254/month at FRA both (about 63,000/yr)", "spending_real": 85142, "allocation": "static 50/50 as case 1"},
       rec("Convert tax-deferred assets to Roth each year up to the top of the 24% federal bracket (starting immediately); withdraw taxable first, then tax-deferred, Roth last; "
           "saves about 66,000 of tax by 90 and 200,000 by 100; after-tax wealth +150,000 at 100",
           ss="both claim at FRA (baseline, not changed)", roth="threshold Roth conversions to top of 24% bracket; withdrawal order taxable > tax-deferred > Roth",
           outcomes={"tax_saving_by_90": 66000, "tax_saving_by_100": 200000, "wealth_gain_at_100": 150000},
           rationale_quotes=["Drawing from taxable accounts first allows tax-advantaged assets to grow for a longer period of time"]),
       missing=["state", "401(k) contributions", "split of SS between spouses", "taxable basis"], completeness="complete",
       ci=eci("Vanguard Raj and Rani 58", 58, 67, 85142, [acct("EQ", 86234, "trad_401k"), acct("INTL", 57490, "trad_401k"), acct("BD", 143724, "trad_401k"),
              acct("EQ", 52978, "taxable"), acct("INTL", 35319, "taxable"), acct("BD", 88297, "taxable")], filing="married_joint", income=185383,
              ss=31524, ss_age=67, spouse={"age": 58, "social_security_fra_benefit": 31524, "ss_claim_age": 67}),
       assumptions=[A_VGALLOC, ("A-ss", "5,254 x 12 = 63,048 split equally between spouses", "Split not stated"),
                    ("A-contrib", "401(k) contribution 0", "Not stated (paper projects 1.2M at 67 so saving is positive); 0 understates accumulation"), A_BASIS] + STD,
       stages={"2-4 plans": "Roth conversions to the 24% bracket", "7": "taxable-first withdrawal order"}),
    VG(3, "Susan, 75, retired single (SPIA)", "p40-41",
       {"age": 75, "marital": "single, retired", "savings": 119000, "tax_deferred": 37000, "taxable_and_other": 82000, "ss": 20000,
        "spending_real": "29,000 (essential 24,000)", "withdrawal_need": "9,400/yr (8%)", "allocation": "static 50/50 as case 1 (assumed from the other cases)"},
       rec("Convert the tax-deferred savings into a single-premium immediate annuity and use dynamic spending; essential spending covered to 100+ vs failing by 90",
           roth=None, outcomes={"essential_spending_met_to_age": 100, "wealth_gain_at_100": 35000},
           rationale_quotes=["Purchasing an annuity provides extra guaranteed income to support essential spending needs later in life"]),
       missing=["allocation for this case not shown in the text I extracted", "exact spending", "taxable basis"], completeness="partial",
       ci=eci("Vanguard Susan 75", 75, 75, 29000, [acct("EQ", 11100, "trad_ira"), acct("INTL", 7400, "trad_ira"), acct("BD", 18500, "trad_ira"),
              acct("EQ", 24600, "taxable"), acct("INTL", 16400, "taxable"), acct("BD", 41000, "taxable")], db={"annual_benefit": 20000, "start_age": 75, "cola": True}),
       assumptions=[A_VGALLOC, ("A-ss", "SS 20,000/yr in payment, modelled as a COLA DB stream from 75", "Already claiming; engine claim ages stop at 70"),
                    ("A-split", "tax-deferred 37,000; remaining 82,000 taxable", "Paper: 119,000 of which 37,000 tax-deferred; other accounts not itemised"), A_BASIS] + STD,
       pmap=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", "")], stages={"3": "annuitize the IRA", "6": "essential-spending floor"}),
    VG(4, "Pete and Pate, both 72, retired (SPIA + home equity)", "p42-43",
       {"ages": "72 and 72", "marital": "married, retired", "traditional_ira": 159405, "taxable": 198602, "ss_combined": 36441, "ss_survivor": 24909,
        "spending_real": "55,806 (essential 44,645); reduced 15% if one dies", "withdrawal_need": "20,000/yr (5.4%)", "allocation": "static 50/50 as case 1"},
       rec("Put the entire traditional IRA into a joint SPIA at a 6.83% annuitisation rate, tap home equity for about 15,000/yr of extra income, and use dynamic spending; "
           "wealth about 130,000 higher at 100",
           outcomes={"spia_rate": 0.0683, "home_equity_income": 15000, "wealth_gain_at_100": 130000},
           rationale_quotes=["Tap into home equity. Using home equity can generate additional income of $15,000 each year"]),
       missing=["state", "home value", "taxable basis"], completeness="complete",
       ci=eci("Vanguard Pete and Pate 72", 72, 72, 55806, [acct("EQ", 47822, "trad_ira"), acct("INTL", 31881, "trad_ira"), acct("BD", 79702, "trad_ira"),
              acct("EQ", 59581, "taxable"), acct("INTL", 39720, "taxable"), acct("BD", 99301, "taxable")], filing="married_joint",
              db={"annual_benefit": 36441, "start_age": 72, "cola": True}, spouse={"age": 72, "social_security_fra_benefit": 0, "ss_claim_age": 70}),
       assumptions=[A_VGALLOC, ("A-ss", "SS 36,441 combined modelled as a COLA DB stream; survivor drop to 24,909 not modelled", "Already claiming; one DB stream only"), A_BASIS] + STD,
       pmap=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", ""), ("Home equity conversion mortgage (HECM)", "pi", None, "reverse mortgage", "")],
       stages={"3": "annuitize 159k IRA", "6": "spending floor with survivor cut"}),
    VG(5, "John and Jane, both 68, retired (Roth conversions, withdrawal order)", "p44-45",
       {"ages": "68 and 68", "marital": "married, retired", "traditional_ira": 1809646, "taxable": 3258999, "ss_combined": 26654, "ss_survivor": 17498,
        "spending_real": 123584, "withdrawal_need": "97,000/yr (1.9%)", "allocation": "static 50/50 as case 1"},
       rec("Convert tax-deferred assets to Roth up to the top of the 24% federal bracket starting immediately; withdraw taxable first, then tax-deferred, Roth last",
           roth="threshold Roth conversions to top of 24% bracket; taxable > tax-deferred > Roth",
           rationale_quotes=["Converting assets to Roth may result in higher taxes earlier on but reduces the taxes paid over John and Jane's lifetime"]),
       missing=["state", "taxable basis", "quantified benefit (see Figure 17)"], completeness="complete",
       ci=eci("Vanguard John and Jane 68", 68, 68, 123584, [acct("EQ", 542894, "trad_ira"), acct("INTL", 361929, "trad_ira"), acct("BD", 904823, "trad_ira"),
              acct("EQ", 977700, "taxable"), acct("INTL", 651800, "taxable"), acct("BD", 1629500, "taxable")], filing="married_joint",
              db={"annual_benefit": 26654, "start_age": 68, "cola": True}, spouse={"age": 68, "social_security_fra_benefit": 0, "ss_claim_age": 70}),
       assumptions=[A_VGALLOC, ("A-ss", "SS 26,654 combined modelled as a COLA DB stream; survivor 17,498 not modelled", "Paper says they already collect it; one DB stream only"), A_BASIS] + STD,
       stages={"2-4 plans": "Roth conversions with 3.26M taxable", "7": "taxable-first withdrawal order"}),

]

URL_TP = "https://www.troweprice.com/content/dam/iinvestor/planning-and-research/Insights/tax-efficient-withdrawal-strategies.pdf"
A_TPALLOC = ("A-alloc", "every account held in BAL (balanced fund); taxable cost basis as stated",
             "Paper assumes one constant 6% pre-tax return for all accounts and gives no stock/bond split; BAL is the neutral stand-in, not a source fact")
A_TPSS = ("A-ss", "SS benefits at FRA as stated, split equally between spouses where the paper says 'similar'", "Paper: similar amounts for each spouse")
A_TPHEIR = ("A-heir", "heir_tax_rate set to the paper's heirs' marginal rate", "Stated per scenario")


def TP(n, title, facts, pi, **kw):
    cid = f"TP-{n:03d}"
    return case(cid, "V3-TP-WITHDRAWAL", family="TP", ctype="vendor_hypothetical", jur="US", date="2025-11-01",
                title="T. Rowe Price, tax-efficient retirement withdrawal strategies, " + title, url=URL_TP, facts=facts, pi=pi,
                publisher="T. Rowe Price", planner="Roger Young, CFP (T. Rowe Price Thought Leadership)",
                licence="(c) T. Rowe Price; facts paraphrased, short quotes only", access="open (PDF)",
                notes="paper scenarios 1-4 (Fig. 7 appendix); web version dated Nov 2025, PDF assumes retirement Jan 2026; "
                      "constant 6% return, 3% inflation, federal tax only (no state)", **kw)


CASES += [
    TP(1, "scenario 1: couple 65/65, 2M, spend 120k (focus on lifetime, not legacy)",
       {"ages": "65 and 65, plan to 95", "portfolio": 2000000, "mix": "40% taxable (cost basis 25%) / 50% tax-deferred / 10% Roth",
        "spending_after_tax": 120000, "ss_at_fra": "46,600 combined", "heirs_tax_rate": 0.15},
       rec("Both claim Social Security at 70; use tax-deferred distributions before Social Security, then taxable (no tax on gains) or a Roth/tax-deferred mix; "
           "no Roth conversions; saves 35,000 of lifetime federal tax (18%) and leaves 106,000 (10%) more after-tax to heirs",
           ss="both claim at 70", roth="no conversions; TDA-first before SS, then taxable or Roth/TDA mix",
           outcomes={"federal_tax_saving": 35000, "heirs_after_tax_gain": 106000}, rationale_quotes=["both spouses claim Social Security at age 70"]),
       missing=["state", "asset allocation", "return/inflation differ from engine"], completeness="complete",
       ci=eci("T. Rowe Price scenario 1 couple 65", 65, 65, 120000, [acct("BAL", 800000, "taxable", 200000), acct("BAL", 1000000, "trad_ira"), acct("BAL", 200000, "roth")],
              filing="married_joint", infl=0.03, heir=0.15, ss=23300, ss_age=70, spouse={"age": 65, "social_security_fra_benefit": 23300, "ss_claim_age": 70}),
       assumptions=[A_TPALLOC, A_TPSS, A_TPHEIR, ("A-spend", "spending 120,000 is after-tax per the paper; engine's annual_spending_real is also after-tax", "Same definition"),
                    ("A-horizon", "horizon_age 95", "Paper: both live to 95"), ("A-infl", "inflation 3%", "Paper"), A_STATE, A_RISK, A_LAW],
       stages={"2-4 plans": "SS 70 vs earlier", "7": "withdrawal order with 25%-basis taxable"}),
    TP(2, "scenario 2: single woman 66, 600k (limit the tax torpedo)",
       {"age": 66, "marital": "single (born Dec 1959), plan to 90", "portfolio": 600000, "mix": "17% taxable (100,000; basis 80,000) / 75% tax-deferred (450,000) / 8% Roth (50,000)",
        "spending_after_tax": 60000, "ss_at_fra": 30000, "heirs_tax_rate": 0.20},
       rec("Claim Social Security at 70; do 123,000 of Roth conversions inside the 12% bracket over the first three years before claiming; then tax-deferred plus SS, "
           "then tax-deferred plus Roth once RMDs start (no federal income tax after); saves 36,000 of tax (54%), +22,000 (23%) to heirs",
           ss="claim at 70", roth="Roth conversions totalling 123,000 within the 12% bracket in years 1-3",
           outcomes={"federal_tax_saving": 36000, "heirs_after_tax_gain": 22000}, rationale_quotes=["Roth conversions within the 12% bracket over the first three years, before she claims Social Security"]),
       missing=["state", "asset allocation"], completeness="complete",
       ci=eci("T. Rowe Price scenario 2 single 66", 66, 66, 60000, [acct("BAL", 100000, "taxable", 80000), acct("BAL", 450000, "trad_ira"), acct("BAL", 50000, "roth")],
              horizon=90, infl=0.03, heir=0.20, ss=30000, ss_age=70),
       assumptions=[A_TPALLOC, A_TPHEIR, ("A-horizon", "horizon_age 90", "Paper: 24 years in retirement from 66"), ("A-infl", "inflation 3%", "Paper"), A_STATE, A_RISK, A_LAW],
       stages={"2-4 plans": "Roth conversions in the 12% bracket before SS at 70", "6": "SS tax torpedo"}),
    TP(3, "scenario 3: couple 65/65, 2.5M, spend 140k (heirs in a higher bracket)",
       {"ages": "65 and 65, plan to 95", "portfolio": 2500000, "mix": "50% taxable (cost basis 25%) / 40% tax-deferred / 10% Roth", "spending_after_tax": 140000,
        "ss_at_fra": "54,000 combined", "heirs_tax_rate": 0.28},
       rec("Both claim at 70; before that use taxable plus tax-deferred distributions up to the top of the 10% bracket, then proportional draws keeping the 12% bracket; deplete the "
           "tax-deferred account before death and leave taxable assets for step-up; heirs get 169,000 (12%) more after tax",
           ss="both claim at 70", roth="no conversions; deplete tax-deferred before death, preserve taxable for step-up", outcomes={"heirs_after_tax_gain": 169000},
           rationale_quotes=["draw down their TDA assets before death"]),
       missing=["state", "asset allocation"], completeness="complete",
       ci=eci("T. Rowe Price scenario 3 couple 65", 65, 65, 140000, [acct("BAL", 1250000, "taxable", 312500), acct("BAL", 1000000, "trad_ira"), acct("BAL", 250000, "roth")],
              filing="married_joint", infl=0.03, heir=0.28, ss=27000, ss_age=70, spouse={"age": 65, "social_security_fra_benefit": 27000, "ss_claim_age": 70}),
       assumptions=[A_TPALLOC, A_TPSS, A_TPHEIR, ("A-horizon", "horizon_age 95", "Paper: 30 years"), ("A-infl", "inflation 3%", "Paper"), A_STATE, A_RISK, A_LAW],
       stages={"2-4 plans": "SS 70", "7": "TDA-depletion order with heirs at 28%"}),
    TP(4, "scenario 4: couple 66/63, 2.5M, spend 159k (survivor's tax situation)",
       {"ages": "husband 66, wife 63; planning horizons 14 and 27 years", "portfolio": 2500000, "mix": "16% taxable (basis 90%) / 80% tax-deferred / 4% Roth",
        "spending_after_tax": 159000, "ss_at_fra": "husband 33,600, wife 18,000", "heirs_tax_rate": 0.20},
       rec("Husband claims at 70, wife at 65.5; execute 327,000 of Roth conversions while both are alive so the widow has a Roth/tax-deferred mix and avoids higher rates and Medicare surcharges; "
           "federal tax down 174,000 (30%), heirs +138,000 (57%)",
           ss="husband 70, wife 65.5", roth="Roth conversions totalling 327,000 while both alive", outcomes={"federal_tax_saving": 174000, "heirs_after_tax_gain": 138000},
           rationale_quotes=["Execute large Roth conversions while both spouses are alive"]),
       missing=["state", "asset allocation", "which horizon belongs to which spouse (read as 66->80 husband, 63->90 wife)"], completeness="complete",
       ci=eci("T. Rowe Price scenario 4 couple 66/63", 66, 66, 159000, [acct("BAL", 400000, "taxable", 360000), acct("BAL", 2000000, "trad_ira"), acct("BAL", 100000, "roth")],
              horizon=93, filing="married_joint", infl=0.03, heir=0.20, ss=33600, ss_age=70, spouse={"age": 63, "social_security_fra_benefit": 18000, "ss_claim_age": 65}),
       assumptions=[A_TPALLOC, A_TPHEIR, ("A-horizon", "horizon_age 93 for the husband so the younger wife reaches 90", "Paper: 14 and 27 retirement years (husband to 80, wife to 90)"),
                    ("A-claim", "wife's claim age rounded from 65.5 to 65", "Engine claim ages are integers"), ("A-infl", "inflation 3%", "Paper"), A_STATE, A_RISK, A_LAW],
       stages={"2-4 plans": "SS 70 / 65.5, Roth conversions of 327k", "6": "survivor tax bracket"}),
]
