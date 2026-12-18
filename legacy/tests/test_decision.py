from pathlib import Path

import numpy as np
import pytest

from cma import apply_cma
from decision import _verdict_tests, decide
from models import Candidate, load_persona, load_products
from optimizer import base_policy

ROOT = Path(__file__).resolve().parent.parent
P = load_products(str(ROOT / "data/products.json"))
PER = load_persona(str(ROOT / "data/persona.json"))
A = apply_cma(P, "advanced")
CI = Candidate("Current (CI)", PER.current_weights(), base_policy(PER), is_ci=True)


@pytest.fixture(scope="module")
def d():
    pis = [Candidate("EQ 60 / BD 40", {"EQ": .6, "BD": .4}, base_policy(PER))]
    return decide(PER, A.products, A.corr, CI, pis, models=("normal", "t_copula", "bootstrap"), n_paths=400,
                  sensitivity=True)


def test_decision_has_verdict_rule_and_flip_conditions(d):
    assert d["verdict"] in ("switch", "partial", "retain")
    assert d["rule"]["ce_hurdle"] == 0.02 and d["rule"]["share_required"] == 0.8
    assert d["flip_conditions"] and all("change" in f and "flips" in f for f in d["flip_conditions"])
    assert d["summary"][0].startswith("Verdict:")
    c = d["candidates"][0]
    assert set(c["by_model"]) == {"normal", "t_copula", "bootstrap"}
    for m in c["by_model"].values():
        assert set(m["nb"]) == {"60", "70", "80", "90"}


def test_per_holding_actions_cover_accounts(d):
    accts = {h["account"] for h in d["per_holding"]}
    assert accts <= {"taxable", "trad_401k", "trad_ira", "roth"} and accts
    assert all(h["action"] in ("keep", "switch") for h in d["per_holding"])


def test_retaining_current_plan_is_never_a_switch():
    out = decide(PER, A.products, A.corr, CI, [Candidate("Keep", PER.current_weights(), base_policy(PER), is_ci=True)],
                 models=("normal",), n_paths=300, sensitivity=False, per_holding=False)
    c = out["candidates"][0]
    assert c["tests"]["median_ce_gain"] == pytest.approx(0.0, abs=1e-12)
    assert out["verdict"] == "retain"


def test_80_percent_rule_and_ruin_rule():
    mk = lambda nb, ce, rp: {"nb": {"60": nb, "90": nb}, "ce_gain": ce, "ruin_ci": 0.1, "ruin_pi": rp,  # noqa: E731
                             "ruin_se": 0.005}
    four_of_five = {f"m{i}": mk(1.0 if i < 4 else -1.0, 0.03, 0.1) for i in range(5)}
    t = _verdict_tests(four_of_five, 0.8, 0.02, 1.0, PER, (60, 90))
    assert t["share_models_positive"] == pytest.approx(0.8) and t["pass_models"]
    three = {f"m{i}": mk(1.0 if i < 3 else -1.0, 0.03, 0.1) for i in range(5)}
    assert not _verdict_tests(three, 0.8, 0.02, 1.0, PER, (60, 90))["pass_models"]
    worse = {"m0": mk(1.0, 0.03, 0.12)}
    t = _verdict_tests(worse, 0.8, 0.02, 1.0, PER, (60, 90))
    assert not t["pass_ruin"] and t["ruin_higher_in"] == ["m0"]
    assert not _verdict_tests({"m0": mk(1.0, 0.01, 0.1)}, 0.8, 0.02, 1.0, PER, (60, 90))["pass_ce"]


def test_partial_switch_candidate_moves_only_listed_account():
    from engine import switching
    c = Candidate("IRA only", {"EQ": 1.0}, base_policy(PER), account_weights={"trad_ira": {"EQ": 1.0}})
    sw = switching(PER, A.products, c, list(A.products))
    sold = {r["account"] for r in sw.rows if r["sold"] > 0}
    assert sold == {"trad_ira"}
