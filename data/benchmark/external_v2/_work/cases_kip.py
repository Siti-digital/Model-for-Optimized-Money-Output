"""Kiplinger contributed columns by named advisers with a worked client example (professional_hypothetical).
Kiplinger notes that many adviser columns are placed through PR programmes; the advisers sell the services they
describe (e.g. annuities), so these are marketing-adjacent teaching examples."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

LIC = "(c) Kiplinger / Future plc; facts paraphrased, short quotes only"


def KP(cid, url, date, title, planner, facts, pi, **kw):
    return case(cid, "V2-" + cid, family="KIP", ctype="professional_hypothetical", jur="US", date=date,
                title="Kiplinger: " + title, url=url, facts=facts, pi=pi, publisher="Kiplinger (contributed adviser column)",
                planner=planner, licence=LIC, notes="adviser-written column; possible PR placement", **kw)


CASES = [
    KP("KIP-001", "https://www.kiplinger.com/retirement/social-security/reducing-taxes-on-social-security", "2026-08-22",
       "John and Karen, both 60 (early Roth conversions vs the Social Security tax torpedo)",
       "Kyle Hammerschmidt, Investment Adviser (MOKAN Wealth Management)",
       {"ages": "60 and 60", "trad_iras": 1800000, "brokerage": 200000, "roth": "almost nothing", "retire_age": 63,
        "spending": "about 150,000/yr", "ss_combined": "about 70,000/yr at FRA, ~53,000 if both claim at 63"},
       rec("Convert IRA money to Roth from retirement through the mid-60s, wait to 67 to claim Social Security; by then the Roth "
           "covers ~$40,000/yr of spending tax-free", ss="both claim at 67 (FRA)", roth="Roth conversions 63 to mid-60s",
           rationale_quotes=["They keep converting through their mid-60s and wait until 67 to claim Social Security"]),
       missing=["allocation", "state", "conversion amounts", "salary to 63"], completeness="complete",
       ci=eci("Kiplinger John & Karen (2026)", 60, 63, 150000, [acct("BAL", 200000, "taxable"), acct("BAL", 1800000, "trad_ira")],
              filing="married_joint", ss=35000, ss_age=63, spouse={"age": 60, "social_security_fra_benefit": 35000, "ss_claim_age": 63}),
       assumptions=[("A-ss", "combined FRA benefit $70,000 split equally; CI claims at 63 (the 'early' baseline in the article)",
                     "Split not stated"), ("A-income", "annual_income 0 to 63", "Salary not stated"),
                    ("A-alloc", "BAL (60/40)", "Allocation not stated"), A_BASIS, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW],
       stages={"2-4 plans": "SS 63 vs 67, Roth conversions before SS", "6": "SS taxation torpedo"}),
    KP("KIP-002", "https://www.kiplinger.com/retirement/inheritance/inherited-ira-how-to-avoid-a-tax-trap", "2026-02-08",
       "Bob, 60, inherited a $450,000 IRA (10-year rule)", "Mike Palmer, CFP",
       {"age": 60, "retire_in": "3 years", "inherited_ira": 450000, "rule": "10-year rule with annual RMDs"},
       rec("Take only the RMD (~$19,000) while working (years 1-3), then equal withdrawals of ~$112,000/yr in years 4-10 once retired "
           "to stay in the 22% bracket", roth="withdrawal schedule for inherited IRA"),
       missing=["own savings", "salary", "spending"], completeness="partial", ci_reason="engine has no inherited-IRA (10-year rule) account",
       stages={"2-4": "inherited IRA drawdown timing (not modelled)"}),
    KP("KIP-003", "https://www.kiplinger.com/retirement/retirement-planning/what-if-you-could-increase-your-retirement-income", "2025-06-18",
       "Sally, 70, $1M rollover IRA and $1M home (IRA4Income)", "Jerry Golden, Investment Adviser Representative (Golden Retirement)",
       {"age": 70, "rollover_ira": 1000000, "home": "1,000,000, no mortgage", "goal": "maximum income with liquidity for LTC"},
       rec("Combine a 50/50 IRA, immediate/deferred lifetime income annuities and a HECM reverse mortgage; claims 50-75% higher "
           "starting income than an IRA alone", alloc={"IRA": "50% fixed income / 50% stocks", "plus": "life annuities + HECM"},
           outcomes={"income_uplift_claimed": "50-75%"}),
       missing=["SS", "spending", "tax"], completeness="partial", ci_reason="spending and SS not stated; HECM not modelled",
       pmap=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", ""),
                                ("Home equity conversion mortgage (HECM)", "pi", None, "reverse mortgage", "")]),
    KP("KIP-004", "https://www.kiplinger.com/retirement/social-security/can-both-spouses-collect-social-security-benefits", "2024-05-26",
       "George and Frances, both 62, short life expectancy", "Kathryn Pomroy (Kiplinger staff writer)",
       {"ages": "62 and 62", "fra": "66 and 8 months", "benefit_at_fra": "2,000/month each", "benefit_at_62": "1,500/month each",
        "life_expectancy": "both to 72 (health issues)"},
       rec("With life expectancy of 72, claiming at 62 yields $360,000 combined over 10 years vs $240,000 if waiting to FRA",
           ss="claim at 62 (both)"), missing=["assets", "spending"], completeness="partial", ci_reason="no assets or spending stated",
       stages={"2-4": "SS age with short life expectancy"}),
]
