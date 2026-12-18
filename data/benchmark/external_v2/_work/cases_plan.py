"""Advisor-published sample financial plans (software_sample), found as PDFs on advisor/vendor sites (static.contentres.com
hosts many advisor websites). Hypothetical households created by the advisor or vendor to show the report; marketing
material. Sample plans already used in the previous round (Baird Jim & Anne / John & Jane, LPL/'Johnson Financial'
Brian & Katherine Anderson, Baird brochure) were found again and NOT duplicated."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_INFL, A_HEIR, A_BASIS

LIC = "advisor marketing sample; no reuse licence stated: facts extracted, short quotes only"


def PL(cid, url, date, title, publisher, planner, facts, pi, **kw):
    return case(cid, "V2-" + cid, family="PLAN", ctype="software_sample", jur=kw.pop("jur", "US"), date=date, title=title, url=url,
                facts=facts, pi=pi, publisher=publisher, planner=planner, licence=LIC, notes="hypothetical sample household", **kw)


CASES = [
    PL("PLAN-001", "https://s3.amazonaws.com/static.contentres.com/media/documents/a16c1996-9743-43b6-8a1b-db6e5b173a3b.pdf", "2023-11-07",
       "APEX Advisory Team (MML Investors Services) sample plan: Frank and Joanna Miller", "MML Investors Services (MassMutual) advisor site",
       "Vincent E. Colon, CFP, CRPC, AAMS",
       {"ages": "Frank 52 (retire 65 in 2036), Joanna 51 (retire 65 in 2037)", "earnings": "Frank 375,000; Joanna part-time 50,000",
        "cash": 68000, "taxable": 590819, "whole_life_cash_value": 35500, "frank_401k": 143402, "frank_rollover_ira": 685321,
        "joanna_403b": 65082, "joanna_rollover_ira": 468223, "joanna_roth": 103431, "529": 165000, "home": "850,000 with 426,385 mortgage",
        "vacation_home": 350000, "card": 3643, "retirement_spending": "120,000/yr today's dollars, 3% inflation",
        "ss": "Frank $55,089/yr from 2036 (age 65); Joanna $28,360/yr from 2037 (age 65) - future dollars", "pension": "Joanna hospital pension 12,000/yr from 65",
        "returns": "5% portfolio; 3% default by asset mix for most qualified money", "page_refs": "pp.6-7, 12, 15, 29, 51, 57"},
       rec("Plan is overfunded: retirement surplus $4.32M; options shown: retire earlier at 63/62, or raise spending to $143,000/yr; Monte "
           "Carlo 99% success (1,000 trials)", ss="claim at 65 (both, as input)", alloc={"note": "5% portfolio model; no target mix shown"},
           outcomes={"probability_of_success": 0.99, "surplus": 4318427, "earliest_retirement": "63/62", "max_spending": 143000},
           rationale_quotes=["This Monte Carlo simulation is successful in 99% of the trials."]),
       missing=["asset mix of accounts", "SS FRA amounts in today's dollars"], completeness="complete",
       ci=eci("APEX Miller sample (2023)", 52, 65, 120000, [acct("CASH", 68000, "taxable"), acct("BAL", 590819, "taxable"),
              acct("BAL", 208484, "trad_401k"), acct("BAL", 1153544, "trad_ira"), acct("BAL", 103431, "roth")], filing="married_joint",
              horizon=101, infl=0.03, income=375000, k401=23000, ss=43284, ss_age=65,
              spouse={"age": 51, "social_security_fra_benefit": 21639, "ss_claim_age": 65}),
       assumptions=[("A-ss", "SS converted to today's dollars at 3% (Frank 55,089/1.03^13, Joanna 28,360/1.03^14) then to FRA-67 with the "
                     "engine's 65 factor (0.8667)", "Report quotes nominal amounts at 65"),
                    ("A-alloc", "all accounts BAL (60/40)", "Report models a flat 5%/3% return, no mix"),
                    ("A-horizon", "horizon 101 (plan runs to 2072, second death)", "Report"),
                    ("A-spouse-income", "Joanna's $50,000 and the $12,000 pension omitted (one wage/one DB input; DB would be on client's life)", "Engine limits"),
                    ("A-k401", "Frank deferral $23,000", "Contribution not shown on the extracted pages"), A_BASIS, A_STATE, A_HEIR, A_RISK, A_LAW],
       stages={"7": "99% vs engine", "2-4": "SS 65 vs engine"}),
    PL("PLAN-002", "https://s3.amazonaws.com/static.contentres.com/media/documents/8a9cbe5d-9d25-4018-b379-770435bd1c9f.pdf", "2023-11-28",
       "Reston Wealth Management (RightCapital) sample: Jim Sample & Jane Sample", "Reston Wealth Management (RightCapital report)", "Reston Wealth Management",
       {"ages": "58 and 58", "salaries": "Jim 100,000; Jane 75,000 (3% raises)", "jim_401k": 605327, "jane_401k": 659442, "jane_ira": 149883,
        "jim_roth": 54173, "jane_roth": 58164, "investment_account": 93851, "checking": 73557, "home": "625,000", "rental": "250,000 with 200,000 mortgage",
        "ss": "Jim 36,000 and Jane 30,000 at 67", "pension": "Jim 12,000/yr from retirement, +3%", "goals": "retire at 63 on $8,000/month; $25,000/yr travel for 10 years; "
        "college for Alex (17) $27,940/yr", "health_care": "6,145/yr each", "saving": "both max 401(k) and Roth IRAs; 12,000/yr to joint account",
        "portfolio": "70% equity / 30% fixed income"},
       rec("Next steps: raise 401(k) deferrals to 15% (Jim) and 20% (Jane); estate documents; retire-at-60 scenario shows 74% vs 94% for the "
           "current retire-at-63 plan", alloc={"Equity": 70, "Fixed income": 30}, outcomes={"current_plan_retire63": 0.94, "retire_at_60": 0.74},
           roth="increase 401(k) deferrals"),
       missing=["holding-level mix", "state (CT address placeholder)"], completeness="complete",
       ci=eci("RightCapital Reston sample (2023)", 58, 63, 108290, [acct("CASH", 73557, "taxable"), acct("BAL", 93851, "taxable"),
              acct("BAL", 1264769, "trad_401k"), acct("BAL", 149883, "trad_ira"), acct("BAL", 112337, "roth")], filing="married_joint",
              infl=0.03, income=175000, k401=30500, ss=36000, ss_age=67, spouse={"age": 58, "social_security_fra_benefit": 30000, "ss_claim_age": 67},
              db={"annual_benefit": 12000, "start_age": 63, "cola": True}),
       assumptions=[("A-spend", "spending $96,000 + health $12,290 = $108,290; the $25,000/yr travel for 10 years and college not included",
                     "Engine has one real spending level"), ("A-income", "household salaries $175,000 on the client", "One wage input"),
                    ("A-k401", "deferral $30,500 (2023 limit with catch-up) for the client only", "Both 'max'"),
                    ("A-alloc", "BAL (70/30 target is close to 60/40)", "Report gives household 70/30"), ("A-pension", "pension +3%/yr treated as COLA", "Report"),
                    ("A-horizon", "horizon 95", "Not on extracted pages"), A_BASIS, A_STATE, A_HEIR, A_RISK, A_LAW],
       stages={"7": "94% / 74% vs engine", "3": "70/30"}),
]
