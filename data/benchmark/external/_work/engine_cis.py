"""Engine CI (persona dicts in the repo's persona-file format, incl. options block) for each runnable case.
Facts come from the source; every other value is listed in the case's assumptions_added."""
DEF_RISK = {"max_volatility": 0.12, "min_success_probability": 0.85}   # engine reference-persona defaults (assumption A-risk)

def acct(pid, value, account, basis=None):
    return {"product_id": pid, "value": value, "cost_basis": value if basis is None else basis, "account": account}

CIS = {}

# ---- Kitces: Samuel and Diane (tax year 2018 as published) ----
CIS["KIT-01"] = dict(name="Kitces Samuel & Diane (2018)", age=62, retirement_age=62, horizon_age=95,
    annual_spending_real=96000, inflation=0.025, filing_status="married_joint", state="TX", state_tax_rate=0.0,
    annual_income=0, social_security_fra_benefit=24286, ss_claim_age=70,
    spouse={"age": 62, "social_security_fra_benefit": 24286, "ss_claim_age": 70},
    db_pension={"annual_benefit": 20000, "start_age": 62, "cola": False}, heir_tax_rate=0.22, **DEF_RISK,
    current_portfolio=[acct("BD",300000,"taxable"), acct("EQ",100000,"taxable"), acct("EQ",700000,"trad_ira"), acct("EQ",200000,"roth")],
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})

# ---- AAII: Betty (analysis start Jan 2024) ----
CIS["AAII-01"] = dict(name="AAII Betty (2024)", age=63, retirement_age=63, horizon_age=90, annual_spending_real=57900,
    inflation=0.025, filing_status="single", state="TX", state_tax_rate=0.0, annual_income=0,
    social_security_fra_benefit=28800, ss_claim_age=63, heir_tax_rate=0.20, **DEF_RISK,
    current_portfolio=[acct("EQ",100000,"taxable",85000), acct("EQ",200000,"trad_ira"), acct("BD",450000,"trad_ira")],
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})

# ---- AAII: 62-year-old couple retiring 2023 ----
CIS["AAII-02"] = dict(name="AAII couple 62 (2023)", age=62, retirement_age=62, horizon_age=95, annual_spending_real=120864,
    inflation=0.025, filing_status="married_joint", state="TX", state_tax_rate=0.0, annual_income=0,
    social_security_fra_benefit=30000, ss_claim_age=62,
    spouse={"age": 62, "social_security_fra_benefit": 0, "ss_claim_age": 62}, heir_tax_rate=0.25, **DEF_RISK,
    current_portfolio=[acct("BD",500000,"taxable"), acct("BD",1700000,"trad_ira"), acct("BD",300000,"roth")],
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})

# ---- T. Rowe Price: two hypothetical couples (age 60, 60/40 each account, account mix 33/60/7) ----
def trp(total, ss1, ss2, spend, name):
    t, d, r = total*0.33, total*0.60, total*0.07
    pf = []
    for v, a in ((t,"taxable"),(d,"trad_ira"),(r,"roth")):
        pf += [acct("EQ", round(v*0.6), a), acct("BD", round(v*0.4), a)]
    return dict(name=name, age=60, retirement_age=60, horizon_age=95, annual_spending_real=spend, inflation=0.025,
        filing_status="married_joint", state="TX", state_tax_rate=0.0, annual_income=0,
        social_security_fra_benefit=ss1, ss_claim_age=70, spouse={"age":60,"social_security_fra_benefit":ss2,"ss_claim_age":70},
        heir_tax_rate=0.25, **DEF_RISK, current_portfolio=pf,
        options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})
CIS["TRP-01"] = trp(4500000, 42000, 36000, 228000, "T. Rowe Price HNW couple (2026 law)")
CIS["TRP-02"] = trp(2250000, 42000, 30000, 120000, "T. Rowe Price mass-affluent couple (2026 law)")

