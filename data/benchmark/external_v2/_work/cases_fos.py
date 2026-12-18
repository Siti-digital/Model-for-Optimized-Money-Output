"""UK Financial Ombudsman Service final decisions (regulatory_decision). Facts and the firm's advice are taken from
the decision text (dl/fos/txt, pdf from financial-ombudsman.org.uk/decision/<id>.pdf). The PI is the advice the
firm gave, which the ombudsman then judged; 'ombudsman_outcome' says whether the complaint was upheld (upheld =
the advice was found unsuitable). Outcome and decision date are read from the text by regex (see _meta)."""
import os, re
from lib import case, rec

TXT = os.path.join(os.path.dirname(__file__), "dl", "fos", "txt")
MONTHS = "January February March April May June July August September October November December".split()


def _meta(did):
    t = re.sub(r"\s+", " ", open(os.path.join(TXT, did + ".txt"), errors="ignore").read())
    m = re.findall(r"(?:My final decision|my final decision is)[^.]{0,220}\.", t)
    o = m[-1] if m else ""
    if re.search(r"(don’t|do not|not) uphold|not upholding|I don’t uphold", o, re.I):
        out = "not upheld"
    elif re.search(r"partially uphold|partly uphold|uphold (it|this complaint)? ?in part", o, re.I):
        out = "partially upheld"
    elif re.search(r"\buphold|upholding", o, re.I):
        out = "upheld"
    else:
        out = "see decision (outcome not parsed)"
    d = re.findall(r"(?:before|by) (\d{1,2}) ([A-Z][a-z]+) (20\d\d)", t)
    date = ""
    if d:
        dd, mm, yy = d[-1]
        if mm in MONTHS:
            date = f"{yy}-{MONTHS.index(mm) + 1:02d}-{int(dd):02d}"
    return out, date, o[:200]


def F(did, topic, facts, advice, *, alloc=None, atr=None, missing=(), firm="", pmap=(), extra_quote=None,
      advice_year=None):
    out, date, oq = _meta(did)
    facts = dict(facts)
    if atr:
        facts["attitude_to_risk_recorded"] = atr
    if advice_year:
        facts["advice_year"] = advice_year
    quotes = [oq] if oq else []
    if extra_quote:
        quotes.insert(0, extra_quote)
    pi = rec(advice, alloc=alloc, ss=None, roth=None,
             outcomes={"ombudsman_outcome": out,
                       "note": "PI is the firm's advice under complaint; 'upheld' means the ombudsman found it "
                               "unsuitable or unfair"},
             quotes=quotes, pension_decision=topic)
    comp = "partial"
    return case(f"FOS-{did[4:]}", f"V2-FOS-{did[4:]}", family="FOS", ctype="regulatory_decision", jur="UK",
                date=date or "", tax_year=int(advice_year) if advice_year else None,
                title=f"FOS final decision {did}: {topic}" + (f" ({firm})" if firm else ""),
                url=f"https://www.financial-ombudsman.org.uk/decision/{did}.pdf", facts=facts, pi=pi,
                missing=list(missing) or ["spending need", "full asset list"],
                ci_reason="UK pension/tax system (DB transfer, SIPP, ISA, state pension) is outside the engine",
                completeness=comp, publisher="Financial Ombudsman Service (UK)", planner=f"firm: {firm}" if firm else "",
                licence="Public decision, anonymised; facts paraphrased, short quotes only",
                stages={"pension choice (keep DB annuity vs transfer/lump sum)": "yes" if "DB" in topic else "n/a",
                        "3 allocation vs ATR": "yes" if alloc else "label only (ATR, no mix)",
                        "note": "UK; compare direction only (engine not run)"},
                pmap=pmap, notes=f"ombudsman outcome: {out}")


