"""Planning-software vendor sample cases (assumption sheets with the plan's own recommended action)."""
from lib import case, rec, eci, acct, A_RISK, A_LAW, A_STATE, A_HORIZON, A_INFL, A_HEIR, A_BASIS

CASES = [
    case("HP-001", "V3-HP-ROTHING", family="HP", ctype="vendor_hypothetical", jur="US", date="2026-01-01",
         title="Holistiplan 'The Joy of Rothing' case study assumptions: Bob (62) and Jane (60) Rothenstein",
         url="https://help.holistiplan.com/hubfs/The%20Joy%20of%20Rothing%20-%20Case%20Study%20Assumptions-2.pdf",
         facts={"ages": "John/Bob 62 and Jane 60 (start year 2026), life expectancy 100 both", "filing": "married filing jointly",
                "taxable": "250,000 (cost basis 100,000)", "tax_deferred": "500,000 each (1,000,000)", "roth": 250000,
                "wages": "John 150,000 from 62 to 65", "jane_self_employment": "40,000 from 60 to 63", "jane_pension": "24,000 from 60, 1% COLA, 50% survivor",
                "ss": "John 30,000 and Jane 25,000 (nominal, both claim at 70)", "spending": "72,000 baseline from 62 plus 8,000 travel 65-75",
                "other": "lake house sale 2,000,000 at 80; Jane QCD 5,000 from 71; itemised deduction 45,000 from 62",
                "assumed_returns": "taxable 6%, tax-deferred 5%, Roth 7%; inflation 2%"},
         pi=rec("The sheet's 'fine tuning' Roth conversion schedule: John 100,000 at 65 (then 70,000 at 70, 60,000 at 71, 0 at 75); Jane 35,000 at 69, 60,000 at 70, 50,000 at 75, 0 at 79 (first-pass: John 100,000 at 64, Jane 60,000 at 70)",
                roth="Roth conversions: John 100k at 65, 70k at 70, 60k at 71; Jane 35k at 69, 60k at 70, 50k at 75", ss="both claim at 70 (an input, not a recommendation)",
                outcomes=None, rationale_quotes=["Fine Tuning: Client 1 (John)'s Roth Conversions: Age 65: $100,000"]),
         missing=["allocation", "the report's narrative and outcome figures (file is the assumptions sheet only)", "state"], completeness="complete",
         ci=eci("Holistiplan Rothenstein 62/60", 62, 65, 72000, [acct("BAL", 250000, "taxable", 100000), acct("BAL", 1000000, "trad_ira"), acct("BAL", 250000, "roth")],
                horizon=100, infl=0.02, filing="married_joint", income=150000, ss=24200, ss_age=70, db=None,
                spouse={"age": 60, "social_security_fra_benefit": 20200, "ss_claim_age": 70}),
         assumptions=[("A-alloc", "all accounts BAL (balanced)", "Sheet gives account returns (6/5/7%) but no asset mix"),
                      ("A-ss", "FRA benefits = stated age-70 amounts / 1.24 (born ~1964, FRA 67): John 24,200, Jane 20,200", "Sheet gives only the age-70 amounts"),
                      ("A-pension", "Jane's 24,000 pension, her self-employment income, travel budget, QCDs and the lake-house sale are not modelled", "Engine has one DB stream and one earner income; omitted items disclosed"),
                      ("A-spend", "spending 72,000 (baseline; the 8,000 travel 65-75 omitted)", "Engine takes one constant spending figure"),
                      ("A-horizon", "horizon_age 100", "Sheet: life expectancy 100"), ("A-infl", "inflation 2%", "Sheet"), A_STATE, A_HEIR, A_RISK, A_LAW],
         stages={"2-4 plans": "Roth conversion schedule before SS at 70", "6": "conversion vs bracket/IRMAA"},
         planner="Holistiplan (software vendor)", publisher="Holistiplan", access="open (PDF)",
         licence="(c) Holistiplan; facts paraphrased, short quotes only", notes="assumptions sheet only; date 2026 inferred from 'Start Year 2026'"),
]
