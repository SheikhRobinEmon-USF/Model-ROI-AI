"""Acceptance tests for the risk-weighted routing simulator."""

import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modelroi.api.main import app
from modelroi.routing import Policy, evidence_from_report, simulate

DOC = json.loads((Path(__file__).parents[1] / "datasets/routing/v1/fixtures.json").read_text())
FIXTURES = DOC["fixtures"]


def wilson_low(passed, n, z=1.959964):
    """Independent Wilson lower bound, so the test does not trust the code under test."""
    p = passed / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - margin) / (1 + z * z / n)


def policy(fixture):
    tiers = {name: {**tier, **fixture["tiers"].get(name, {})} for name, tier in DOC["default_tiers"].items()}
    return Policy(tiers=tiers, categories=fixture["categories"], prices=fixture["prices"])


def test_thirty_hand_designed_fixtures():
    assert len(FIXTURES) == 30 and len({f["fixture_id"] for f in FIXTURES}) == 30


@pytest.mark.parametrize("fixture", FIXTURES, ids=[f["fixture_id"] for f in FIXTURES])
def test_routes_match_the_hand_set_expectations(fixture):
    result = simulate(fixture["evidence"], fixture["models"], policy(fixture))
    assert {c["category"]: c["route"] for c in result["categories"]} == fixture["expected"]["routes"]
    assert result["single_model"]["model"] == fixture["expected"]["single"]


@pytest.mark.parametrize("fixture", FIXTURES, ids=[f["fixture_id"] for f in FIXTURES])
def test_every_route_meets_its_requirement_and_cheaper_models_were_ineligible(fixture):
    rules = policy(fixture)
    result = simulate(fixture["evidence"], fixture["models"], rules)
    for category in result["categories"]:
        tier = rules.tiers[category["tier"]]
        by_model = {c["model"]: c for c in category["candidates"]}
        if category["route"] is None:
            assert not any(c["eligible"] for c in category["candidates"])
            assert category["reason"] and category["monthly_cost"] == 0 and category["expected_successes"] == 0
            continue
        chosen = by_model[category["route"]]
        ev = fixture["evidence"][category["category"]][category["route"]]
        rate = ev["passed"] / ev["attempted"]
        assert ev["attempted"] >= tier.min_cases and rate >= tier.min_success
        if tier.basis == "certified":
            assert wilson_low(ev["passed"], ev["attempted"]) >= tier.min_success - 1e-9
        assert fixture["prices"][category["route"]] is not None
        if tier.max_p95_ms is not None:
            assert ev["p95_ms"] is not None and ev["p95_ms"] <= tier.max_p95_ms
        # Never chosen for price alone: every model that is cheaper per success could not serve this category.
        for other in category["candidates"]:
            if other["model"] == chosen["model"] or other["eligible"]:
                if other["eligible"] and other["model"] != chosen["model"]:
                    assert (other["cost_per_success"] if other["cost_per_success"] is not None else math.inf) >= (
                        chosen["cost_per_success"] if chosen["cost_per_success"] is not None else math.inf
                    )
                continue
            assert other["reasons"], other


def test_a_cheaper_ineligible_model_stays_unselected_at_any_price():
    fixture = next(f for f in FIXTURES if f["fixture_id"] == "f30-high-three-models")
    for price in (0, 1e-9, 0.0001):
        rules = policy({**fixture, "prices": {**fixture["prices"], "C": price, "B": price}})
        assert simulate(fixture["evidence"], fixture["models"], rules)["categories"][0]["route"] == "A"


def test_workload_totals_and_high_risk_success_rate():
    fixture = next(f for f in FIXTURES if f["fixture_id"] == "f18-split-routing")
    result = simulate(fixture["evidence"], fixture["models"], policy(fixture))
    routing = result["routing"]
    assert routing["monthly_cost"] == pytest.approx(7500 * 0.001 + 2500 * 0.01)
    assert routing["expected_successes"] == pytest.approx(7500 * 0.9 + 2500 * 1.0)
    assert routing["cost_per_successful_task"] == pytest.approx(32.5 / 9250)
    assert routing["high_risk_success_rate"] == pytest.approx(1.0)
    single = next(o for o in result["single_model"]["options"] if o["model"] == "B")
    assert single["monthly_cost"] == pytest.approx(100.0)
    assert result["comparison"]["monthly_cost_difference"] == pytest.approx(100.0 - 32.5)


def test_unrouted_high_risk_requests_count_against_the_high_risk_rate():
    fixture = next(f for f in FIXTURES if f["fixture_id"] == "f04-high-none-certified")
    result = simulate(fixture["evidence"], fixture["models"], policy(fixture))
    assert result["routing"]["unrouted_requests"] == 500 and result["routing"]["high_risk_success_rate"] == 0
    assert result["comparison"] is None
    reasons = [r for c in result["categories"][0]["candidates"] for r in c["reasons"]]
    assert any("Wilson lower bound" in r for r in reasons)


