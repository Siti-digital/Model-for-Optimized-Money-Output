"""SmartAsset 'Ask an Advisor' columns (reader-submitted questions, edited, answered by a named CFP/CPA columnist).
Facts come from the reader's question; the PI is the columnist's answer. Columnists are paid by SmartAsset and are
not SmartAsset employees (per each column's disclosure). Many answers are educational rather than a firm
recommendation; 'pi_strength' says which (firm / conditional / educational).
Title, date, author and URL are read from the downloaded page (dl/smartasset/articles.jsonl)."""
import json, os
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

_ART = {}
for _l in open(os.path.join(os.path.dirname(__file__), "dl", "smartasset", "articles.jsonl")):
    _d = json.loads(_l)
    _ART[_d["file"][:-5]] = _d

ALLOC_UNK = ("A-alloc", "holdings with no stated allocation are modelled as BAL (60/40 allocation fund)",
             "Reader gives balances but not the investment mix; 60/40 is the neutral default used across this set")
SS_FRA = ("A-ss", "Social Security amount converted to an FRA-67 annual benefit with the engine's claim factors",
          "Reader quotes the benefit at another claim age (or the claim age is assumed as stated)")
HSA_ROTH = ("A-hsa", "HSA balance modelled as Roth", "The engine has no HSA account; both grow and pay out tax-free for qualified use")
SPEND_GROSS = ("A-spend", "stated expenses used as annual_spending_real (after-tax need)",
               "Reader states expenses; the engine's spending input is the after-tax need")
N = [0]


def S(slug, facts, pi, strength="conditional", **kw):
    a = _ART[slug]
    N[0] += 1
    cid = f"SA-{N[0]:03d}"
    pi = dict(pi)
    pi["pi_strength"] = strength
    pi.setdefault("rationale_quotes", [])
    author = (a.get("author") or "").strip()
    return case(cid, "V2-" + cid, family="SA", ctype="real_anonymised", jur=kw.pop("jur", "US"),
                date=a["date"], title="SmartAsset Ask an Advisor: " + (a.get("title") or slug).replace("Ask an Advisor: ", ""),
                url=a.get("url") or f"https://smartasset.com/financial-advisor/{slug}", facts=facts, pi=pi,
                publisher="SmartAsset (Ask an Advisor column)", planner=author,
                licence="(c) SmartAsset; reader question edited by publisher; facts paraphrased, short quotes only",
                notes="columnist compensated by SmartAsset; reader-submitted question", **kw)


def r62(x):  # benefit at 62 -> FRA (67) benefit, engine factor 0.70
    return round(x / 0.70)


def r65(x):
    return round(x / 0.8667)


def r70(x):
    return round(x / 1.24)


STD = [A_HORIZON, A_INFL, A_HEIR, A_RISK, A_LAW]

CASES = [
    S("ask-an-advisor-1-million-401k-50k-in-gold",
      {"age": 60, "retire_age": 63, "plan": "move to Colombia", "pension": "400/month", "ss_estimate": "2,700/month (claim age not stated)",
       "401k": "a little over $1,000,000 (moving to 'more conservative choices')", "hysa": 50000, "gold": 25000,
       "longevity": "family rarely lives past 70", "stress": "wants a 25% SS cut considered"},
      rec("Start from the 4% rule ($40,000/yr) but with a ~10-year horizon a ~6% rate (~$60,000/yr) is reasonable; with pension "
          "and SS ~$90,000/yr year-one income; keep 50-70% equity; hold the $75,000 cash/gold as a 1-2 year buffer",
          alloc={"Equities": "50-70", "Cash/gold buffer": "1-2 years of spending"}, ss="not addressed (assumes estimate at 63)",
          roth="withdraw ~6% of 401(k)", outcomes={"year1_income_gross": 90000},
          rationale_quotes=["an equity allocation between 50% and 70% works well for many retirees"]),
      strength="firm", missing=["current allocation", "spending", "salary", "tax filing status"], completeness="partial",
      ci=eci("SA 60yo Colombia (2025)", 60, 63, 90000, [acct("BAL", 1000000, "trad_401k"), acct("HYSAV", 50000, "taxable"),
             acct("GLD", 25000, "taxable")], horizon=85, ss=32400, ss_age=63,
             db={"annual_benefit": 4800, "start_age": 63, "cola": False}),
      assumptions=[("A-spend", "annual_spending_real = $90,000, the columnist's year-one gross income", "Reader asks how much he can spend; "
                    "this tests the published figure (stage 7). Engine treats it as after-tax, so the test is conservative"),
                   ("A-ss", "$2,700/month treated as the FRA benefit, claimed at 63", "Columnist assumes the estimate applies at 63; "
                    "FRA amount not stated"), ("A-horizon", "horizon_age 85", "Reader expects a short life (family history ~70)"),
                   ("A-income", "annual_income 0", "Reader works full time but gives no salary"), ALLOC_UNK, A_STATE,
                   ("A-abroad", "US tax residence assumed; Colombia not modelled", "Engine models US tax only"),
                   ("A-map", "holding 'high-yield savings account' ($50,000) now mapped to HYSAV (was proxy CASH)", "Source names a high-yield savings account; HYSAV is the catalogue product"),
                   A_INFL, A_HEIR, A_RISK, A_LAW],
      pmap=[("Gold bullion", "ci", "GLD", "gold", "")], stages={"3": "equity 50-70%", "7": "6% withdrawal over short horizon"}),
    S("ask-an-advisor-100k-annual-expenses-social-security",
      {"age": 62, "spouse_age": 60, "retired": "2015", "pension": "5,125/month", "ss_now": "2,621/month at 62; ~3,370/month at 65",
       "spouse": "earns $50,000 until Feb 2026; then $300/month pension; SS $937/month at 62", "ira": 210000, "roth": 250000,
       "hsa": 45000, "home": "owned, no debt", "expenses": 100000, "health": "normal issues"},
      rec("Lays out claim-now vs later trade-offs; income falls below expenses for ~4 years if he waits; claiming at 65 "
          "($3,370/month) offered as a middle option; decision should follow the broader plan", ss="no firm age; 62 vs 65 discussed",
          rationale_quotes=["you could claim Social Security at age 65"]),
      strength="educational", missing=["IRA/Roth allocation", "state", "spouse FRA benefit"], completeness="partial",
      ci=eci("SA Carlos 62 (2025)", 62, 62, 100000, [acct("BAL", 210000, "trad_ira"), acct("BAL", 295000, "roth")],
             filing="married_joint", ss=r62(31452), ss_age=62, spouse={"age": 60, "social_security_fra_benefit": r62(11244), "ss_claim_age": 62},
             db={"annual_benefit": 61500, "start_age": 62, "cola": False}),
      assumptions=[SS_FRA, HSA_ROTH, ALLOC_UNK, SPEND_GROSS, ("A-pension", "pension $61,500/yr, no COLA", "COLA not stated"),
                   ("A-spouse", "spouse's salary (8 months) and $300/month pension omitted", "Engine has one wage and one DB pension input"),
                   A_STATE] + STD, stages={"2-4 plans": "SS claim age 62 vs 65 vs engine", "7": "yes"}),
    S("ask-an-advisor-110k-distribution-from-divorce",
      {"age": 70, "income": "Social Security only", "windfall": "$110,000 from ex-spouse's 401(k) via QDRO"},
      rec("Roll the QDRO money into an IRA so it is not taxed now and does not raise Medicare premiums (IRMAA); take withdrawals "
          "gradually", roth="IRA rollover; small withdrawals to stay under IRMAA"),
      strength="firm", missing=["SS amount", "spending"], completeness="partial", ci_reason="SS amount and spending not stated",
      stages={"6": "IRMAA"}),
    S("ask-an-advisor-150k-in-savings-can-we-retire",
      {"ages": "66 and 66", "spouse": "retired at 62, collecting SS", "self": "retires at 67 at year end", "401k_joint": 150000,
       "ss_combined": "about 6,500/month at retirement", "home": "650,000-700,000 with a mortgage being paid off"},
      rec("Using the 4% rule the 401(k) adds ~$6,000/yr to ~$78,000/yr of SS; whether they can retire depends on expenses; plan "
          "a withdrawal strategy; home equity is a reserve", roth="4% of 401(k)"),
      strength="conditional", missing=["spending", "mortgage balance"], completeness="partial", ci_reason="spending not stated",
      stages={"7": "needs spending"}),
    S("ask-an-advisor-3k-living-expenses",
      {"age": 58, "retirement_accounts": "700,000 in 401(k)s and IRAs", "debt": "none", "home": "paid cash in Texas",
       "military_pension": "about 2,200/month after tax", "expenses": "3,000/month incl. property tax", "ss": "starts in about 7 years"},
      rec("4% rule allows ~$28,000/yr, far above the ~$800/month gap; bridge to 59½ with penalty-free options", roth="small 401(k)/IRA draws",
          outcomes={"4pct_withdrawal": 28000}),
      strength="firm", missing=["allocation", "SS amount"], completeness="partial",
      ci=eci("SA Derick 58 TX (2023)", 58, 58, 36000, [acct("BAL", 700000, "trad_ira")], state="TX", ss=0, ss_age=65,
             db={"annual_benefit": 26400, "start_age": 58, "cola": True}),
      assumptions=[ALLOC_UNK, SPEND_GROSS, ("A-pension", "military pension $26,400/yr (after-tax figure used as gross), COLA",
                   "Reader gives after-tax amount; military retired pay is CPI-indexed"),
                   ("A-ss", "SS benefit 0 (not stated); claim 65", "Amount not given")] + STD,
      stages={"7": "yes"}),
]