# ---- Kitces Nick & Carla (tax year ~2018) ----
CIS["KIT-02"] = dict(name="Kitces Nick & Carla", age=66, retirement_age=66, horizon_age=95, annual_spending_real=120000,
    inflation=0.025, filing_status="married_joint", state="TX", state_tax_rate=0.0, annual_income=0,
    social_security_fra_benefit=50000, ss_claim_age=66, spouse={"age":66,"social_security_fra_benefit":0,"ss_claim_age":66},
    heir_tax_rate=0.22, **DEF_RISK,
    current_portfolio=[acct("BD",4200000,"taxable"), acct("EQ",2800000,"taxable"), acct("BD",480000,"trad_ira"), acct("EQ",320000,"trad_ira")],
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})

# ---- PCV / Advicent Profiles: Tom and Marilyn Clark (plan date 1/1/2016) ----
CIS["PCV-01"] = dict(name="PCV Clark (2016)", age=42, retirement_age=65, horizon_age=90, annual_spending_real=134382,
    inflation=0.03, filing_status="married_joint", state="CA", state_tax_rate=0.03, annual_income=176400,
    annual_401k_contribution=15600, employer_match=7800, social_security_fra_benefit=31780, ss_claim_age=65,
    spouse={"age":42,"social_security_fra_benefit":27640,"ss_claim_age":62}, heir_tax_rate=0.22, **DEF_RISK,
    current_portfolio=[
      acct("CASH",19000,"taxable"),
      acct("FFFAX",45000,"trad_401k"),                                                                # Fidelity Freedom Income (look-through 29/46/25 inside the product)
      acct("PTTRX",37000,"trad_401k"),                                                                # PIMCO Total Return Instl
      acct("MYGA5",75000,"trad_401k"),                                                                # 403(b) fixed annuity
      acct("PRPIX",112000,"roth"),                                                                    # T. Rowe Price Corporate Income
      acct("MUNI",14000,"taxable"), acct("CHTRX",21000,"taxable"), acct("CASH",6000,"taxable")],
    options={"risk_tolerance":"moderate","liquidity_need_months":6,"withdrawal_rule":"constant_real"},
    proposed_portfolio={"EQ":0.2213,"MID":0.1014,"SML":0.0553,"REIT":0.0184,"INTL":0.1199,"EM":0.0369,
                        "LTT":0.0570,"BD":0.1383,"SHORT":0.0922,"HY":0.0461,"INTLBD":0.0553,"CASH":0.0579})


# ---- RightCapital sample plan (Husband Sample & Wife Sample; plan date ~Sept 2024) ----
_mix = {"EQ":0.563,"INTL":0.144,"EM":0.042,"REIT":0.009,"BD":0.087,"CASH":0.095}   # published current allocation, 'Other 6%' dropped and rest renormalised
_s = sum(_mix.values()); _mix = {k:v/_s for k,v in _mix.items()}
def _split(total, account):
    return [acct(k, round(total*v), account) for k, v in _mix.items()]
CIS["RC-01"] = dict(name="RightCapital sample: Husband & Wife Sample (2024)", age=41, retirement_age=60, horizon_age=95,
    annual_spending_real=96184, inflation=0.03, filing_status="married_joint", state="TX", state_tax_rate=0.0,
    annual_income=270000, annual_401k_contribution=18000, employer_match=0,
    social_security_fra_benefit=45110, ss_claim_age=67, spouse={"age":40,"social_security_fra_benefit":40610,"ss_claim_age":67},
    heir_tax_rate=0.22, **DEF_RISK,
    current_portfolio=_split(15000+89331,"taxable") + _split(195000,"trad_401k") + _split(94320+13253,"roth"),
    proposed_portfolio={"EQ":0.49,"INTL":0.239,"EM":0.11,"REIT":0.06,"BD":0.071,"INTLBD":0.03},
    options={"risk_tolerance":"aggressive","liquidity_need_months":6,"withdrawal_rule":"constant_real"})
