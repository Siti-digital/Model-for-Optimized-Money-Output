"""Bankrate 'One Retirement Dilemma, Three Different Solutions' (2011): one hypothetical couple given to three financial planners.
Published on Fox Business (syndicated Bankrate.com, Jennie Phipps). Same household in three records, one per planner."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

URL = "https://www.foxbusiness.com/features/one-retirement-dilemma-three-different-solutions"
LIC = "(c) Bankrate / Fox Business; facts paraphrased, short quotes only"
FACTS = {"household": "Harry 61 (earns 75,000; 401(k) 200,000) and Mary 58 (earns 36,000; 401(k) 60,000)", "contributions": "10% of pay each with 35% employer match",
         "pension": "Harry 750/month from 65 (Mary gets 350 as survivor)", "inheritance": 100000, "home": "owned free and clear, worth about 175,000, stay put",
         "plans": "Harry works to 66; Mary wants to stop at 62 but could work longer", "ss": "from SSA calculator: Harry about 1,898/month at 66 and 2,571 at 70; Mary own 1,628/month at 70 (spousal 949 at 62, per the second planner)",
         "note": "constructed 'typical' couple, not real clients"}
A_COMMON = [("A-alloc", "401(k)s and the inheritance held in BAL (60/40); inheritance as taxable cash-like BAL", "Article gives no current allocation"),
            ("A-ss", "Harry FRA benefit 22,776/yr (1,898/month); Mary own FRA benefit 14,800/yr (1,628/1.32 per month x 12)", "Back-solved from the article's age-66/70 amounts; not stated directly"),
            ("A-contrib", "combined 401(k) saving 11,100 + match 3,885 (10% of 111,000 plus 35% match); Mary's earlier stop not modelled", "Percentages stated, dollars derived"),
            ("A-pension", "Harry's 9,000 pension modelled as no-COLA DB from 66", "Starts at 65 in the article; engine retires at 66"), A_BASIS, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW]


def FB(n, planner, firm, spend, retire, pi, ss_age, sp_claim, extra_missing, stages, pm=()):
    ci = eci(f"Bankrate Harry and Mary ({planner.split()[-1]})", 61, retire, spend,
             [acct("BAL", 200000, "trad_401k"), acct("BAL", 60000, "trad_401k"), acct("BAL", 100000, "taxable")], filing="married_joint", income=111000, k401=11100, match=3885,
             ss=22776, ss_age=ss_age, db={"annual_benefit": 9000, "start_age": 66 if retire < 70 else 70, "cola": False},
             spouse={"age": 58, "social_security_fra_benefit": 14800, "ss_claim_age": sp_claim})
    return case(f"FB-{n:03d}", "V3-FB-BANKRATE", family="FB", ctype="professional_hypothetical", jur="US", date="2011-09-16",
                title=f"Bankrate/Fox Business: one retirement dilemma, three solutions ({planner}, {firm})", url=URL, facts=dict(FACTS), pi=pi,
                missing=["current allocation", "state", "Mary's own SS estimate at 62/66"] + extra_missing, ci=ci,
                assumptions=[("A-spend", f"retirement spending {spend:,} (see PI)", "Planner-specific retirement income target" if n != 3 else "Kautzmann states no target; Scalese's 60,000 used")] + A_COMMON,
                completeness="complete", stages=stages, planner=f"{planner}, {firm}", publisher="Bankrate.com via Fox Business",
                licence=LIC, access="open", notes="same constructed household in FB-001..003; one planner each", pmap=list(pm))


CASES = [
    FB(1, "Craig Brimhall CFP", "Ameriprise Financial", 88000, 66,
       rec("Needs about 88,000/yr (80% rule); guaranteed income 42,024 (SS Harry at 66, Mary at 62, plus pension); 4% withdrawal from a 525,859 nest egg gives about 21,000, leaving a 25,000 gap; "
           "options: annuitise (joint-life 100% survivor about 31,000/yr) or, preferred, part-time jobs for both",
           ss="Harry claims 66, Mary claims 62", outcomes={"income_gap": 25000, "nest_egg_in_5y": 525859, "annuity_income": 31000},
           rationale_quotes=["Brimhall says a better option is for Harry and Mary to take part-time jobs"]),
       66, 62, ["asset allocation (none recommended)"], {"2-4 plans": "SS 66/62", "6": "income gap and annuitisation"},
       pm=[("Single-premium immediate annuity (SPIA)", "pi", None, "income annuity", "")]),
    FB(2, "Chris Scalese", "Fortune Financial Group", 60000, 66,
       rec("Real need about 60,000 (no debt); Mary files for the spousal benefit (949/month) at 62 and switches to her own (1,628) at 70; put the 100,000 inheritance in a deferred annuity maturing at 85 (longevity insurance); "
           "no Roth conversion at their ages; federal tax about 15%",
           ss="Harry 66; Mary spousal at 62 then own benefit at 70", roth="no Roth conversion",
           outcomes={"guaranteed_income_at_66_62": 43164, "guaranteed_income_when_Mary_70": 51312}, rationale_quotes=["I would advise Mary not to collect on her own Social Security until she reaches age 70"]),
       66, 70, ["spousal-then-own switch is not an engine option (modelled as Mary's own claim at 70)"], {"2-4 plans": "SS 66 / Mary 70", "3": "inheritance into a longevity annuity (not modelled)"},
       pm=[("Deferred income annuity / longevity annuity (to age 85)", "pi", None, "income annuity", "")]),
    FB(3, "Kevin Kautzmann CFP", "EBNY Financial", 60000, 70,
       rec("Pay off assumed 5,000 credit-card debt from the inheritance, split the remaining 95,000 half in a fixed annuity, half in short-term municipal bonds (or dividend stocks instead of the annuity); "
           "leave the 401(k)s diversified; both work to 70; buy long-term-care insurance; projected income 90,481/yr at 70",
           ss="both claim at 70 (Harry 2,571/month, Mary 1,628/month)", alloc={"fixed annuity": 50, "short-term municipal bonds": 50},
           outcomes={"projected_income_at_70": 90481, "nest_egg_at_70": 609833}, rationale_quotes=["both Mary and Harry should keep working -- maybe until both are 70 years old"]),
       70, 70, ["debt (5,000) is the planner's assumption", "spending not stated"], {"2-4 plans": "SS 70/70, work to 70", "3": "inheritance 50% muni / 50% annuity"},
       pm=[("Short-term municipal bond funds", "pi", "MUNI", "bond", ""), ("Fixed-rate deferred annuity", "pi", None, "fixed annuity", "")]),
]