CASES += [
    S("ask-an-advisor-60-40-split",
      {"ages": "73 and 70", "savings": 235000, "roth_each": 250000, "roth_mix": "60% stocks / 40% bonds", "brokerage": 1675000,
       "401k": 1550000, "brokerage_401k_mix": "100% stocks", "income": "SS + pensions $11,000/month", "saving": "3,800/month"},
      rec("A 60/40 switch is standard but not necessary: they do not draw on the portfolio; can stay aggressive or move to 60/40; "
          "$735,000 of cash and Roth 60/40 already gives stability", alloc={"option_A": "keep 100% stocks in brokerage/401(k)",
          "option_B": "60/40"}, rationale_quotes=["I think you are choosing between two good options"]),
      strength="conditional", missing=["SS vs pension split", "cost basis", "state"], completeness="partial",
      ci=eci("SA Randy 73 (2024)", 73, 73, 86400, [acct("CASH", 235000, "taxable"), acct("EQ", 1675000, "taxable"),
             acct("EQ", 1550000, "trad_401k"), acct("EQ", 300000, "roth"), acct("BD", 200000, "roth")], filing="married_joint",
             spouse={"age": 70, "social_security_fra_benefit": 0, "ss_claim_age": 67}, db={"annual_benefit": 132000, "start_age": 73, "cola": True}),
      assumptions=[("A-spend", "spending = income $132,000 - saving $45,600 = $86,400/yr", "Reader says they save $3,800 of $11,000/month"),
                   ("A-income", "SS + pensions ($132,000/yr) modelled as one inflation-indexed DB pension", "Split between SS and pensions not given"),
                   A_BASIS, A_STATE] + STD, stages={"3": "100% equity vs 60/40", "7": "yes"}),
    S("ask-an-advisor-680k-and-1600k-pension",
      {"retire_age": 62, "401k": 680000, "savings": 150000, "pension": "1,600/month"},
      rec("4% rule: about $33,200/yr from savings plus $19,200 pension = $52,400 before Social Security; work longer if expenses "
          "are higher", roth="4% withdrawals", outcomes={"income_before_ss": 52400}),
      strength="conditional", missing=["age now", "spending", "SS"], completeness="partial", ci_reason="spending and SS not stated"),
    S("ask-an-advisor-700k-to-build-a-home",
      {"age": 60, "401k_total": "1,500,000 incl. 500,000 Roth", "pension": "70,000/yr in 2 years", "ss": "44,000/yr in 2 years",
       "note_income": "36,000/yr from a property sale", "goal": "build a $700,000 house"},
      rec("Avoid funding the house from retirement accounts (tax on 401(k), opportunity cost on Roth); a mortgage is preferable "
          "to large withdrawals", roth="do not withdraw; borrow"),
      strength="firm", missing=["spending"], completeness="partial", ci_reason="spending not stated", stages={"2-4": "withdrawal choice"}),
    S("ask-an-advisor-800k-in-money-market",
      {"age": "turning 62", "money_market": 800000, "401k": "900,000 in minimal-risk Vanguard options", "fear": "losses like early 2000s"},
      rec("Research behind the 4% rule favours a meaningful equity share; a 60/40 portfolio has ~6-6.5% expected return vs 4-5% "
          "on cash/CDs; find a balance between fear and growth", alloc={"Stocks": 60, "Bonds": 40, "note": "illustrative"},
          rationale_quotes=["a significant allocation to equities is generally the right move"]),
      strength="conditional", missing=["spending", "SS", "retirement date"], completeness="partial", ci_reason="spending not stated",
      pmap=[("Money market fund", "ci", "CASH", "cash", ""), ("Vanguard minimal-risk 401(k) option (stable value/money market)", "ci", None, "stable value", "")],
      stages={"3": "0% vs 60% equity"}),
    S("ask-an-advisor-better-way-to-invest-my-250k",
      {"age": 66, "work": "into his 70s", "ira": "250,000+ all in interest-bearing 'no risk' holdings"},
      rec("No investment is 100% safe once inflation is counted; consider a diversified allocation matched to risk tolerance",
          alloc={"note": "diversified, not specified"}), strength="educational", missing=["spending", "income", "SS"],
      completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-bite-the-bullet",
      {"ages": "63 and 63", "income": "SS disability since 2008", "health": "poor", "ira": 650000, "spouse_401k": 404000,
       "stocks": 1970000, "cash": 300000, "gold_silver": 280000, "roth": 91500, "ltc_quotes": "$1,850 and $2,750/month"},
      rec("If estate goals matter, buy LTC cover soon; prefer 10-15 year limited-pay policies", ltc="buy limited-pay LTC policy"),
      strength="conditional", missing=["spending", "SSDI amount"], completeness="partial", ci_reason="spending and benefit amounts not stated",
      pmap=[("Gold and silver bullion", "ci", "GLD", "precious metals", "")]),
    S("ask-an-advisor-buying-house-376-million-net-worth",
      {"age": 66, "taxable": 1780000, "ira": 1500000, "roth": 309000, "deferred_comp": 115000, "hsa": 60000, "ltc": "has a policy",
       "ss": "about 4,600/month at 70", "home": "none; wants to buy in 1-2 years", "spending_after_purchase": "60,000/yr"},
      rec("At 4% the $60,000 need requires ~$1.5M (5%: $1.2M; 3%: $2M); the rest of the $3.7M could fund the home; compare "
          "cash (capital gains) vs mortgage", ss="keep plan to claim at 70", outcomes={"needed_at_4pct": 1500000}),
      strength="conditional", missing=["allocation", "cost basis", "state"], completeness="partial",
      ci=eci("SA Doug 66 (2025)", 66, 66, 60000, [acct("BAL", 1780000, "taxable"), acct("BAL", 1500000, "trad_ira"),
             acct("BAL", 115000, "trad_401k"), acct("BAL", 369000, "roth")], ss=r70(55200), ss_age=70),
      assumptions=[SS_FRA, HSA_ROTH, ALLOC_UNK, A_BASIS, ("A-dc", "deferred comp modelled as trad_401k", "Pre-tax account"),
                   ("A-home", "CI is before the home purchase; spending $60,000 is the post-purchase figure", "Purchase price is the question"),
                   A_STATE] + STD, stages={"2-4 plans": "SS 70", "7": "how much can be spent on a home"}),
    S("ask-an-advisor-can-i-retire-at-55-with-46-million",
      {"age": 55, "spouse_age": 56, "spouse_work": "part-time 2-3 more years", "savings": 519000, "taxable_joint": 1850000,
       "his_ira": 120000, "his_roth": 134000, "his_401k": 1720000, "her_ira": 51000, "her_403b": 205000, "her_pension": "433/month from 62",
       "home": 950000, "mortgage": 70000, "expenses": 130000, "goals": "RV, 2-3 cruises/yr, diving"},
      rec("Yes, can retire at 55; at 6.3% return and 3% inflation assets last; draw taxable accounts first, let 401(k)s grow, "
          "Roth last; get life/LTC cover", roth="taxable first, then tax-deferred, Roth last",
          rationale_quotes=["In short, yes – you should be able to retire at the beginning of next year at 55."]),
      strength="firm", missing=["allocation", "SS estimates", "state"], completeness="partial",
      ci=eci("SA 55yo $4.6M (2024)", 55, 55, 130000, [acct("CASH", 519000, "taxable"), acct("BAL", 1850000, "taxable"),
             acct("BAL", 1840000, "trad_401k"), acct("BAL", 376000, "trad_ira"), acct("BAL", 134000, "roth")], filing="married_joint",
             ss=0, ss_age=67, spouse={"age": 56, "social_security_fra_benefit": 0, "ss_claim_age": 67},
             db={"annual_benefit": 5196, "start_age": 62, "cola": False}, withdrawal_strategy="taxable_first"),
      assumptions=[ALLOC_UNK, A_BASIS, SPEND_GROSS, ("A-ss", "SS benefits 0", "Not stated; engine result is conservative"),
                   ("A-db", "spouse's $433/month pension entered as the household DB pension from 62 (client's age clock)", "Single DB input"),
                   ("A-acct", "her 403(b) with his 401(k)s as trad_401k; IRAs as trad_ira", "Engine pools accounts by type"),
                   A_STATE] + STD, stages={"2-4 plans": "withdrawal order taxable-first", "7": "retire at 55"}),
    S("ask-an-advisor-can-i-retire",
      {"age": 43, "status": "divorced father", "ira": 315000, "roth": 90000, "hsa": 22000, "529": 8000, "401k": 30000, "i_bonds": 25000,
       "etfs": 40000, "cash": 20000, "saving": "maxes 401(k) and family HSA", "plan": "semi-retire at 57, Roth conversions up to the "
       "standard deduction, live on Roth 62-67, SS at 67 (~3,500/month ~ expenses)"},
      rec("4% rule on a projected ~$1.47M at 57 gives ~$58,757/yr, enough; plan is sound but do not over-prioritise tax minimisation",
          ss="67 as planned", roth="small conversions OK; don't let tax drive everything", outcomes={"projected_at_57": 1468936}),
      strength="firm", missing=["salary", "allocation", "state"], completeness="partial",
      ci=eci("SA Jacob 43 (2023)", 43, 57, 42000, [acct("BAL", 315000, "trad_ira"), acct("BAL", 30000, "trad_401k"),
             acct("BAL", 112000, "roth"), acct("IBOND", 25000, "taxable"), acct("EQ", 40000, "taxable"), acct("CASH", 20000, "taxable")],
             income=0, k401=22500, ss=42000, ss_age=67),
      assumptions=[ALLOC_UNK, HSA_ROTH, ("A-spend", "spending $42,000 = SS $3,500/month, which reader says is close to expenses", "Reader's statement"),
                   ("A-k401", "401(k) deferral $22,500 (2023 limit)", "Reader 'maxes out' the 401(k)"),
                   ("A-income", "annual_income 0 (salary not stated)", "Not stated"), ("A-ibond", "holding 'I bonds' ($25,000) now mapped to IBOND (was proxy TIPS)", "Source names U.S. Series I savings bonds; IBOND is the catalogue product"),
                   A_BASIS, A_STATE] + STD, pmap=[("US Series I savings bonds", "ci", "IBOND", "bond", "")],
      stages={"2-4 plans": "conversions 57-62", "7": "yes"}),
    S("ask-an-advisor-can-we-afford-to-spend-7k-per-month",
      {"age": "58 (59 in Sept 2025)", "retire_age": 62, "trad_ira": 1200000, "roth_401k": 200000, "salary": 320000,
       "contribution": "30,000/yr Roth 401(k) + match on first 6%", "mortgage": 170000, "home": 625000,
       "ss_household": "about 3,500/month at 62", "expenses": "7,000/month at 62", "health": "savings set aside to bridge to Medicare"},
      rec("Gap of ~$3,500/month to fund from savings; projected $1.75-1.85M at 62 supports it under reasonable returns; suggestions "
          "to strengthen the plan (columnist's list)", outcomes={"projected_at_62": "1.75M-1.85M"}),
      strength="conditional", missing=["spouse age", "allocation", "split of SS between spouses"], completeness="partial",
      ci=eci("SA Shaun 58 (2025)", 58, 62, 84000, [acct("BAL", 1200000, "trad_ira"), acct("BAL", 200000, "roth")],
             filing="married_joint", income=320000, k401=30000, match=9600, ss=r62(42000), ss_age=62),
      assumptions=[ALLOC_UNK, SPEND_GROSS, ("A-ss", "household SS $3,500/month at 62 assigned to the client; FRA = $60,000", "Split not stated"),
                   ("A-roth401k", "Roth 401(k) deferrals entered as the engine's 401(k) contribution (engine books it pre-tax)", "Engine has no Roth-401(k) deferral input"),
                   ("A-match", "match = 3% of salary ($9,600), the columnist's assumption", "Match formula not stated"),
                   ("A-spouse", "no spouse record (age unknown)", "Not stated"), A_STATE] + STD, stages={"7": "retire at 62 on $84k"}),
    S("ask-an-advisor-converting-10k-from-401k",
      {"age": 64, "retired": "2022 at 62", "pension": "2,900/month", "ss": "1,900/month", "401k": 520000, "ira": "24,000 all cash (emergency)",
       "debts": "HELOC + car $700/month", "health_ins": "580/month until Medicare in 6 months"},
      rec("Moving money 401(k)->IRA is fine (rollover, not taxable); keep a portion low-risk; decide based on expenses vs income",
          roth="rollover OK; Roth conversion optional"), strength="educational", missing=["spending", "allocation"],
      completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-diverse-array-of-assets",
      {"age": 47, "status": "married", "brokerage": "750,000 (+30,000/yr)", "rollover_ira": 760000, "roth_401k": "210,000 (+13,000 match)",
       "crypto": 150000, "hsa": 20000, "rentals": "two, ~$230,000 equity, $600/month", "home_equity": 850000, "goal": "retire at 51"},
      rec("4% rule on ~$2.14M gives ~$85,600/yr; compare to spending; example claims SS at 67", ss="67 illustrated",
          outcomes={"4pct_income": 85600}), strength="conditional", missing=["spending", "salary"], completeness="partial",
      ci_reason="spending not stated", pmap=[("Cryptocurrency (bitcoin)", "ci", None, "crypto", "")]),
]