DBT = "DB transfer to personal pension/SIPP"
SW = "DC pension switch to SIPP/new plan"
CASES = [
    F("DRN-2607745", "annuity vs drawdown", {"pensions": "two pension schemes to draw", "savings": "deposit account, no other investments",
      "secure_income": "under £20,000 from other sources (no flexible drawdown)"}, "Buy a level-payment lifetime annuity rather than drawdown",
      atr="conservative; 'no/low risk'", firm="Wise Financial Consulting", advice_year=2013, missing=["age", "fund value"]),
    F("DRN-3240241", DBT, {"scheme": "British Steel Pension Scheme (DB)", "cetv": 445393, "mortgage": 49500, "retire_target": "possibly 55",
      "income_need": "£2,000/month in retirement", "db_pension": "escalating pension est. £14,244/yr from 55", "critical_yield_55": "15.28%"},
      "Transfer DB benefits to a SIPP for control/flexibility", atr="cautious to moderate", firm="D C Financial"),
    F("DRN-3272695", DBT, {"age": 57, "household": "married, dependent child", "home": 190000, "mortgage": 20000, "earnings": "≥£1,300/month",
      "cetv": 101049, "db_pension": "£7,815/yr plus £13,323 lump sum from 66"},
      "Firm advised not to transfer, then processed transfer to a personal pension as an insistent client; plan 50% fixed interest / up to 50% equities",
      alloc={"Fixed interest": 50, "Equities": "up to 50"}, atr="balanced", firm="Portal Financial Services",
      pmap=[("UK mixed 50/50 managed pension fund", "pi", "BAL", "balanced", "")]),
    F("DRN-3308108", "annuity vs drawdown", {"pension": "about £160,000 (25% tax-free cash leaving ~£120,000 for income)",
      "income_shortfall": "about £6,000 pa", "home": "property to use if needed at 85"},
      "Enhanced annuity from existing provider (guaranteed) rather than drawdown", atr="moderate", firm="Contractor Wealth (Quilter AR)", advice_year=2020),
    F("DRN-3393586", DBT, {"age": 52, "household": "married, three children", "employment": "not employed; buy-to-let rental income",
      "db_pension": "£9,207/yr at NRA 60 (or reduced £6,647 earlier)", "withdrawal": "£25,000 taken from pension"},
      "Transfer deferred DB benefits to a personal pension and withdraw £25,000", firm="Cowgills Wealth", advice_year=2015),
    F("DRN-3406528", DBT, {"age": 55, "household": "single, no dependants", "scheme": "BSPS", "cetv": 260118,
      "db_pension": "£15,403 pa at desired retirement age 56", "critical_yield_56": "over 50% pa (per TVAS)"},
      "Transfer BSPS deferred benefits to a personal pension", firm="FB Wealth Management (Forrester Boyd)", advice_year=2016),
    F("DRN-3456046", DBT, {"age": 55, "household": "divorced, no dependants", "scheme": "BSPS (33 years service)", "cetv": 232629,
      "db_pension": "£19,512/yr revalued deferred pension; at 65 full £10,076 or £47,501 TFC + £7,125 (as quoted)", "critical_yield_65": "16.59%"},
      "Transfer BSPS benefits to a personal pension", firm="The Pension Drawdown Company"),
    F("DRN-3477010", DBT, {"cetv": "about £1.4M", "objective": "might need funds at 55 to repay mortgage"},
      "Transfer occupational DB scheme to a personal pension (2017)", firm="Premier Financial Advice", advice_year=2017,
      missing=["age", "salary", "spending"]),
    F("DRN-3540705", SW, {"age": 54, "salary": 37800, "home": 380000, "mortgage": 141750, "savings": 2318, "disposable_income": "£100/month",
      "retire_age": 67}, "Switch group personal pension to a SIPP (AMC 0.5% + £180) whose funds went into high-risk investments",
      atr="low; low capacity for loss; no investment experience", firm="Portal Financial Services"),
    F("DRN-3590365", SW, {"salary": 30000, "other": "member of a DB scheme; other assets", "pension": 40700},
      "Switch personal pension to an Intelligent Money SIPP with discretionary fund manager", firm="Pi Financial", advice_year=2017),
    F("DRN-3617305", DBT, {"cetv": 495427, "retire_target": 60, "home": "about £550,000 (joint)", "shares": 5000, "savings": 0,
      "critical_yield": "22.19% at 60; 11.2% at 65", "objective": "£25,000 lump sum to gift"},
      "Transfer DB scheme to a personal pension", firm="Cambrian Chartered Financial Planners", advice_year=2018),
    F("DRN-3626822", DBT, {"age": 48, "household": "married, two non-dependent children", "salary": 35000, "home": 90000, "mortgage": 53000,
      "scheme": "BSPS", "cetv": 388460}, "Transfer BSPS benefits to a personal pension", firm="D C Financial"),
    F("DRN-3641050", SW, {"salary": 79000, "pension": 97200, "household_net_income": "£4,100/month; commitments £3,800", "retire_age": 65},
      "Switch Prudential personal pension to Pointon York SIPP with DFM, invested per balanced ATR", atr="balanced", firm="Attanta"),
    F("DRN-3709498", SW, {"pension": "just under £18,000; no contributions", "years_to_retirement": 20,
      "existing_fund": "Aviva fund rated 6/10, ~80% equity"},
      "Switch to SIPP invested in IM Optimum Growth & Income Portfolio (AMC 0.87%)", atr="low medium", firm="The Pension Review Business",
      advice_year=2019, pmap=[("Aviva managed pension fund ~80% equity", "ci", "WORLD", "equity", ""),
                              ("IM Optimum Growth & Income Portfolio (UK multi-asset)", "pi", "BAL", "balanced", "")]),
    F("DRN-3715858", DBT, {"age": 44, "household": "married, three children", "scheme": "BSPS (6y3m service)", "cetv": 52063, "home": 110000,
      "mortgage": 51500}, "Transfer BSPS benefits to a personal pension", atr="cautious to moderate (4/10)", firm="D C Financial", advice_year=2017),
    F("DRN-3789018", SW, {"household": "married with children", "existing": "Scottish Widows Consensus Pension fund (DC)"},
      "Transfer two pension plans to a new Standard Life SIPP", atr="moderate (3)", firm="Cowgills Wealth", advice_year=2015,
      missing=["age", "values", "income"]),
    F("DRN-3858978", SW, {"pensions": "two paid-up plans", "contribution": "£60,000 single + £1,000/month via his company"},
      "Transfer plans to a new personal pension in FE Invest Hybrid Fund (IA Mixed Investment 40-85% Shares, risk 3)",
      alloc={"label": "IA Mixed Investment 40-85% Shares"}, firm="Hood Financial Planning", advice_year=2020,
      pmap=[("FE Invest Hybrid Fund (IA Mixed 40-85% shares)", "pi", "BAL", "balanced", "")]),
    F("DRN-3864768", DBT, {"age": 46, "household": "married (separating), one dependent child", "scheme": "BSPS", "cetv": 326058,
      "salary": 34000, "savings": 12000}, "Transfer BSPS to a personal pension with a discretionary fund manager", atr="moderate",
      firm="David Stock"),
    F("DRN-3887801", DBT, {"age": 43, "household": "married, three dependent children", "salary": 62717, "home": 320000, "mortgage": 185000,
      "savings": 0, "cetv": 967101}, "Transfer DB scheme to a personal pension", atr="balanced", firm="Kathryn Brown", advice_year=2017),
    F("DRN-3930654", DBT, {"age": 38, "household": "married, two dependent children", "earnings": "£22,000 (spouse ~£9,000)", "home": 180000,
      "mortgage": 125000, "loan": 8000, "cetv": 156675}, "Transfer DB scheme to a SIPP", atr="balanced", firm="CWML", advice_year=2017),
    F("DRN-3948432", DBT, {"age": 53, "household": "married", "home": 240000, "mortgage": 90000, "savings": 2000, "dc_pension": 67200,
      "db_pension": "£13,610/yr full pension at 65"}, "Transfer DB scheme to a named personal pension", atr="balanced",
      firm="The On-Line Partnership AR"),
    F("DRN-3992442", "consolidation of three pensions to new PPP", {"age": 48, "employment": "self-employed, income ~£10,000-12,000",
      "home": 140000, "mortgage": 40000, "objective": "maximum tax-free cash at 55"},
      "Transfer three pensions into one new personal pension plan", atr="moderately adventurous (medium-high)", firm="Triple A Financial Services"),
    F("DRN-4077694", DBT, {"cetv": 581492, "salary": 46500, "spouse_income": 29000, "mortgage": 157000, "retire_target": "around 60"},
      "Transfer DB benefits to a SIPP", atr="cautious", firm="KD Wright Financial Services", advice_year=2017),
    F("DRN-4159069", "fund switch within existing pension", {"age": 61, "household": "married, no dependants", "income": 13000,
      "home": "owned, no mortgage", "pension": "about £496,000", "income_goal": "joint net £4,000/month"},
      "Keep pension with existing provider but switch all funds into a managed pension fund", firm="G & E Wealth Management", advice_year=2021),
    F("DRN-4214952", "consolidation of two pensions", {"age": 64, "pensions": "two plans; initial fee 2% = £6,394 (so ~£320,000)"},
      "Consolidate both plans into a new Aviva personal pension in six Aviva managed funds", atr="cautious to moderate",
      firm="Invest Southwest", advice_year=2021),
    F("DRN-4216205", SW, {"pension": "about £230,000 transferred to Standard Life SIPP"}, "Transfer to SIPP with recommended portfolio",
      atr="balanced", firm="H C I Financial Services", advice_year=2021),
    F("DRN-4220924", "platform portfolio and VCT recommendation", {"age": "nearly 68 (2016)", "household": "single, no dependants",
      "earnings": 50000, "isa": 36500, "cash": 126800, "platform_mix": "25% money market, 66% equities"},
      "2020: transfer £90,000; 2022: invest £60,000 in Mercia Northern VCT", atr="cautious (client's own words)", firm="Openwork",
      pmap=[("Venture capital trust (Mercia Northern VCT)", "pi", None, "private equity", "")]),
    F("DRN-4251357", "annuity purchase", {"pensions": "several small personal pensions (e.g. £7,942, £8,231)"},
      "Purchase lifetime annuity with protection lump sum death benefit (2006)", firm="Brighton Williams & Partners", advice_year=2006),
    F("DRN-4386567", SW, {"age": 26, "cash": 40707, "salary": 40000, "contribution": "£115/month"},
      "Switch employer auto-enrolment pension to a SIPP in four funds (Baillie Gifford, Liontrust etc., up to 85% equity)",
      alloc={"Equities": "up to 85"}, atr="high medium", firm="McKnight Financial (Morton Hill)"),
    F("DRN-4398214", "DB transfer then annuity", {"age": 60, "spouse_age": 65, "cetv": 618826, "dc_pension": 174000, "home": 525000,
      "cash": 150000, "spouse_pension": 29000},
      "Transfer DB and DC to a SIPP, take tax-free cash, buy level annuity of £21,649/yr with residual £464,120 (30-year guarantee)",
      firm="Kirby Thomas & Co", advice_year=2022),
    F("DRN-4430220", SW, {"pension": 428000, "existing_mix": "48% equities, 21% fixed interest, 14% property, 9% other, 8% alternatives"},
      "Transfer personal pension to another provider; new funds ~80% equity", alloc={"Equities": 80},
      atr="moderate (3/5)", firm="JM Independent Financial Advisers", advice_year=2021,
      pmap=[("UK managed pension fund 48% equity", "ci", "BAL", "balanced", "")]),
    F("DRN-4430951", "ISA investment", {"age": 63, "household": "single, no dependants", "income": 5000, "cash": 40000, "nsandi": 50000,
      "cash_isa": 64000}, "Invest about £64,000 in a stocks and shares ISA", atr="balanced", firm="Quilter Financial Planning Solutions",
      advice_year=2021),
    F("DRN-4492258", SW, {"salary": 24000, "savings": 5000, "pensions": "four L&G pensions, £43,750 transferred"},
      "Transfer four L&G pensions to a London & Colonial SIPP", atr="highest medium", firm="Future Wealth Management (Pi Financial AR)"),
    F("DRN-4644965", SW, {"age": 56, "pension": 67114, "home": 210000, "mortgage": 82000},
      "Switch personal pension to a SIPP invested via DFM TAM Asset Management (£60,000 to Cornhill)", firm="Pi Financial", advice_year=2018),
    F("DRN-4728617", "ISA investment", {"income": 26000, "monthly_expenditure": 950, "cash_isa": 52000},
      "Move £52,000 from cash ISA to a stocks and shares ISA in a balanced growth portfolio; keep £3,000 emergency fund",
      alloc={"Equities": "~90 (found)", "note": "statement showed 56.86% equities plus other equity-like assets"},
      atr="balanced", firm="Singer Financial Trust", advice_year=2021),
    F("DRN-4762986", DBT, {"age": 57, "household": "separated", "home": 120000, "mortgage": 55000, "earnings": 23000,
      "cetv": "£58,125 + £51,981 (two DB) plus a DC scheme"}, "Transfer two DB and one DC pension to a new personal pension to release ~£25,000 cash",
      firm="PIA", advice_year=2018),
    F("DRN-4770392", "investment recommendation", {"deposits": 40000, "emergency_fund": 10000, "surplus_income": "£500/month"},
      "Recommended funds (some with high equity exposure) for pension contributions", atr="medium", firm="Paul Hipkiss"),
    F("DRN-4775670", SW, {"household_income": "about £6,000/month", "home": 725000, "other_assets": 225000, "mortgage": "interest-only ~£300,000",
      "pensions": "about £160,000", "retire_target": 60}, "Switch three pensions into a Fidelity SIPP growth portfolio", firm="Applewood Independent"),
    F("DRN-4776477", DBT, {"age": 54, "spouse_age": 48, "salary": "£48,000 + ~£7,000 bonus", "spouse_salary": 53000, "cetv": 413011,
      "debts": "loan £14,000, credit cards £15,000"}, "Transfer DB to a SIPP in a discretionary managed portfolio", atr="low-medium/balanced",
      firm="CBW Financial Planning", advice_year=2017),
    F("DRN-5003157", DBT, {"age": 56, "cetv": 196589, "db_pension": "about £13,500/yr at 67", "monthly_income": 1761, "housing": "renting (£440/month)",
      "objective": "release money to buy a property outright"}, "Transfer DB to a SIPP managed on a discretionary basis",
      atr="moderately cautious, downgraded to cautious", firm="Harbour Rock Capital (Pension Access)", advice_year=2020),
]