CIS["RC-01"]["max_volatility"] = 0.17   # assumption: 'Most Aggressive' target (90/10) must be admissible for PI to be testable

# ---- LPL-branded sample 'Retirement Analysis - Apr 2025' (Brian & Katherine Anderson) ----
def _mix6040(total, account):
    return [acct("EQ", round(total*0.6), account), acct("BD", round(total*0.4), account)]
CIS["LPL-01"] = dict(name="LPL sample: Brian & Katherine Anderson (2025)", age=46, retirement_age=65, horizon_age=90,
    annual_spending_real=144000, inflation=0.0205, filing_status="married_joint", state="CA", state_tax_rate=0.05,
    annual_income=100000, annual_401k_contribution=12000, employer_match=6000,
    social_security_fra_benefit=33000, ss_claim_age=65, spouse={"age":46,"social_security_fra_benefit":24000,"ss_claim_age":65},
    heir_tax_rate=0.22, **DEF_RISK,
    current_portfolio=_mix6040(400000,"trad_401k") + _mix6040(75000,"roth") + _mix6040(125000,"taxable"),
    options={"risk_tolerance":"moderate","liquidity_need_months":6,"withdrawal_rule":"constant_real"})

def _split2(total, acct_name, fixed):
    return [acct("EQ", round(total*(1-fixed)), acct_name), acct("BD", round(total*fixed), acct_name)]
CIS["RM-01"] = dict(name="Reichenstein & Meyer JFP Feb 2020: Jose & Maria Lopez", age=66, retirement_age=66, horizon_age=95, annual_spending_real=138000,
    inflation=0.028, filing_status="married_joint", state="TX", state_tax_rate=0.0, annual_income=0, sex="male",
    social_security_fra_benefit=28800, ss_claim_age=66, spouse={"age":65,"social_security_fra_benefit":12000,"ss_claim_age":65,"sex":"female"},
    survivor_spending_share=0.80, heir_tax_rate=0.20, **DEF_RISK,
    current_portfolio=[acct("EQ", round(500000*0.437), "taxable"), acct("BD", round(500000*0.563), "taxable")] + _split2(1000000,"trad_ira",0.563) + _split2(500000,"trad_ira",0.563),
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})
CIS["RM-02"] = dict(name="Reichenstein & Meyer JFP Feb 2020: Sarah Jones", age=64, retirement_age=64, horizon_age=93, annual_spending_real=114000,
    inflation=0.02, filing_status="single", state="TX", state_tax_rate=0.0, annual_income=0, sex="female",
    social_security_fra_benefit=31200, ss_claim_age=64, heir_tax_rate=0.10, **DEF_RISK,
    current_portfolio=[acct("EQ",200000,"taxable"), acct("BD",300000,"taxable")] + [acct("EQ",600000,"trad_ira"), acct("BD",900000,"trad_ira")],
    options={"risk_tolerance":"moderate","liquidity_need_months":12,"withdrawal_rule":"constant_real"})

VARIANTS = {("RM-01","primary"): {"ss_claim_age": 70},
            ("RM-02","ss70"): {"ss_claim_age": 70},("LPL-01","spend"): {"annual_spending_real": 136000},
            ("LPL-01","retire66"): {"retirement_age": 66},
            ("LPL-01","save"): {"annual_401k_contribution": 13500},
            ("PCV-01","retire64"): {"retirement_age": 64},
            ("AAII-01","ss70"): {"ss_claim_age": 70},
            ("AAII-02","ss70"): {"ss_claim_age": 70, "spouse": {"age": 62, "social_security_fra_benefit": 0, "ss_claim_age": 70}},
            ("RC-01","ss70"): {"ss_claim_age": 70, "spouse": {"age": 40, "social_security_fra_benefit": 40610, "ss_claim_age": 70}}}