CASES += [
    S("ask-an-advisor-gap-analysis",
      {"age": 43, "status": "unmarried partner, no kids", "401k": "500,000 (maxes pre-tax + 10,000 non-deductible)", "ira_and_bonds": 50000,
       "stocks": 100000, "savings": 100000, "rental": "550,000 equity, 15,000/yr profit, paid off before 55", "home_equity": 200000,
       "va_disability": "2,000/month tax-free, COLA", "pension_at_60": "2,000/month, COLA", "expenses_retirement": 100000,
       "goal": "retire at 55 without part-time work"},
      rec("Projection (3% inflation, 1% COLA, 6% returns) shows she can retire at 55; estate could exceed $10M by her mid-90s",
          outcomes={"can_retire_55": True, "estate_mid90s": ">10M"}, rationale_quotes=["Your estate could even grow to over $10 million"]),
      strength="firm", missing=["salary", "allocation", "SS"], completeness="partial",
      ci=eci("SA Stephanie 43 (2024)", 43, 55, 100000, [acct("BAL", 500000, "trad_401k"), acct("BAL", 50000, "trad_ira"),
             acct("EQ", 100000, "taxable"), acct("CASH", 100000, "taxable")], k401=23000, ss=0,
             db={"annual_benefit": 24000, "start_age": 60, "cola": True}),
      assumptions=[ALLOC_UNK, SPEND_GROSS, A_BASIS, ("A-va", "VA disability $24,000/yr tax-free omitted from the engine (no tax-free income input)",
                   "Understates her income; engine result is conservative"), ("A-rental", "rental property and its $15,000/yr profit omitted",
                   "No real-estate input"), ("A-ss", "SS 0", "Not stated"), ("A-k401", "pre-tax deferral $23,000 (2024 limit)", "Reader maxes pre-tax")]
                  + [A_STATE] + STD, stages={"7": "retire at 55"}),
    S("ask-an-advisor-home-improvement-withdrawal",
      {"age": 65, "earnings": "peak, 35% bracket", "need": "30,000 for home project", "accounts": "nonqualified brokerage and Roth IRA"},
      rec("Use the taxable brokerage (15% LTCG, harvest losses) rather than the Roth; keep the Roth until retirement",
          roth="taxable before Roth", rationale_quotes=["it is unwise to tap a Roth IRA until retirement"]),
      strength="firm", missing=["balances"], completeness="partial", ci_reason="balances not stated", stages={"2-4": "withdrawal order"}),
    S("ask-an-advisor-i-have-2-annuities-and-rmds-looming-what-can-i-do-to-minimize-taxes-and-possibly-reinvest-the-money",
      {"age": 68, "status": "single, retired", "ss": "claimed at 65", "home": "paid off", "annuities": "qualified fixed annuities $300,000 @5.5% "
       "(matures 2026) and $100,000 @4.5% (2028)", "other": "CDs, stocks, savings (amounts not stated)"},
      rec("Consider withdrawing from the tax-deferred annuities (or Roth-converting) before RMDs at 73 while in a low bracket",
          roth="early IRA withdrawals / Roth conversions before RMDs"), strength="conditional",
      missing=["other balances", "spending", "SS amount"], completeness="partial", ci_reason="spending and other balances not stated",
      pmap=[("Fixed deferred annuity (MYGA) in IRA", "ci", None, "fixed annuity", "")]),
    S("ask-an-advisor-i-need-3500-for-expenses",
      {"age": 64, "status": "retired, has a pension (amount not stated)", "401k": 200000, "ss_estimate": "about 2,600/month",
       "income_gap": "needs 3,500/month total"},
      rec("Compares claiming SS now (covers the gap, 401(k) keeps growing) with drawing the 401(k) and delaying (~8%/yr increase); "
          "no single answer without more information", ss="no firm age; claim-now vs delay compared"), strength="educational",
      missing=["pension amount", "spending"], completeness="partial", ci_reason="pension amount not stated", stages={"2-4": "SS timing"}),
    S("ask-an-advisor-im-68-with-1-4-million-in-savings-and-another-1-million-in-stocks-can-i-retire-at-70",
      {"age": 68, "status": "single, good health, works to 70", "cds": 400000, "stocks": 1000000, "401k_ira": 1000000,
       "ss_at_retirement": "about 4,200/month", "rental_income": "4,000/month (hurricane-exposed state)", "housing": "rents in San Francisco"},
      rec("Assuming 50-75% equities and a ~6% initial withdrawal rate he could retire; buying a home is a lifestyle choice",
          alloc={"Equities": "50-75", "Bonds": "25-50"}, outcomes={"assumed_withdrawal_rate": 0.06}),
      strength="conditional", missing=["spending", "cost basis"], completeness="partial", jur="US-CA",
      ci=eci("SA Roger 68 CA (2024)", 68, 68, 144000, [acct("CD1", 400000, "taxable"), acct("EQ", 1000000, "taxable"),
             acct("BAL", 1000000, "trad_ira")], state="CA", srate=0.06, ss=r70(50400), ss_age=70),
      assumptions=[("A-spend", "spending $144,000 = 6% of $2.4M, the columnist's illustrative withdrawal rate", "Reader gives no spending; tests the published rate"),
                   ("A-ss", "SS $4,200/month taken as the claim-at-70 amount", "He works to 70"), ("A-rental", "rental income omitted", "No input"),
                   ("A-cd", "holding '$400,000 in CDs' now mapped to CD1 (was proxy CASH)", "Source names CDs without a term; CD1 (1-year national-average CD) is the nearest catalogue product, CD5 would lock the money for 5 years"), ALLOC_UNK, A_BASIS, ("A-state", "CA, flat 6% effective rate", "Reader lives in SF")] + STD,
      stages={"3": "50-75% equity", "7": "6% withdrawal"}),
    S("ask-an-advisor-is-medicare-increase-permanent",
      {"age": 71, "tsp": "315,000 after a 60,000 withdrawal this year", "issue": "higher bracket and IRMAA"},
      rec("IRMAA is set year by year (2-year look-back), not permanent; plan distributions around brackets and IRMAA; roll TSP to "
          "an IRA for flexibility/QCDs", roth="smooth withdrawals; avoid lumpy distributions"), strength="firm",
      missing=["SS", "spending"], completeness="partial", ci_reason="SS and spending not stated", stages={"6": "IRMAA"}),
    S("ask-an-advisor-is-this-a-good-plan",
      {"age": 57, "401k": 1100000, "hysa": 50000, "salary": 300000, "contribution": "30,000/yr + match on first 6%", "mortgage": 220000,
       "home": 550000, "retire_age": 62, "ss_household": "3,500/month", "plan_withdrawal": "5,000/month from 401(k)",
       "budget": "incl. $1,000/month health insurance to 65"},
      rec("$5,000/month is a 3.8% withdrawal on a projected $1.57M (3% on $1.95M) - sustainable; remember taxes on SS and 401(k) "
          "withdrawals", outcomes={"withdrawal_rate": "3.0-3.8%"}, rationale_quotes=["A monthly withdrawal of $5,000 from a $1,570,000 portfolio equates to a 3.8% annual withdrawal rate."]),
      strength="firm", missing=["spouse age", "allocation", "exact budget"], completeness="partial",
      ci=eci("SA Shaun 57 (2023)", 57, 62, 81600, [acct("BAL", 1100000, "trad_401k"), acct("HYSAV", 50000, "taxable")],
             filing="married_joint", income=300000, k401=30000, match=9000, ss=r62(42000), ss_age=62),
      assumptions=[("A-spend", "spending = SS $42,000 + 401(k) $60,000 - stated surplus $21,600 = $81,600 (gross, used as need)", "Reader's own cash-flow"),
                   ("A-ss", "household SS $3,500/month at 62 assigned to client; FRA $60,000", "Split not stated"),
                   ("A-match", "match 3% of salary", "Formula not stated"),
                   ("A-map", "holding 'high-yield savings account' ($50,000) now mapped to HYSAV (was proxy CASH)", "Source names a high-yield savings account; HYSAV is the catalogue product"),
                   ALLOC_UNK, A_STATE] + STD, stages={"7": "3.8% withdrawal"}),
    S("ask-an-advisor-keep-taxable-income-low",
      {"age": 60, "status": "single, recently retired business owner", "health": "ACA marketplace, ~half subsidised", "taxable": 625000,
       "roth": 115000, "trad_ira": 1500000, "income": "draws <60,000/yr of dividends and gains from taxable", "plan": "draw only taxable until 65"},
      rec("Stick with the plan: draw down taxable assets to 65 to keep MAGI low and the premium tax credit", roth="taxable first to 65 (ACA)",
          rationale_quotes=["it makes sense to stick with the plan and draw down regular taxable assets"]),
      strength="firm", missing=["SS", "spending", "allocation", "basis"], completeness="partial",
      ci=eci("SA 60yo ACA (2024)", 60, 60, 60000, [acct("BAL", 625000, "taxable"), acct("BAL", 1500000, "trad_ira"), acct("BAL", 115000, "roth")],
             ss=0, withdrawal_strategy="taxable_first", pre_medicare_coverage="aca"),
      assumptions=[("A-spend", "spending $60,000 (his current draw)", "Reader lives on < $60,000"), ("A-ss", "SS 0", "Not stated"),
                   ALLOC_UNK, A_BASIS, A_STATE] + STD, stages={"2-4 plans": "taxable-first vs conversions under ACA cap", "6": "ACA credit"}),
    S("ask-an-advisor-live-on-90k",
      {"ages": "65 and 65", "retire": "she retires this year; he works to 67", "ss_household": "about 42,000/yr", "savings": "about 1,000,000",
       "target_spending": "90,000/yr"},
      rec("$90,000 implies a ~5%+ withdrawal rate (above the 4% guideline); check what the figure includes and the tax on withdrawals",
          outcomes={"implied_withdrawal_rate": ">=5%"}, rationale_quotes=["I think you could be easily looking at a withdrawal rate in the neighborhood of 5% and quite possibly higher."]),
      strength="conditional", missing=["account types", "allocation", "salary"], completeness="partial",
      ci=eci("SA Terry 65 (2023)", 65, 67, 90000, [acct("BAL", 1000000, "trad_ira")], filing="married_joint", ss=21000, ss_age=67,
             spouse={"age": 65, "social_security_fra_benefit": 21000, "ss_claim_age": 65}),
      assumptions=[("A-acct", "savings all in a traditional IRA", "Account type not stated; most retirement savings are pre-tax"),
                   ("A-ss", "household SS $42,000 split equally; spouse claims at 65, client at 67", "Split not stated; claim at retirement"),
                   ("A-income", "client salary to 67 not stated (0)", "Not stated"), ALLOC_UNK, SPEND_GROSS, A_STATE] + STD,
      stages={"7": "5% withdrawal"}),
]

