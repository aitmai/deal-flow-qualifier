import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agents.qualifier import WEIGHTS, normalize_result


def test_normalize_result_computes_weighted_total_and_verdict():
    parsed = {
        "scores": {
            "market_size": 8,
            "team": 8,
            "traction": 8,
            "moat": 8,
            "business_model": 8,
            "capital_efficiency": 8,
            "risk": 8,
        },
        "strengths": "Strong team and market.",
        "concerns": "Needs more traction proof.",
        "next_step": "Validate retention with cohort data.",
    }

    result = normalize_result(parsed, {"company": "Acme", "sector": "SaaS", "stage": "Seed"})

    assert result["total_score"] == 80.0
    assert result["verdict"] == "PASS"
    assert result["company"] == "Acme"
    assert result["sector"] == "SaaS"
    assert result["stage"] == "Seed"


def test_normalize_result_clamps_and_coerces_invalid_scores():
    parsed = {
        "scores": {
            "market_size": 11,
            "team": "9",
            "traction": None,
            "moat": -2,
            "business_model": "bad",
        }
    }

    result = normalize_result(parsed, {"company": "MessyCo"})

    assert result["scores"]["market_size"] == 10
    assert result["scores"]["team"] == 9
    assert result["scores"]["traction"] == 0
    assert result["scores"]["moat"] == 0
    assert result["scores"]["business_model"] == 0
    assert result["scores"]["capital_efficiency"] == 0
    assert result["scores"]["risk"] == 0
    assert result["verdict"] == "NO"


def test_normalize_result_handles_missing_payload():
    result = normalize_result(None, {"company": "UnknownCo"})

    assert result["company"] == "UnknownCo"
    assert result["total_score"] == 0
    assert result["verdict"] == "NO"
    assert set(result["scores"].keys()) == set(WEIGHTS.keys())


def test_verdict_boundaries():
    watch = {
        "scores": {
            "market_size": 6,
            "team": 6,
            "traction": 6,
            "moat": 6,
            "business_model": 6,
            "capital_efficiency": 6,
            "risk": 6,
        }
    }
    no = {
        "scores": {
            "market_size": 5,
            "team": 5,
            "traction": 5,
            "moat": 5,
            "business_model": 5,
            "capital_efficiency": 5,
            "risk": 5,
        }
    }

    watch_result = normalize_result(watch, {"company": "WatchCo"})
    no_result = normalize_result(no, {"company": "NoCo"})

    assert watch_result["total_score"] == 60.0
    assert watch_result["verdict"] == "WATCH"
    assert no_result["total_score"] == 50.0
    assert no_result["verdict"] == "NO"
