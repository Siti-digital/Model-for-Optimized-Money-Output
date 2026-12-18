"""AAII Journal illustrative cases (professional_hypothetical). Previous round covered Reichenstein's 'Betty' and 'Four tax strategies'."""
from lib import case, rec

CASES = [
    case("AAII-101", "V2-AAII-101", family="AAII", ctype="professional_hypothetical", jur="US", date="2023-05-01",
         title="AAII Journal: A One-Page Wealth-Building Plan to Get a 60-Year-Old Couple to Retirement (Tom and Tina)",
         url="https://www.aaii.com/journal/article/53292-a-one-page-wealth-building-plan-to-get-a-60-year-old-couple-to-retirement",
         facts={"ages": "60 and 60, good health", "work": "retire in 7-10 years (at least 67, possibly 70)", "accounts": "401(k)s, traditional IRAs, Roth IRAs, taxable (balances not given)",
                "savings_target": "1,250,000", "longevity": "late 80s / early 90s"},
         pi=rec("75% equities / 25% fixed income (AAII aggressive model, transition option); build ~4 years of withdrawals in safe assets "
                "(short Treasuries, CDs, money market) by 65; rebalance at 5-point drift; postpone Roth conversions until retired; SS age not chosen",
                alloc={"Equities": 75, "Fixed income": 25, "buffer": "4 years of withdrawals in short Treasuries/CDs/money market"},
                roth="postpone conversions until retirement", ss="not chosen (claim by 70)"),
         missing=["all balances", "income", "spending", "SS amounts"], completeness="pi_only", ci_reason="no balances or income given",
         publisher="AAII Journal", planner="Charles Rotblut (AAII)", access="open at time of retrieval (member prompt after text)",
         licence="(c) AAII; facts paraphrased, short quotes only",
         pmap=[("Short-term Treasuries / CDs / money market (buffer)", "pi", "SHORT", "bond", "")]),
]