CASES += [
    S("ask-an-advisor-lump-sum-annuity-payment",
      {"age": 54, "status": "single, chronic health conditions", "income": "SSDI 1,800/month", "inherited_annuity": "non-qualified, $100,000; "
       "lifetime ~$450/month or lump sum ~$80-90k after tax", "housing": "deciding rent vs buy"},
      rec("Settle the housing decision first; consider a period-certain payout or buying an annuity elsewhere rather than a life payout",
          annuity="period certain or shop the annuity; lump sum only if housing needs it"), strength="conditional",
      missing=["spending", "other assets"], completeness="partial", ci_reason="SSDI income only; engine has no inherited annuity",
      pmap=[("Inherited non-qualified deferred annuity", "ci", None, "deferred annuity", "")]),
    S("ask-an-advisor-moving-to-florida",
      {"age": 54, "retire": "next year; moving NYC -> Florida, buying home for cash $600-650k from prior home sale", "457b": 1400000,
       "schwab_stocks": 515000, "cash": 40000, "settlement_2025": 130000, "pension": "75,000/yr", "k1_income": "7,000/yr",
       "work": "part-time cash $35-40k", "health": "full medical for life", "planned_withdrawal": "up to 30,000/yr"},
      rec("Planned withdrawals (<$30,000, under 1.5%) are very conservative with a 50-75% stock allocation; mind 457(b) taxes and "
          "capital gains; 457(b) has no early-withdrawal penalty", alloc={"Stocks": "50-75"}, roth="457(b) and taxable withdrawals",
          rationale_quotes=["this withdrawal rate is very conservative"]), strength="firm",
      missing=["SS", "cost basis", "allocation of 457(b)"], completeness="partial", jur="US-FL",
      ci=eci("SA NYC->FL 54 (2024)", 54, 55, 112000, [acct("BAL", 1400000, "trad_401k"), acct("EQ", 515000, "taxable"),
             acct("CASH", 170000, "taxable")], state="FL", ss=0, db={"annual_benefit": 75000, "start_age": 54, "cola": False}),
      assumptions=[("A-spend", "spending $112,000 = pension $75,000 + K-1 $7,000 + planned withdrawal $30,000 (gross)", "Reader's plan"),
                   ("A-457", "457(b) modelled as trad_401k", "Pre-tax plan with no 10% penalty; engine applies 401(k) rules"),
                   ("A-cash", "cash $40,000 + 2025 settlement $130,000 as CASH", "Settlement treated as received"),
                   ("A-k1", "K-1 income omitted", "No input"), ("A-ss", "SS 0", "Not stated"), ("A-pension", "no COLA", "Not stated"),
                   ("A-alloc", "457(b) BAL; Schwab stocks EQ", "Mix of 457(b) not stated"), A_BASIS] + STD, stages={"3": "50-75%", "7": "1.5% withdrawal"}),
    S("ask-an-advisor-nervous-about-market",
      {"age": 69, "health": "healthy, active", "equities": "370,000, no bonds"},
      rec("100% equity is far outside the usual range for 69 unless fixed income (SS/pension) covers expenses; consider a bucket "
          "strategy with index funds", alloc={"note": "reduce equity / bucket unless expenses covered by fixed income"}),
      strength="conditional", missing=["SS", "spending"], completeness="partial", ci_reason="SS and spending not stated"),
    S("ask-an-advisor-no-investments",
      {"age": 68, "home": "80,000 condo, paid off", "savings": "60,000 all cash"},
      rec("Not too late: cut expenses, use Social Security strategy, move some cash into an appropriate allocation (cash loses to "
          "inflation)", alloc={"note": "some investments rather than 100% cash"}), strength="educational",
      missing=["SS", "spending"], completeness="partial", ci_reason="SS and spending not stated"),
    S("ask-an-advisor-retire-at-60-711k-annuity",
      {"age": 60, "retire_age": "62.5", "pension": "1,300/month", "cash": 100000, "annuity": "worth 711,000 (type not stated)"},
      rec("Key decision: retire at 62½ and delay Social Security vs claim early to spare assets; depends on annuity contract terms",
          ss="no firm age"), strength="educational", missing=["SS", "spending", "annuity terms"], completeness="partial",
      ci_reason="annuity contract terms unknown", pmap=[("Deferred annuity (unspecified contract)", "ci", "VA", "annuity", "")]),
    S("ask-an-advisor-retire-now-with-3-million-net-worth",
      {"age": 55, "net_worth": 3000000, "home": "paid off (inside net worth)", "spending": "5,000/month", "growth_assumption": "5%"},
      rec("$60,000/yr is a 2% withdrawal on $3M - very low - but check how much of net worth is liquid and plan health cover",
          outcomes={"withdrawal_rate": 0.02}), strength="conditional", missing=["liquid assets", "account types", "SS"],
      completeness="partial", ci_reason="liquid assets not separated from home value"),
    S("ask-an-advisor-retirement-income-options",
      {"age": 49, "work": "government contractor, retire ~65", "savings": "500,000 across 401(k), IRA and savings", "housing": "renting",
       "debt": "none", "family": "three"},
      rec("Savings alone project to ~$56,390/yr under the 4% rule by 65 (columnist's assumptions); annuities not required",
          outcomes={"income_at_65": 56390}), strength="conditional", missing=["salary", "spending"], completeness="partial",
      ci_reason="spending and salary not stated (columnist assumed $50,000 salary)"),
    S("ask-an-advisor-rmds-on-1m-ira",
      {"ira": 1000000, "retired": "5 years ago", "income": "Social Security only", "plan": "withdraw 4%"},
      rec("A 4% withdrawal exceeds early RMDs; estimated bracket shown", roth="4% IRA withdrawals"), strength="educational",
      missing=["age", "SS"], completeness="partial", ci_reason="age and SS not stated"),
    S("ask-an-advisor-roth-5-year-rule",
      {"age": 68, "status": "recently retired", "trad_ira": 1200000, "roth": 110000, "ss": "about 47,000/yr", "rmd_start": 2027,
       "plan": "annual Roth conversions before 2027 with his own advisor"},
      rec("Over 59½ with a 5-year-old Roth he can withdraw converted funds any time; conversions before RMDs not contested",
          roth="annual conversions to 2027 (reader's advisor's plan)"), strength="educational", missing=["spending", "allocation"],
      completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-160k-in-roth-conversions",
      {"age": 70, "trad_iras": 1400000, "plan": "convert $160,000/yr for 1-3 years (24% bracket, $330 Medicare premium)"},
      rec("On the right track to consider it: conversions pay if today's bracket is below the future one; weigh IRMAA and heirs' rates",
          roth="conversions plausible at 24%"), strength="conditional", missing=["SS", "spending"], completeness="partial",
      ci_reason="SS and spending not stated"),
    S("ask-an-advisor-delay-social-security",
      {"retire_age": 62, "401k": 750000, "bridge_withdrawal": "1,700/month to 70", "pension": "1,500/month", "ss_plan": "claim at 70"},
      rec("Using the 401(k) to bridge 62-70 and claiming at 70 is a viable plan", ss="claim at 70", roth="401(k) bridge"),
      strength="firm", missing=["SS amount", "spending"], completeness="partial", ci_reason="SS amount not stated"),
    S("ask-an-advisor-pay-off-arm",
      {"age": 69, "status": "retired teacher", "home": 750000, "arm_balance": 120000, "payment": "1,450/month", "savings": "550,000 in CDs and savings",
       "income": "state pension + SS (amounts not stated)"},
      rec("Either route is defensible; if pension + SS cover spending, paying off part of the ARM is reasonable", debt="partial or full payoff OK"),
      strength="conditional", missing=["pension", "SS", "spending"], completeness="partial", ci_reason="income amounts not stated"),
    S("ask-an-advisor-retire-with-rental-properties",
      {"ages": "50 and 57", "401k_ira": 1000000, "rentals": "1,000,000, net $5,000/month", "savings": "200,000 at 4.75%",
       "other_investments": 250000, "travel_budget": "30-40k/yr"},
      rec("Decide on the rentals by lifestyle fit; if sold, diversify rather than one real-estate fund"),
      strength="educational", missing=["spending", "SS"], completeness="partial", ci_reason="rental income not modelled; spending partial"),
    S("ask-an-advisor-retiring-nurse",
      {"age": 54, "service": "26 years (rule of 80)", "pension": "about 7,000/month before tax", "retiree_health": "covered",
       "403b_and_roth": 750000, "stocks": "150,000 (assumed $100k basis)", "real_estate": "250,000 earning $600/month", "cash": 100000},
      rec("Using the 4% rule on penalty-free accounts (Roth contributions, taxable) plus the pension, estimated after-tax income "
          "before 59½ is shown; she can likely retire", roth="taxable and Roth contributions before 59½; 403(b) later"),
      strength="conditional", missing=["spending", "split 403(b)/Roth"], completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-roth-conversion-with-pension",
      {"age": 60, "pension": "65,000/yr", "ira": 100000, "need_money": "not before 70"},
      rec("Gradually fill the current bracket with conversions over a few years (22% if single: income to $100,525; 12% if joint: "
          "to $94,300)", roth="fill current bracket (22% single / 12% MFJ)",
          rationale_quotes=["It may make sense to go ahead and fill up your current bracket with Roth conversions gradually over a few years."]),
      strength="firm", missing=["filing status", "SS", "spending"], completeness="partial", ci_reason="spending and SS not stated"),
]

