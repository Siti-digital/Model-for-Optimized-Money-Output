"""external_v4 cases: RIJ (Retirement Income Journal 'On the Case' series), Money 2017, equicurious, Kiplinger Wealth Wise,
investgrape blog, Financial Field Notes blog, earlyretirementadvice blog."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_STATE


def mix(total, account, eq=0.6, bond="BD"):
    e = round(total * eq)
    return [acct("EQ", e, account), acct(bond, round(total) - e, account)]


# IG-002 taxable account: 620,000 at 72% equity = 446,400; 160,000 of it is one legacy stock; basis 420,000 of 620,000 stated
_B = 420000 / 620000
MIX_IG2_TAXABLE = [acct("EQ", 286400, "taxable", round(286400 * _B)), acct("STK_GENERIC", 160000, "taxable", round(160000 * _B)),
                   acct("BD", 173600, "taxable", round(173600 * _B))]

LIC_RIJ = "(c) RIJ Publishing LLC; facts paraphrased, short quotes only"
RIJ_CASE = "https://retirementincomejournal.com/article/this-couple-needs-your-advice/"
URL_AL = {
    "W": "https://retirementincomejournal.com/article/on-the-case-an-income-plan-from-relias/",
    "O": "https://retirementincomejournal.com/article/on-the-case-jim-otar-answers-our-income-challenge/",
    "L": "https://retirementincomejournal.com/article/on-the-case-tips-ladder-qlac-heloc-income-security/",
    "F": "https://retirementincomejournal.com/article/on-the-case-a-solution-from-retirement-nextgen/",
    "A": "https://retirementincomejournal.com/article/on-the-case-income-from-a-certified-used-annuity/",
}
AL_FACTS = {"household": "Andrew 64 and Laura 63, self-employed professionals (psychotherapists); combined earned income 303,000 (AGI 200,000) plus 27,600 rent on a second home; both plan to work to about 70 (Laura part-time now)",
            "savings": "about 1.24 million (about 1.0 million tax-deferred incl. SEP-IRAs, rest taxable); homes worth 1.23 million and 435,000, both mortgaged",
            "pension": "Laura 585/month from 65 (lump-sum option 85,000)",
            "ss": "combined about 60,000/yr if both claim at FRA, 81,000 if both claim at 70",
            "goal": "140,000 real pre-tax retirement income (gap 50,000-70,000/yr from savings), 500,000 legacy per child, travel, sons' graduate school; long-term-care insurance held",
            "note": "real couple, names changed; asset-by-account table in the original is an image and not readable"}
AL_ASSUME = [("A-spend", "annual_spending_real = 140,000 (the couple's stated real PRE-tax income target)", "Stated as pre-tax income; the engine takes it as spending (tax is then charged again)"),
             ("A-split", "tax-deferred 1,000,000 (trad_ira) and taxable 240,000 (1.24M less 1.0M)", "RIJ text: 'about $1 million in tax-deferred accounts' and 1.24M total; exact split is an image"),
             ("A-ss", "FRA benefit 30,000/yr each (60,000 combined at FRA split equally); claim ages per source plan", "Individual benefits not stated; combined FRA figure halved"),
             ("A-pension", "Laura's 7,020/yr (585 x 12) as a no-COLA DB from primary's age 66 (Laura 65)", "Engine db_pension start_age is on the primary's age scale"),
             ("A-income", "annual_income 303,000 (combined 2016 earnings), retirement_age 70 (Andrew); rent 27,600 and contributions not modelled", "Source gives stop ages for each spouse but only one retirement age fits the engine"),
             ("A-state", "State = TX (not stated), state_tax_rate 0", "Source gives no state")]


def AL(n, key, adv, title, pub_date, pi, eq_now, alloc_note, spouse_claim, extra_missing=(), pmap=(), claim=70):
    ci = eci(f"RIJ Andrew & Laura ({adv})", 64, 70, 140000, mix(1000000, "trad_ira", eq_now) + mix(240000, "taxable", eq_now),
             filing="married_joint", income=303000, ss=30000, ss_age=claim,
             spouse={"age": 63, "social_security_fra_benefit": 30000, "ss_claim_age": spouse_claim},
             db={"annual_benefit": 7020, "start_age": 66, "cola": False})
    return case(f"RIJ-{n:03d}", f"V4-RIJ-AL-{key}", family="RIJ", ctype="professional_real_anonymised", jur="US", date=pub_date,
                title=f"Retirement Income Journal 'On the Case': Andrew and Laura (64/63), solution by {adv}", url=URL_AL[key] + " ; " + RIJ_CASE,
                facts=dict(AL_FACTS), pi=pi, missing=["state", "exact account split", "current allocation (sources differ: 60/40 in one, 65% equity in another)", "individual SS benefits", *extra_missing],
                completeness="partial", ci=ci,
                assumptions=AL_ASSUME + [("A-alloc", alloc_note, "Source describes the current mix only loosely"), A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
                publisher="Retirement Income Journal (RIJ Publishing)", planner=adv, licence=LIC_RIJ, access="open (article text; tables are images)",
                notes="same household as RIJ-001..005; one planner each; annuity/DIA/SPIA/FIA purchases are part of several plans and have no engine product",
                pmap=list(pmap), stages={"3": "published equity share for the same household differs by planner (30% to 100% of the non-annuitised portfolio)"})


ALLOC_6040 = "current portfolio 60% EQ / 40% BD in every account (one source calls it 'balanced', another 60/40)"
CASES = [
    AL(1, "W", "Mark Warshawsky (ReLIAS)", "", "2017-07-20",
       rec("Buy SPIAs at 70 (288,000 for Andrew and 330,000 for Laura, plus small annual SPIA purchases to 85/82), put the remaining retirement portfolio 100% in equities and draw 7.5% of its balance a year; keep real estate and taxable assets in reserve",
           alloc={"Equities (share of the portfolio remaining after the SPIA purchases)": 100},
           outcomes={"spia_andrew": 288000, "spia_laura": 330000, "withdrawal_rate": 0.075, "income_andrew_at_70_pretax": 90000, "income_laura_at_70_pretax": 110000},
           quotes=["The remaining retirement portfolio should be allocated 100% to equities."],
           ss="not a recommendation: model assumes each spouse's SS (36,000/yr at 70) starts at 70"),
       0.6, ALLOC_6040, 70, pmap=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", ""), ("Global equities", "pi", "EQ", "equity", "")]),
    AL(2, "O", "Jim Otar (RetirementOptimizer)", "", "2017-08-03",
       rec("No annuity needed ('green zone'); hold a balanced portfolio of 58% equities, 39% bonds and 3% cash, rebalanced annually; withdraw 50,000/yr; cut spending by 15,000/yr or sell the home at 85, or work to 74-75",
           alloc={"equities": 58, "bonds": 39, "cash": 3}, outcomes={"withdrawal": 50000, "spending_cut_option": 15000, "sell_home_age": 85},
           quotes=["His analyses are based on a portfolio of 58% equities, 39% bonds and 3% cash, with annual rebalancing to that allocation."],
           ss="no claim-age advice; model uses combined SS 72,000/yr"),
       0.6, ALLOC_6040, 70, extra_missing=["SS claim ages (engine claim age 70 is an assumption)"]),
    AL(3, "L", "Mike Lonier (Lonier Financial Advisory)", "", "2017-08-10",
       rec("Cut essential spending by 33,000; floor of TIPS/CD/bond ladder (about 54.7%), 30% global equity ETF (372,000) if a 300,000 HECM line is set up, 10% joint QLAC starting at 80, 5.3% cash; Andrew claims SS at 70 and Laura at 66 (plan assumption)",
           alloc={"global equity ETF": 30, "bonds / TIPS ladder / CDs": 54.7, "deferred annuity (QLAC)": 10, "cash": 5.3},
           outcomes={"equity_amount": 372000, "qlac": 124000, "portfolio_life_years": 32, "hecm_line": 300000},
           quotes=["Based on a 30% equity, 54.7% bond, 10% deferred annuity and 5.3% cash portfolio"],
           ss="Andrew 70, Laura 66 (stated plan assumption)"),
       0.6, "current portfolio 60/40 (source: '60/40 stock/bond allocation')", 66,
       pmap=[("Global equity ETF", "pi", "WORLD", "equity", ""), ("TIPS ladder", "pi", "TIPS", "bond", ""), ("Qualified longevity annuity contract (QLAC)", "pi", None, "income annuity", "")]),
    AL(4, "F", "Robert Fourman (Acuity Financial, Retirement NextGen)", "", "2017-08-17",
       rec("Annuitise 467,000 into a joint deferred income annuity (about 2,900/month from 70/69), raise the equity allocation to 80% from the current 65%, keep withdrawals under 4%, both delay Social Security until they stop working",
           alloc={"equities": 80, "fixed income": 20}, outcomes={"dia_premium": 467000, "dia_income_per_month": 2900, "guaranteed_income_share": 0.8},
           quotes=["Fourman recommended that they raise their equity allocation to 80% from the current 65%.",
                   "Andrew and Laura should each delay Social Security benefits until they stop working in order to maximize their benefits."],
           ss="both delay until they stop working (Andrew about 70, Laura about 69)"),
       0.65, "current portfolio 65% EQ / 35% BD (source: 'from the current 65%')", 69,
       pmap=[("Deferred income annuity (DIA)", "pi", None, "income annuity", "")]),
    AL(5, "A", "Bryan Anderson / Nathaniel Pulsifer (AnnuityStraightTalk, DCF Exchange)", "", "2017-09-14",
       rec("Put 40% of qualified savings into annuities (368,000 deferred period-certain secondary-market annuity paying 3,500/month for 180 months from 2023, 150,000 fixed indexed annuity), remaining 746,000 in equities: overall about 60% equities / 40% safe money",
           alloc={"equities": 60, "safe money (secondary-market annuity + fixed indexed annuity)": 40},
           outcomes={"sma_premium": 368000, "fia_premium": 150000, "equities_amount": 746000},
           quotes=["This will give them an overall allocation of about 60% equities and 40% “safe money.”"],
           ss="Andrew works to 70 'to maximize his Social Security benefit' (plan assumption); SS 81,000 combined"),
       0.6, ALLOC_6040, 70,
       pmap=[("Secondary-market annuity (period certain)", "pi", None, "income annuity", ""), ("Fixed indexed annuity (no rider)", "pi", None, "fixed annuity", "")]),
]

# ---- Knestors (RIJ 2018) ----
KN_FACTS = {"household": "M.T. Knestors (real, anonymous): husband 66 (claims SS in about four years, then part-time consultant about 2,000/month), wife 60 already retired",
            "assets": "about 755,000 (wife's 403(b) 222,000; the rest split pre-tax and taxable; taxable about 226,000 from the planner's 170,000 + 56,000)",
            "ss": "combined about 4,000/month (United Income article)", "home": "about 300,000, mortgage paid off by 2021",
            "spending": "7,000/month (essential 4,000, discretionary 1,000, health 1,000, misc and taxes 1,000) per the United Income article",
            "note": "the first (Golden) article's client table is an image; 403(b) and spending taken from the second article about the same couple"}
KN_ASSUME = [("A-split", "403(b) 222,000 trad_401k; other pre-tax 307,000 trad_ira; taxable 226,000", "403(b) stated; taxable inferred from Golden's 170,000 + 56,000; IRA is the remainder of 755,000"),
             ("A-alloc", "current allocation 60% EQ / 40% BD (not stated: 'shorn of specific asset allocations')", "Client data was sent without allocations"),
             ("A-ss", "household SS 48,000/yr treated as the primary's benefit at claim age 70, so FRA benefit = 48,000/1.32 = 36,364; spouse 0", "Only a combined figure is stated; no spouse benefit separated"),
             ("A-spend", "annual_spending_real = 84,000 (7,000/month)", "From the United Income article for the same couple"),
             ("A-income", "annual_income 0; husband's consulting (24,000/yr after 70) and the planned annuitisation not modelled", "Pre-70 earnings not stated"),
             ("A-state", "State = TX (not stated), state_tax_rate 0", "Source gives no state")]


def KN(n, key, adv, url, date, pi, pmap, miss):
    ci = eci(f"RIJ Knestors ({adv})", 66, 70, 84000, mix(222000, "trad_401k", .6) + mix(307000, "trad_ira", .6) + mix(226000, "taxable", .6),
             filing="married_joint", ss=36364, ss_age=70, spouse={"age": 60, "social_security_fra_benefit": 0, "ss_claim_age": 67})
    return case(f"RIJ-{n:03d}", f"V4-RIJ-KN-{key}", family="RIJ", ctype="professional_real_anonymised", jur="US", date=date,
                title=f"Retirement Income Journal case study: the M.T. Knestors (66/60, 755,000), plan by {adv}", url=url, facts=dict(KN_FACTS), pi=pi,
                missing=["state", "current allocation", "individual SS benefits", "client table (image)", *miss], completeness="partial", ci=ci,
                assumptions=KN_ASSUME + [A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW], publisher="Retirement Income Journal (RIJ Publishing)", planner=adv,
                licence=LIC_RIJ, access="open (article text; tables are images)", notes="same couple in RIJ-006 and RIJ-007; two planners", pmap=pmap,
                stages={"3": "published equity share applies to part of the portfolio only"})


CASES += [
    KN(6, "GOLDEN", "Jerry Golden (Golden Retirement)", "https://retirementincomejournal.com/article/on-the-case-plan-for-a-couple-with-750k/", "2018-09-27",
       rec("Income-allocation plan: 132,500 QLAC (25% of each spouse's IRA) paying from 85; remaining pre-tax savings of about 400,000 in a 50% stock / 50% bond portfolio for systematic withdrawals; about 170,000 of taxable savings in dividend stocks (part high-quality corporate bonds); 56,000 in a joint inflation-adjusted SPIA; 75% of savings stays liquid",
           alloc={"stocks (of the ~400,000 pre-tax withdrawal portfolio only)": 50, "bonds (of the same portfolio)": 50},
           outcomes={"qlac": 132500, "pretax_portfolio": 400000, "dividend_stocks": 170000, "spia": 56000, "liquid_share": 0.75},
           quotes=["Golden recommended putting the remaining pre-tax savings of about $400,000 in a 50% stocks/50% bond portfolio"], ss="none (husband claims in four years as already planned)"),
       [("Qualified longevity annuity contract (QLAC)", "pi", None, "income annuity", ""), ("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", ""),
        ("Dividend-paying stocks", "pi", "DIV", "equity", "")], ["overall equity share (only the 400,000 portion is stated)"]),
    KN(7, "UI", "Davey Quinn (United Income)", "https://retirementincomejournal.com/article/a-retirement-income-plan-from-unitedincome/", "2018-11-15",
       rec("Annuitise the wife's 222,000 403(b) (about 1,400/month, inflation-adjusted) and invest the remaining 533,000 at 56% stock / 43% bond; no 4% rule or buckets; 99% chance the portfolio lasts; net worth about 2.5 million by 2050",
           alloc={"stocks (of the 533,000 remaining after annuitising the 403(b))": 56, "bonds": 43}, outcomes={"annuitised_403b": 222000, "annuity_income_per_month": 1400, "success_probability": 0.99, "projected_wealth_2050": 2500000},
           quotes=["56% stock/43% bond allocation"], ss="none"),
       [("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", ""), ("Stock / bond funds", "pi", "EQ", "equity", "")], []),
]

# ---- Money (2017) Jacobsons ----
CASES.append(case(
    "MJ-001", "V4-MONEY-RETIRE-EARLY", family="MJ", ctype="real_anonymised", jur="US-NV", date="2017-03-28",
    title="Money: three families plan to retire early; Bob (49) and Teresa (50) Jacobson, Las Vegas (planner Judy McNary, CFP)",
    url="https://money.com/how-to-retire-early/",
    facts={"household": "Bob 49 (union program director) and Teresa 50 (IT manager), Las Vegas, no kids", "income": 230000, "financial_assets": 840000, "home_equity": 460000,
           "goal": "retire at 55 on 100,000 to 120,000/yr (excluding mortgage); planner: fine at 100,000, odds nearly 90%", "pension": "Bob qualifies for two pensions from 55: one about 50% of his current income, a smaller one about 25% of salary if taken at 60 (5%/yr penalty before)",
           "allocation_now": "90% equities", "ss": "amount not stated; planner says wait until FRA 67"},
    pi=rec("Scale back from 90% equities to 60% stock / 40% fixed income (large/small US, international, REITs, short and intermediate bonds); work one more year; delay the smaller pension to 60; hold off Social Security until 67; decide on survivor benefit",
           alloc={"stocks": 60, "fixed income": 40}, ss="wait until FRA 67", outcomes={"success_probability_at_100k": 0.9, "worst_year_60_40": -0.25, "worst_year_90_plus": -0.40},
           quotes=["She suggests a 60% stock/40% fixed-income mix", "the couple should hold off tapping Social Security benefits until they reach the full retirement age of 67"]),
    missing=["account types", "pension amounts", "Social Security amounts", "state tax"], completeness="partial",
    ci=eci("Money Jacobson 49/50 NV (2017)", 49, 55, 100000, mix(840000, "trad_401k", .9, "BD"), filing="married_joint", state="NV", income=230000, ss=0, ss_age=67,
           spouse={"age": 50, "social_security_fra_benefit": 0, "ss_claim_age": 67}),
    assumptions=[("A-split", "all 840,000 in one trad_401k bucket at 90% EQ / 10% BD", "Accounts not split in the article; 90% equities stated"),
                 ("A-ss", "SS 0 (not stated); claim age 67 per planner", "Placeholder so the engine runs; SS amounts missing"),
                 ("A-pension", "pensions ignored (amounts unstated: Bob's salary not given)", "Understates income"),
                 ("A-spend", "annual_spending_real 100,000 (planner's budget)", "Stated"), ("A-state", "NV (no state income tax), rate 0", "Residence stated"), A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
    publisher="Money (Time Inc. / Money Group)", planner="Judy McNary, CFP (Boulder)", licence="(c) Money; facts paraphrased, short quotes only", access="open",
    pmap=[], stages={"3": "90% -> 60/40 five years before retirement", "6": "pension timing (penalty 5%/yr)"},
    notes="publication date from page metadata (2017-03-28); article mentions saving 'in 2019' for another family, so figures are from that era"))

# ---- equicurious ----
URL_EC = "https://equicurious.com/learn/financial-planning/retirement-planning/retirement-income-case-studies"
LIC_EC = "(c) equicurious.com; facts paraphrased, short quotes only"
EC_NOTE = "illustrative (names stated to be fictional, 'the math is real'); one article, three households"


def EC(n, title, facts, pi, ci, miss, assumptions, pmap=(), stages=None):
    return case(f"EC-{n:03d}", "V4-EQUICURIOUS-CASES", family="EC", ctype="professional_hypothetical", jur="US", date="2025-12-22", title="equicurious retirement income case studies: " + title,
                url=URL_EC, facts=facts, pi=pi, missing=miss, completeness="partial", ci=ci, assumptions=assumptions + [A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW, A_STATE],
                publisher="equicurious.com", planner="equicurious (editorial, no named planner)", licence=LIC_EC, access="open", notes=EC_NOTE, pmap=list(pmap), stages=stages or {})


CASES += [
    EC(1, "the Hendersons (both 65, 800,000)",
       {"ages": "65 and 65, retiring together", "assets": "800,000 (60% traditional IRA, 40% taxable)", "ss": "2,500/month each at FRA 67", "spending": 72000, "pension": "none", "home": "paid off"},
       rec("Claim Social Security at 65 (13.3% reduction, 4,580/month combined) rather than wait to 67: portfolio withdrawals only 17,040/yr (2.1%); Roth conversions of 20,000-30,000/yr from 65 to 72",
           ss="both claim at 65", roth="Roth conversions 20,000-30,000/yr between 65 and 72", outcomes={"ss_combined_annual": 54960, "withdrawal": 17040, "withdrawal_rate": 0.021, "breakeven_age": 80},
           quotes=["Why They Claim Early (And Why It’s Defensible)"]),
       eci("equicurious Hendersons 65", 65, 65, 72000, mix(480000, "trad_ira", .6) + mix(320000, "taxable", .6), filing="married_joint", ss=30000, ss_age=65,
           spouse={"age": 65, "social_security_fra_benefit": 30000, "ss_claim_age": 65}),
       ["current allocation", "state"], [("A-alloc", "current allocation 60% EQ / 40% BD (not stated)", "Placeholder; no allocation advice in the case")], stages={"4": "SS 65 vs 67"}),
    EC(2, "the Patels (62 and 60, 2,000,000)",
       {"ages": "62 and 60, both retiring now", "assets": "2,000,000 (50% traditional 401(k)/IRA, 30% Roth, 20% taxable)", "pension": "Mr. Patel 2,500/month from 65", "ss": "6,000/month combined at FRA 67", "spending": 120000},
       rec("Bridge to 67 (portfolio withdrawals 120,000 at 62-64, 90,000 at 65-66) then claim at 67; withdraw taxable first, convert traditional IRA to Roth aggressively 62-66; consider the higher earner delaying to 70 if healthy",
           ss="both claim at 67 in the base plan; higher earner could delay to 70 for survivor benefit (conditional)", roth="taxable first, Roth conversions 62-66",
           outcomes={"guaranteed_income_share": 0.85}, quotes=["One spouse could delay Social Security to 70 for a maximum survivor benefit"]),
       eci("equicurious Patels 62/60", 62, 62, 120000, mix(1000000, "trad_401k", .6) + mix(600000, "roth", .6) + mix(400000, "taxable", .6), filing="married_joint", ss=36000, ss_age=67,
           spouse={"age": 60, "social_security_fra_benefit": 36000, "ss_claim_age": 67}, db={"annual_benefit": 30000, "start_age": 65, "cola": False}),
       ["current allocation", "individual SS benefits", "state"],
       [("A-alloc", "current allocation 60% EQ / 40% BD (not stated)", "Placeholder; no allocation advice"), ("A-ss", "3,000/month each (6,000 combined split equally), both at 67", "Only the combined figure is stated"),
        ("A-pension", "2,500/month = 30,000/yr no-COLA from primary's age 65", "Stated pension start 65")], stages={"4": "SS 67 vs 70 for the higher earner"}),
    EC(3, "the Garcias (both 65, 400,000)",
       {"ages": "65 and 65, retiring now", "assets": "400,000 (80% traditional IRA, 20% taxable)", "ss": "4,000/month combined at FRA 67", "mortgage": "650/month", "spending": 54000, "pension": "none"},
       rec("Claim Social Security at 65 (3,680/month, withdrawals 9,840 = 2.5%); pay off the mortgage with 78,000; part-time work for two or three years; hold 35% stock / 45% bond / 10% cash / 10% international",
           alloc={"US stock": 35, "bonds": 45, "cash": 10, "international stock": 10}, ss="both claim at 65", outcomes={"ss_annual_at_65": 44160, "withdrawal": 9840, "mortgage_payoff": 78000},
           quotes=["A 35% stock / 45% bond / 10% cash / 10% international allocation protects against catastrophic losses", "They pick Option A (and it’s the right call for their situation)"]),
       eci("equicurious Garcias 65", 65, 65, 54000, mix(320000, "trad_ira", .6) + mix(80000, "taxable", .6), filing="married_joint", ss=24000, ss_age=65,
           spouse={"age": 65, "social_security_fra_benefit": 24000, "ss_claim_age": 65}),
       ["current allocation", "state"],
       [("A-alloc", "current allocation 60% EQ / 40% BD (not stated)", "Placeholder; the recommended mix is the published one"), ("A-ss", "2,000/month each at FRA 67 (4,000 combined split equally)", "Combined figure stated"),
        ("A-mortgage", "mortgage 650/month is inside the 54,000 spending figure; not modelled separately", "Engine has no mortgage field in this persona")],
       pmap=[("US stock / bond / cash / international funds", "pi", "EQ", "equity", "")], stages={"3": "recommended 45% equity, 45% bonds, 10% cash"}),
]

# ---- Kiplinger Wealth Wise ----
CASES += [
    case("KW-001", "V4-KIP-WW-75", family="KW", ctype="reader_question_expert_panel", jur="US", date="2026-08-10",
         title="Kiplinger Wealth Wise: 75-year-old couple, 1.5 million and pensions, is a 60/40 portfolio too risky?",
         url="https://www.kiplinger.com/retirement/asset-allocation/is-a-60-40-portfolio-too-aggressive-when-youre-in-your-seventies",
         facts={"ages": "both 75; one retired, the other still working", "net_worth": 1500000, "allocation_now": "about 60% stocks / 40% bonds and CDs; 10% of the portfolio in one momentum tech stock",
                "income": "both will have fairly generous pensions plus Social Security (amounts not given)", "other": "no debt, modest lifestyle, one has long-term-care cover"},
         pi=rec("Panel: a 60% stock mix is generally reasonable when pensions and Social Security cover expenses; reduce the 10% single-stock concentration gradually; the tax (RMD/IRMAA) and long-term-care gaps matter more than the allocation",
                alloc={"stocks": 60, "fixed income": 40}, outcomes={"single_stock_sell_down": 150000},
                quotes=["A portfolio that's 60% stocks is generally reasonable"]),
         missing=["spending", "pension and SS amounts", "account types", "state"], completeness="partial",
         ci=eci("Kiplinger WW 75/75 60-40", 75, 75, 60000, [acct("EQ", 750000, "trad_ira"), acct("STK_GENERIC", 150000, "trad_ira"), acct("BD", 600000, "trad_ira")], filing="married_joint", ss=0, ss_age=70,
                spouse={"age": 75, "social_security_fra_benefit": 0, "ss_claim_age": 70}),
         assumptions=[("A-split", "1.5M treated as the investable portfolio, all trad_ira at 60/40 (the 10% single stock carved out of the 60% equity)", "Question says net worth about 1.5M; advisers treat it as a 1.5M portfolio"),
                      ("A-map", "holding 'one momentum tech stock' (10% of portfolio, $150,000) now mapped to STK_GENERIC (was proxy EQ)", "Company unnamed: generic single-stock product, CAPM on the average of 31 large-cap US stocks (data/universe/benchmark_added.json); 'CDs' within the 40% fixed income share not itemised, kept in BD"),
                      ("A-spend", "spending 60,000 (4% of 1.5M), SS and pensions 0", "Not stated; placeholder so the engine runs - result not comparable to a real plan"), A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
         publisher="Kiplinger (Future US)", planner="expert panel (Nathaniel Tilton; Matthew Gaffey; Walsh)", licence="(c) Kiplinger; facts paraphrased, short quotes only", access="open",
         notes="endorsement of the existing 60/40 mix rather than a change; engine inputs largely assumed - low weight", pmap=[]),
    case("KW-002", "V4-KIP-WW-41M", family="KW", ctype="reader_question_expert_panel", jur="US", date="2026-04-03",
         title="Kiplinger: couple just retired at 67 with 4.1 million, husband wants half in stocks",
         url="https://www.kiplinger.com/retirement/should-we-invest-50-percent-of-our-retirement-portfolio-in-stocks",
         facts={"age": "67, couple just retired", "assets": 4100000, "allocation_wanted": "husband: 50% stocks; wife: lower", "illustration": "4% rule gives 164,000/yr"},
         pi=rec("Expert: a 40% to 60% stock allocation is common and not overly risky with a disciplined structure; keeping 50% in stocks can be entirely reasonable with an income plan and safety buffers",
                alloc={"stocks": 50, "bonds and cash": 50}, quotes=["keeping 50% in stocks can be entirely reasonable"]),
         missing=["spending", "account types", "Social Security", "state"], completeness="partial",
         ci=eci("Kiplinger 67 4.1M 50-50", 67, 67, 164000, mix(4100000, "trad_ira", .5), filing="married_joint", ss=0, ss_age=67, spouse={"age": 67, "social_security_fra_benefit": 0, "ss_claim_age": 67}),
         assumptions=[("A-split", "4.1M all trad_ira at 50/50", "Accounts not stated; 50% is the husband's wish"), ("A-spend", "spending 164,000 = the article's 4% illustration; SS 0", "Not stated; placeholder"), A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
         publisher="Kiplinger (Future US)", planner="Michael Boggiano (expert quoted)", licence="(c) Kiplinger; facts paraphrased, short quotes only", access="open",
         notes="range 40-60% endorsed, 50% named as reasonable; engine inputs largely assumed - low weight", pmap=[]),
]

# ---- blogs ----
CASES += [
    case("IG-001", "V4-INVESTGRAPE-MD", family="IG", ctype="professional_hypothetical", jur="US", date="2026-08-20",
         title="investgrape blog case study: Mark (64) and Dana (62), 1.5 million, delay Social Security and convert to Roth",
         url="https://alexanderenewman.wixsite.com/investgrape/post/retirement-planning-case-study-for-500k-5m-households-a-1-5m-plan-for-taxes-irmaa-and-income",
         facts={"ages": "Mark 64 (retires 65), Dana 62 (retires now)", "assets": "taxable 520,000; traditional 720,000; Roth 160,000; cash 100,000", "spending": "95,000/yr after tax", "ss": "FRA benefit Mark 3,200/month, Dana 2,200/month at 67",
                "allocation_now": "about 70% stock / 30% bonds plus 100,000 cash", "note": "anonymized, 'realistic', no pension, MFJ"},
         pi=rec("Plan B: Mark delays Social Security to 70, Dana claims at 67; convert 60,000-90,000/yr to Roth until 70 while managing IRMAA; spend taxable and cash first; two risk postures tested (keep 70/30, or 60/40 with an 18-24 month cash/short-bond buffer) - the post does not name a winner",
                alloc=None, ss="Mark 70, Dana 67 (Plan B)", roth="Roth conversions 60,000-90,000/yr from Mark's retirement until 70, IRMAA-aware",
                quotes=["Mark delays to 70.", "Dana claims at 67."]),
         missing=["recommended stock share (two postures tested, none chosen)", "state", "401(k)/IRA split", "taxable basis"], completeness="partial",
         ci=eci("investgrape Mark & Dana", 64, 65, 95000, mix(520000, "taxable", .7) + mix(720000, "trad_ira", .7) + mix(160000, "roth", .7) + [acct("CASH", 100000, "taxable")],
                filing="married_joint", ss=38400, ss_age=70, spouse={"age": 62, "social_security_fra_benefit": 26400, "ss_claim_age": 67}),
         assumptions=[("A-alloc", "70% EQ / 30% BD of the 1.4M invested plus 100,000 cash in taxable", "Stated 70/30 plus 100,000 cash"), ("A-ss", "FRA 3,200 x 12 = 38,400 (Mark, claims 70); 2,200 x 12 = 26,400 (Dana, claims 67)", "Stated at 67"),
                      ("A-spend", "95,000 is after-tax spending; engine treats annual_spending_real as given", "Stated after tax"), A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
         publisher="InvestGrape (advisor blog)", planner="Alexander Newman (blog author)", licence="(c) author; facts paraphrased, short quotes only", access="open",
         notes="templated marketing blog (same Mark/Dana names recur in sibling posts with different numbers); treat as low confidence", pmap=[]),
    case("IG-002", "V4-INVESTGRAPE-ME", family="IG", ctype="professional_hypothetical", jur="US", date="2026-08-12",
         title="investgrape blog case study: Mark (63) and Elena (62), 1.9 million, work one more year, delay to 70, reset to 60/40",
         url="https://www.investgrape.com/post/retirement-planning-case-study-900k-2-8m-households-when-don-t-retire-yet-saves-taxes-irmaa-a",
         facts={"ages": "Mark 63, Elena 62, both retiring now in the first draft", "assets": "taxable 620,000 (basis 420,000); traditional 1,050,000; Roth 180,000; cash 50,000", "spending": "120,000/yr after tax",
                "allocation_now": "72% stock / 28% bonds and cash; about 160,000 in one legacy stock", "note": "no pension, MFJ, paid-off home"},
         pi=rec("Coordinated plan: work one more year, both delay Social Security to 70, measured Roth conversions, taxable first; reduce equity from about 72/28 to 60/40 with 18-24 months of spending in cash and short-term bonds and cut the single-stock concentration",
                alloc={"stocks": 60, "bonds and cash": 40}, ss="both delay to 70", roth="measured Roth conversions in the bridge years; taxable account first",
                quotes=["We moved from roughly 72/28 toward 60/40 and reduced the single-stock concentration."]),
         missing=["Social Security benefit amounts", "state", "401(k)/IRA split"], completeness="partial",
         ci=eci("investgrape Mark & Elena", 63, 64, 120000, MIX_IG2_TAXABLE + mix(1050000, "trad_ira", .72) + mix(180000, "roth", .72) + [acct("CASH", 50000, "taxable")],
                filing="married_joint", ss=0, ss_age=70, spouse={"age": 62, "social_security_fra_benefit": 0, "ss_claim_age": 70}),
         assumptions=[("A-retire", "retirement_age 64 (the coordinated plan: Mark works one more year)", "Stated"), ("A-ss", "SS benefit amounts not stated (post gives early-claim figures only); FRA benefit 0 placeholder, claim 70", "Missing"),
                      ("A-basis", "taxable cost basis 420,000 of 620,000 total (stated), spread pro rata over the taxable holdings; cash basis = value", "Stated for the taxable account only"),
                      ("A-map", "holding 'about 160,000 in one legacy stock' (taxable) now mapped to STK_GENERIC (was proxy EQ)", "Company unnamed: generic single-stock product, CAPM on the average of 31 large-cap US stocks (data/universe/benchmark_added.json); the 72% equity share is kept, with the 160,000 carved out of the taxable equity"), A_STATE, A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW],
         publisher="InvestGrape (advisor blog)", planner="Alexander Newman (blog author)", licence="(c) author; facts paraphrased, short quotes only", access="open",
         notes="templated marketing blog; SS amounts missing so the engine SS is a zero placeholder - low confidence", pmap=[]),
    case("FFN-001", "V4-FFN-SSALLOC", family="FFN", ctype="professional_hypothetical", jur="US", date="2024-11-01",
         title="Financial Field Notes (Alex Voorhees): Jim and Jane, 64, how Social Security claiming age changes asset allocation",
         url="https://blueberry-magnolia-szxw.squarespace.com/financial-field-notes/how-your-social-security-claiming-age-influences-asset-allocation",
         facts={"ages": "Jim and Jane both 64, retiring this year", "assets": 1500000, "spending": 120000, "ss": "58,792/yr total if claimed at 64; larger if delayed to 70",
                "needs": "285,000 from investments over 5 years if claim now; 600,000 if wait to 70"},
         pi=rec("A planner-led preliminary plan waits on Social Security for a few years; if they wait to 70 the mix is 60% stocks / 40% conservative in the early (bridge) years versus 81/19 if they claim at 64; later (age 71-75) 97/3 versus 83/17",
                alloc={"stocks (bridge years, waiting to 70)": 60, "conservative funds (bridge years)": 40}, ss="wait until 70 (preliminary plan)",
                outcomes={"alt_mix_if_claim_at_64": "81% stocks / 19% conservative", "later_mix_wait_to_70": "97% stocks / 3% conservative"},
                quotes=["they were more conservative early (60% stocks, 40% conservative vs. 81% stocks, 19% conservative funds)"]),
         missing=["account types", "current allocation", "state", "date of year of publication (Nov 1; 2024 inferred from the neighbouring post)"], completeness="partial",
         ci=eci("Voorhees Jim & Jane 64", 64, 64, 120000, mix(1500000, "trad_ira", .6), filing="married_joint", ss=73490, ss_age=70),
         assumptions=[("A-split", "1.5M all trad_ira, 60% EQ / 40% BD", "Accounts and current allocation not stated"), ("A-ss", "household FRA benefit 73,490 = 58,792 / 0.80 (age-64 claim, FRA 67), held on the primary; claim age 70", "Only the age-64 figure is stated; the reduction factor is a statutory computation"),
                      A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
         publisher="Financial Field Notes (advisor blog)", planner="Alex Voorhees", licence="(c) author; facts paraphrased, short quotes only", access="open",
         notes="author says 'not advice'; example household illustrates a principle", pmap=[]),
    case("ERA-001", "V4-ERA-JOETRACY", family="ERA", ctype="professional_hypothetical", jur="US-FL", date="2025-10-28",
         title="Early Retirement Advice (Mark Whitaker): Joe and Tracy, both 60, 1.5 million, retire now",
         url="https://earlyretirementadvice.com/2025/10/28/how-to-build-a-retirement-portfolio/ ; https://earlyretirementadvice.com/2025/10/06/can-you-retire-at-60-with-1-5-million-a-real-life-case-study/",
         facts={"ages": "both 60, Florida", "assets": "1,000,000 401(k); 250,000 taxable; 250,000 Roth IRA", "pension": "1,000/month", "ss": "Joe 4,500/month and Tracy 2,500/month at FRA 67",
                "spending": "9,850/month after tax (first post); withdrawals of 11,500/month (second post)", "bridge": "615,000 for the first five years held in conservative investments"},
         pi=rec("Claim Tracy's Social Security at 63 and Joe's at 67; hold the first five years of spending (615,000) half in a bond ETF (BND) and half in T-bills (BIL) and the rest in diversified stock index funds (about 885,000, 59%)",
                alloc={"BND": 20.5, "BIL": 20.5, "stock index funds": 59.0}, ss="Tracy claims at 63, Joe at 67",
                outcomes={"conservative_bucket": 615000, "stocks_amount_derived": 885000, "after_tax_income_per_month": 9850},
                quotes=["By claiming Tracy’s benefit at 63 and Joe’s at 67", "The rest of their portfolio stayed in diversified stock index funds for long-term growth."]),
         missing=["current allocation", "pension start age", "the two posts give different spending (9,850 after tax vs 11,500 withdrawal)"], completeness="complete",
         ci=eci("ERA Joe & Tracy 60 FL", 60, 60, 118200, mix(1000000, "trad_401k", .6) + mix(250000, "taxable", .6) + mix(250000, "roth", .6), filing="married_joint", state="FL", ss=54000, ss_age=67,
                spouse={"age": 60, "social_security_fra_benefit": 30000, "ss_claim_age": 63}, db={"annual_benefit": 12000, "start_age": 60, "cola": False}),
         assumptions=[("A-alloc", "current allocation 60% EQ / 40% BD (not stated)", "Placeholder"), ("A-spend", "annual_spending_real = 9,850 x 12 = 118,200 (after-tax spendable income)", "First post figure; the second post's 11,500 withdrawal includes taxes"),
                      ("A-pension", "pension 12,000/yr no-COLA from age 60", "Start age not stated; 'a small pension' in the second post"), ("A-ss", "Joe 4,500 x 12 = 54,000 (claims 67, engine primary); Tracy 2,500 x 12 = 30,000 (claims 63)", "Stated at 67"),
                      ("A-stock", "stock share 59% = (1,500,000 - 615,000) / 1,500,000, computed from the text", "Post says the conservative bucket is 615,000 and 'the rest' is stocks"),
                      ("A-state", "FL: no state income tax, rate 0", "Residence stated"), A_HORIZON, A_INFL, A_HEIR, A_BASIS, A_RISK, A_LAW],
         publisher="Early Retirement Advice (blog)", planner="Mark Whitaker", licence="(c) author; facts paraphrased, short quotes only", access="open",
         notes="two posts about the same couple; the stock share is derived from stated dollar amounts, not a stated percentage", pmap=[("BND / BIL conservative bucket", "pi", "BD", "bond", "")]),
]