def test_provisional_routes_are_labelled():
    fixture = next(f for f in FIXTURES if f["fixture_id"] == "f01-cheapest-qualifying")
    result = simulate(fixture["evidence"], fixture["models"], policy(fixture))
    assert result["categories"][0]["route_status"] == "provisional" and result["routing"]["provisional_categories"] == 1
    certified = next(f for f in FIXTURES if f["fixture_id"] == "f03-high-both-certified")
    assert (
        simulate(certified["evidence"], certified["models"], policy(certified))["categories"][0]["route_status"]
        == "qualified"
    )


def test_policy_validation():
    with pytest.raises(ValueError, match="high tier"):
        Policy(
            tiers={"standard": DOC["default_tiers"]["standard"]},
            categories={"x": {"tier": "high", "monthly_requests": 1}},
            prices={},
        )
    with pytest.raises(ValueError, match="negative"):
        Policy(tiers=DOC["default_tiers"], categories={"x": {"tier": "high", "monthly_requests": 1}}, prices={"A": -1})


REPORT = {
    "run_id": "00000000-0000-4000-8000-000000000001",
    "started_at": "2026-12-26T00:00:00Z",
    "model_id": "A / B",
    "evidence_type": "matched_local_comparison",
    "runs": [
        {
            "model_id": m,
            "results": [
                {
                    "case_id": f"c{i}",
                    "task_type": "math" if i < 6 else "coding",
                    "passed": m == "qwen3:4b" or i % 2 == 0,
                    "status": "completed",
                    "latency_ms": 1000 + 10 * i,
                }
                for i in range(12)
            ],
        }
        for m in ("qwen3:4b", "gemma4:e4b")
    ],
}


def test_evidence_comes_from_saved_case_results():
    evidence = evidence_from_report(REPORT)
    assert evidence["math"]["qwen3:4b"]["passed"] == 6 and evidence["math"]["gemma4:e4b"]["passed"] == 3
    assert evidence["coding"]["gemma4:e4b"]["attempted"] == 6 and evidence["coding"]["qwen3:4b"]["latency_n"] == 6
    with pytest.raises(ValueError, match="no case-level results"):
        evidence_from_report({"answers": []})


def test_api_simulates_from_a_saved_benchmark(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    from modelroi.storage.history import save

    save(REPORT)
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    body = {
        "run_id": REPORT["run_id"],
        "prices": {"qwen3:4b": 0.002, "gemma4:e4b": 0.001},
        "categories": {
            "math": {"tier": "standard", "monthly_requests": 7500},
            "coding": {"tier": "high", "monthly_requests": 2500},
        },
        "tiers": DOC["default_tiers"],
    }
    with patch("modelroi.graders.quality.judge_request", side_effect=AssertionError("no judge")):
        result = client.post("/studio/routing/simulate", json=body).json()
        defaults = client.get(f"/studio/routing/{REPORT['run_id']}").json()
    routes = {c["category"]: c["route"] for c in result["categories"]}
    assert routes == {"math": "qwen3:4b", "coding": None}
    assert result["run_id"] == REPORT["run_id"] and result["evidence"]["math"]["gemma4:e4b"]["passed"] == 3
    assert defaults["categories"] == ["coding", "math"] and defaults["models"] == ["qwen3:4b", "gemma4:e4b"]
    assert (
        client.post(
            "/studio/routing/simulate",
            json={**body, "categories": {"art": {"tier": "standard", "monthly_requests": 1}}},
        ).status_code
        == 422
    )
    chat = {
        **REPORT,
        "run_id": "00000000-0000-4000-8000-000000000002",
        "evidence_type": "custom_prompt",
        "prompt": "x",
        "answers": [],
    }
    chat.pop("runs")
    save(chat)
    assert client.post("/studio/routing/simulate", json={**body, "run_id": chat["run_id"]}).status_code == 422


def test_invalid_settings_get_a_readable_message(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    from modelroi.storage.history import save

    save(REPORT)
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    tiers = {**DOC["default_tiers"], "standard": {**DOC["default_tiers"]["standard"], "min_cases": None}}
    body = {
        "run_id": REPORT["run_id"],
        "prices": {},
        "tiers": tiers,
        "categories": {"math": {"tier": "standard", "monthly_requests": 10}},
    }
    reply = client.post("/studio/routing/simulate", json=body)
    assert reply.status_code == 422 and reply.json()["detail"] == "Standard tier minimum cases: enter a whole number."
    reply = client.post(
        "/studio/routing/simulate",
        json={
            **body,
            "tiers": DOC["default_tiers"],
            "categories": {"math": {"tier": "standard", "monthly_requests": None}},
        },
    )
    assert reply.json()["detail"] == "math monthly requests: enter a whole number."
    reply = client.post(
        "/studio/routing/simulate", json={**body, "tiers": DOC["default_tiers"], "prices": {"qwen3:4b": -1}}
    )
    assert reply.json()["detail"] == "Prices cannot be negative."