CASES += [
    S("ask-an-advisor-rule-of-thumb-withdrawals",
      {"ages": "65 and 65 (she turns 65 Aug 2025)", "retire": "Aug 2025", "taxable": "1,100,000 in stocks, ETFs, mutual funds",
       "401k": 1600000, "ss": "start at retirement (amounts not stated)", "goal": "withdraw without touching principal"},
      rec("Start from true income needs; a principal-preserving withdrawal rate is lower than the 4% rule; adjust lifestyle if needed",
          roth="withdrawal rate below 4% to preserve principal"), strength="educational", missing=["SS", "spending"],
      completeness="partial", ci_reason="SS and spending not stated"),
    S("ask-an-advisor-save-while-paying-bills",
      {"age": 59, "job": "HR professional", "401k": "45,000, contributes 6%", "market": "95,000 incl. 27,000 Roth (+$125/month)",
       "spouse": "teacher; KPERS pension account $110,000", "debts": "mortgage 40,000 + car loan"},
      rec("Build a full plan; meanwhile capture the full employer match, stress-test retirement scenarios, balance debt payoff "
          "with saving"), strength="conditional", missing=["salaries", "spending", "retirement age"], completeness="partial",
      ci_reason="salaries and spending not stated", jur="US-KS"),
    S("ask-an-advisor-should-we-retire-now",
      {"age": 60, "status": "married, no mortgage", "cash": 1100000, "401k": 880000, "pensions": "three, ~3,500/month if started today",
       "ss_at_65": "about 5,000/month combined", "health": "state retiree medical/dental for life"},
      rec("No concise answer: estimate expenses, then income sources and a withdrawal method; working longer raises pensions"),
      strength="educational", missing=["spending", "spouse age"], completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-start-ira-withdrawals-now",
      {"age": "nearly 68", "retire": "within 3 months", "ss_plan": "claim at 70", "trad_ira": 215000,
       "idea": "withdraw up to the standard deduction each year to cut later RMD tax"},
      rec("If the money is not needed, convert part of the IRA to Roth each year instead of withdrawing; delaying SS to 70 makes "
          "sense for some", roth="annual partial Roth conversions (fill standard deduction / low bracket)", ss="70 reasonable"),
      strength="conditional", missing=["SS amount", "spending", "other assets"], completeness="partial", ci_reason="SS and spending not stated"),
    S("ask-an-advisor-stretch-120k",
      {"ages": "72 and 70", "income": "Social Security only, saving ~1,000/month", "savings": "120,000 in a savings account",
       "health": "both retired for health reasons"},
      rec("They are saving a large share of SS income; they can afford to spend more and should think critically about why they save",
          roth="spend more / draw savings"), strength="conditional", missing=["SS amounts"], completeness="partial",
      ci_reason="SS amounts not stated"),
    S("ask-an-advisor-tax-bracket-for-roth-conversion",
      {"age": 42, "income": "560,000 combined (35% bracket)", "retirement_savings": "2,600,000 of which 2,500,000 pre-tax 401(k)/403(b)",
       "retire_age": 67},
      rec("Conversions make sense only if today's bracket is below the expected retirement bracket; at 35% now, converting in high "
          "earning years is usually not favoured", roth="do not convert at 35% now; revisit in low-income years"),
      strength="conditional", missing=["spending", "SS", "allocation"], completeness="partial", ci_reason="spending not stated"),
    S("ask-an-advisor-too-late-to-convert-to-a-roth",
      {"ages": "70 and 70", "debts": "none", "pension": "29,000/yr", "gross_income": "99,000/yr incl. SS (more than enough)",
       "brokerage": 700000, "ira": 1400000, "roth": 400000, "life_expectancy": 90},
      rec("No age limit on conversions; whether to convert depends on legacy goals and the heirs' vs own bracket, and IRMAA cliffs",
          roth="conditional on legacy goals"), strength="conditional", missing=["spending", "allocation", "SS split"], completeness="partial",
      ci=eci("SA 70/70 too late to convert (2023)", 70, 70, 99000, [acct("BAL", 700000, "taxable"), acct("BAL", 1400000, "trad_ira"),
             acct("BAL", 400000, "roth")], filing="married_joint", horizon=90, ss=35000, ss_age=70,
             spouse={"age": 70, "social_security_fra_benefit": r70(35000), "ss_claim_age": 70},
             db={"annual_benefit": 29000, "start_age": 70, "cola": False}),
      assumptions=[("A-spend", "spending = gross income $99,000 (upper bound; reader says it is 'more than enough')", "Spending not stated"),
                   ("A-ss", "SS = $99,000 - $29,000 pension = $70,000, split equally, both claimed at 70", "Split and claim age not stated"),
                   ("A-horizon", "horizon 90 (reader expects to live to 90)", "Reader's statement"), ALLOC_UNK, A_BASIS, A_STATE,
                   A_INFL, A_HEIR, A_RISK, A_LAW], stages={"2-4 plans": "Roth conversion at 70", "6": "IRMAA"}),
]

CASES += [
    S("ask-an-advisor-took-a-bath",
      {"age": 64, "windfall": "inherited 50,000", "history": "401(k) halved after 9/11", "considering": "online high-yield savings"},
      rec("HYSA yields 4-5% but barely beat inflation in real terms; a diversified portfolio has a much higher long-run return; "
          "choose by risk tolerance and goals", alloc={"note": "some diversified investment rather than all cash"}),
      strength="educational", missing=["other assets", "income"], completeness="partial", ci_reason="only the windfall is described"),
    S("ask-an-advisor-use-savings-to-pay-off-80k-mortgage",
      {"mortgage": 80000, "retire": "within a year", "accounts": "Roth IRA and traditional IRA (balances not stated)"},
      rec("Pay the mortgage from the tax-deferred IRA first, staggered over several years to manage brackets, rather than the Roth",
          roth="traditional IRA before Roth; spread over ~4 years"), strength="firm", missing=["age", "balances"],
      completeness="partial", ci_reason="balances not stated", stages={"2-4": "withdrawal order"}),
    S("ask-an-advisor-wait-to-file-spousal-benefits",
      {"age": 63, "work": "2-3 more years", "spouse_age": "64.5, retired, mostly home-maker", "spouse_own": "675/month now, 845 at FRA",
       "own_benefit": "2,785/month at 65, 3,295 at FRA"},
      rec("In most cases wait: her own and spousal benefits are both permanently reduced if she files early; filing now only makes "
          "sense for specific needs", ss="spouse waits to FRA / until he files", rationale_quotes=["I suggest waiting in most cases"]),
      strength="firm", missing=["assets", "spending"], completeness="partial", ci_reason="no assets or spending stated",
      stages={"2-4": "spousal claim timing"}),
    S("ask-an-advisor-wait-to-retire-for-roth-conversions",
      {"ages": "61 and 62", "income": "over 350,000/yr", "work": "to at least 67", "accounts": "401(k)s (balances not stated)"},
      rec("No income limit on conversions; convert when the marginal rate is lowest - typically in retirement before RMDs rather "
          "than at peak earnings", roth="convert in low-income years after retiring"), strength="conditional",
      missing=["balances"], completeness="partial", ci_reason="balances not stated"),
    S("ask-an-advisor-we-have-1-25m-in-retirement-savings-and-need-to-withdraw-50k-per-year-how-should-we-invest-it",
      {"bank": 250000, "to_invest": 1000000, "debt": "none", "need": "50,000/yr from the $1M"},
      rec("Strong position for $50,000/yr; start from goals and time horizon, then choose among diversified options (bond ladder, "
          "balanced funds, income investments)", outcomes={"withdrawal_rate": 0.05}), strength="conditional",
      missing=["ages", "SS", "account types"], completeness="partial", ci_reason="ages not stated"),
    S("ask-an-advisor-wife-roll-over-to-roth-ira",
      {"spouse_age": "almost 65, still working", "spouse_ira": "350,000-400,000", "question": "convert all to Roth now?"},
      rec("Depends on current vs future brackets and other income; converting a large balance while working is often costly",
          roth="conditional; likely partial conversions after retirement"), strength="educational",
      missing=["incomes", "other assets"], completeness="partial", ci_reason="income not stated"),
    S("ask-an-advisor-withdraw-60-to-80k",
      {"ages": "56 and 56", "401k": 450000, "managed_account": 650000, "stocks": 70000, "savings": 22000, "home": "700,000+", "mortgage": "197,000 at 3.875%",
       "plan": "retire at 60, withdraw 5-8% ($60-80k), SS at 62", "own_advisor": "says they will be in good shape by 60"},
      rec("Could work, but be more conservative: returns vary and early bad years hurt; at 4% the portfolio supports ~$46,800/yr",
          outcomes={"4pct_withdrawal": 46800}, rationale_quotes=["I would consider a more conservative approach"]),
      strength="firm", missing=["salary", "SS amounts", "allocation"], completeness="partial",
      ci=eci("SA Jim 56/56 (2023)", 56, 60, 70000, [acct("BAL", 450000, "trad_401k"), acct("BAL", 720000, "taxable"),
             acct("CASH", 22000, "taxable")], filing="married_joint", ss=0, ss_age=62,
             spouse={"age": 56, "social_security_fra_benefit": 0, "ss_claim_age": 62}),
      assumptions=[("A-spend", "spending $70,000 (midpoint of the planned $60-80k)", "Reader's range"), ("A-ss", "SS 0 (not stated); claim 62",
                    "Engine result is conservative"), ("A-income", "salary to 60 not stated (0)", "Not stated"), ALLOC_UNK, A_BASIS, A_STATE] + STD,
      stages={"7": "5-8% withdrawal vs 4%"}),
]
CASES = [c for c in CASES if c]

# Completeness rule for this family (documented in REPORT.md): 'complete' when an engine_ci could be built from the reader's
# own facts (spending not taken from the columnist's answer), the answer is a firm recommendation, and it carries a testable
# item (allocation, SS age, withdrawal/Roth action or a published sustainability figure). Everything else stays 'partial'.
for _c in CASES:
    _pi = _c["pi"]
    _spend = next((a for a in _c["assumptions_added"] if a["id"] == "A-spend"), None)
    _pi_derived = bool(_spend and any(w in (_spend["assumption"] + _spend["reason"]) for w in ("columnist", "published", "illustrative")))
    _testable = any(_pi.get(k) for k in ("target_allocation", "ss_decision", "roth_or_withdrawal", "published_outcomes"))
    _omits_income = any(a["id"] in ("A-va",) for a in _c["assumptions_added"])  # a stated income stream left out of the CI
    if _c["engine_ci"] and _pi.get("pi_strength") == "firm" and not _pi_derived and _testable and not _omits_income:
        _c["completeness"] = "complete"
