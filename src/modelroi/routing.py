"""Risk-weighted model routing from measured benchmark evidence.

Each task category gets a risk tier, a monthly request volume and a quality requirement. A model can
serve a category only if its measured results on that category's cases meet the requirement; price
is considered only among models that already qualify. When no model qualifies, the category is left
unrouted and the reason is stated. A cheaper model is never chosen because it is cheaper.

Rules:

- ``certified`` tiers require the Wilson 95% lower bound to reach the required success rate.
- ``exploratory`` tiers accept the observed rate, and label such routes provisional.
- Missing evidence, too few cases, an unknown price or a latency above the limit make a model
  ineligible, with the reason recorded.
- Among eligible models the lowest cost per successful task wins; ties go to the higher observed
  success rate, then the lower median latency, then the model ID.

Costs are the prices the user enters, per request: hypothetical unless they come from a real price
list. Expected successes apply each category's observed success rate to its volume, an estimate that
assumes the tested cases represent production traffic.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modelroi.evaluation import percentile, wilson

LATENCY_SLA_SAMPLES = 100
NO_ROUTE = "No model is sufficiently evidenced to meet this category's requirement."


class Tier(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_success: float = Field(ge=0, le=1)
    basis: Literal["certified", "exploratory"]
    min_cases: int = Field(default=5, ge=1, le=10000)
    max_p95_ms: float | None = Field(default=None, gt=0)


class Category(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: Literal["high", "standard"]
    monthly_requests: int = Field(ge=0, le=10**10)


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tiers: dict[Literal["high", "standard"], Tier]
    categories: dict[str, Category] = Field(min_length=1)
    # USD per request. None means the price is unknown, which makes the model ineligible.
    prices: dict[str, float | None]

    @model_validator(mode="after")
    def complete(self):
        missing = {c.tier for c in self.categories.values()} - set(self.tiers)
        if missing:
            raise ValueError("Set requirements for the " + " and ".join(sorted(missing)) + " tier.")
        if any(p is not None and p < 0 for p in self.prices.values()):
            raise ValueError("Prices cannot be negative.")
        return self


DEFAULT_TIERS = {
    "high": Tier(min_success=0.95, basis="certified", min_cases=5),
    "standard": Tier(min_success=0.80, basis="exploratory", min_cases=5),
}


def evidence_from_report(report: dict) -> dict:
    """Per category and model: passes, attempts and latency of completed attempts, from a saved benchmark."""
    runs = report.get("runs") or ([report] if report.get("results") else [])
    if not runs or not all(run.get("results") for run in runs):
        raise ValueError("Choose a saved matched benchmark; this report has no case-level results.")
    evidence: dict[str, dict] = {}
    for run in runs:
        for row in run["results"]:
            item = evidence.setdefault(row["task_type"], {}).setdefault(
                run["model_id"], {"passed": 0, "attempted": 0, "latencies": []}
            )
            item["attempted"] += 1
            item["passed"] += bool(row.get("passed"))
            if row.get("status") == "completed" and row.get("latency_ms") is not None:
                item["latencies"].append(row["latency_ms"])
    return {
        category: {
            model: {
                "passed": v["passed"],
                "attempted": v["attempted"],
                "p50_ms": percentile(v["latencies"], 0.5),
                "p95_ms": percentile(v["latencies"], 0.95),
                "latency_n": len(v["latencies"]),
            }
            for model, v in models.items()
        }
        for category, models in evidence.items()
    }


def assess(model: str, item: dict | None, tier: Tier, price: float | None) -> dict:
    """One model's standing for one category, with every reason it cannot serve it."""
    row = {
        "model": model,
        "price_per_request": price,
        "passed": None,
        "attempted": 0,
        "success_rate": None,
        "wilson_95": None,
        "p50_ms": None,
        "p95_ms": None,
        "latency_n": 0,
        "cost_per_success": None,
        "status": "eligible",
        "eligible": False,
        "provisional": False,
        "reasons": [],
        "notes": [],
    }
    if not item or not item.get("attempted"):
        row.update(status="no_evidence", reasons=["No measured results for this category."])
        return row
    n, passed = item["attempted"], item["passed"]
    rate = passed / n
    low, high = wilson(passed, n)
    row.update(
        passed=passed,
        attempted=n,
        success_rate=rate,
        wilson_95=[low, high],
        p50_ms=item.get("p50_ms"),
        p95_ms=item.get("p95_ms"),
        latency_n=item.get("latency_n", 0),
    )
    need = tier.min_success
    reasons = []
    if n < tier.min_cases:
        reasons.append(f"Only {n} cases; the requirement needs at least {tier.min_cases}.")
    if rate < need:
        reasons.append(f"Observed success {rate:.1%} is below the required {need:.0%}.")
    elif low < need and tier.basis == "certified":
        reasons.append(f"Observed success {rate:.1%} meets {need:.0%}, but the Wilson lower bound {low:.1%} does not.")
    if price is None:
        reasons.append("Price unknown; enter a price per request.")
    if tier.max_p95_ms is not None:
        if row["p95_ms"] is None:
            reasons.append("No completed attempts to measure latency against the limit.")
        elif row["p95_ms"] > tier.max_p95_ms:
            reasons.append(
                f"p95 latency {row['p95_ms'] / 1000:.2f} s is above the {tier.max_p95_ms / 1000:.2f} s limit."
            )
        elif row["latency_n"] < LATENCY_SLA_SAMPLES:
            row["notes"].append(
                f"Latency is provisional: {row['latency_n']} observations, fewer than {LATENCY_SLA_SAMPLES}."
            )
    if reasons:
        status = (
            "insufficient_cases"
            if n < tier.min_cases
            else "below_requirement"
            if rate < need
            else "insufficient_evidence"
            if low < need and tier.basis == "certified"
            else "cost_unknown"
            if price is None
            else "latency_above_limit"
        )
        row.update(status=status, reasons=reasons)
        return row
    provisional = low < need
    if provisional:
        row["notes"].append(f"Provisional: the Wilson lower bound {low:.1%} is below {need:.0%} (exploratory tier).")
    row.update(
        eligible=True,
        provisional=provisional,
        status="provisional" if provisional else "qualified",
        cost_per_success=(price / rate) if rate else None,
    )
    return row


def rank_key(row: dict):
    cost = row["cost_per_success"]
    return (
        float("inf") if cost is None else cost,
        -row["success_rate"],
        row["p50_ms"] if row["p50_ms"] is not None else float("inf"),
        row["model"],
    )


def simulate(evidence: dict, models: list[str], policy: Policy) -> dict:
    """Route every category and compare with serving the whole workload from one model."""
    categories = []
    for name, category in policy.categories.items():
        tier = policy.tiers[category.tier]
        candidates = [assess(m, evidence.get(name, {}).get(m), tier, policy.prices.get(m)) for m in models]
        eligible = sorted((c for c in candidates if c["eligible"]), key=rank_key)
        route = eligible[0] if eligible else None
        requests = category.monthly_requests
        categories.append(
            {
                "category": name,
                "tier": category.tier,
                "monthly_requests": requests,
                "requirement": tier.model_dump(),
                "candidates": candidates,
                "route": route["model"] if route else None,
                "route_status": ("provisional" if route["provisional"] else "qualified") if route else "none",
                "reason": None if route else NO_ROUTE,
                "expected_successes": requests * route["success_rate"] if route else 0.0,
                "monthly_cost": requests * route["price_per_request"] if route else 0.0,
                "p50_ms": route["p50_ms"] if route else None,
            }
        )
    routing = totals(categories)

    single = []
    for model in models:
        rows = [(c, next(x for x in c["candidates"] if x["model"] == model)) for c in categories]
        failing = [c["category"] for c, row in rows if c["monthly_requests"] and not row["eligible"]]
        if failing:
            single.append({"model": model, "qualifies_all": False, "failing_categories": failing})
            continue
        busy = [(c["monthly_requests"], row["p50_ms"]) for c, row in rows if c["monthly_requests"]]
        weighted_p50 = (
            sum(n * p for n, p in busy) / sum(n for n, _ in busy)
            if busy and all(p is not None for _, p in busy)
            else None
        )
        served = [
            {
                "tier": c["tier"],
                "monthly_requests": c["monthly_requests"],
                "route": model,
                "expected_successes": c["monthly_requests"] * (row["success_rate"] or 0),
                "monthly_cost": c["monthly_requests"] * row["price_per_request"],
                "route_status": "provisional" if row["provisional"] else "qualified",
            }
            for c, row in rows
        ]
        single.append(
            {
                "model": model,
                "qualifies_all": True,
                "failing_categories": [],
                "weighted_p50_ms": weighted_p50,
                **totals(served),
            }
        )
    qualifying = [s for s in single if s["qualifies_all"]]
    # Same tie-breaks as a single category: cost per success, success, then median latency, then model ID.
    best = (
        min(
            qualifying,
            key=lambda s: (
                s["cost_per_successful_task"] if s["cost_per_successful_task"] is not None else float("inf"),
                -s["expected_successes"],
                s["weighted_p50_ms"] if s["weighted_p50_ms"] is not None else float("inf"),
                s["model"],
            ),
        )
        if qualifying
        else None
    )
    return {
        "categories": categories,
        "routing": routing,
        "single_model": {
            "model": best["model"] if best else None,
            "options": single,
            "reason": None if best else "No single model meets the requirement in every category.",
        },
        "comparison": (
            {
                "monthly_cost_difference": best["monthly_cost"] - routing["monthly_cost"],
                "cost_per_success_difference": (
                    None
                    if best["cost_per_successful_task"] is None or routing["cost_per_successful_task"] is None
                    else best["cost_per_successful_task"] - routing["cost_per_successful_task"]
                ),
            }
            if best and not routing["unrouted_requests"]
            else None
        ),
        "policy": policy.model_dump(),
        "statement": (
            "Lowest observed cost among qualifying models on this workload, using the prices entered. "
            "Not a claim that one model is better overall, and not realized production savings."
        ),
    }


def totals(categories: list[dict]) -> dict:
    requests = sum(c["monthly_requests"] for c in categories)
    routed = sum(c["monthly_requests"] for c in categories if c["route"])
    cost = sum(c["monthly_cost"] for c in categories)
    successes = sum(c["expected_successes"] for c in categories)
    high = [c for c in categories if c["tier"] == "high"]
    high_requests = sum(c["monthly_requests"] for c in high)
    high_successes = sum(c["expected_successes"] for c in high)
    return {
        "monthly_requests": requests,
        "routed_requests": routed,
        "unrouted_requests": requests - routed,
        "monthly_cost": cost,
        "expected_successes": successes,
        "cost_per_successful_task": cost / successes if successes else None,
        "high_risk_requests": high_requests,
        "high_risk_expected_successes": high_successes,
        # Unrouted high-risk requests count as not completed by a model.
        "high_risk_success_rate": high_successes / high_requests if high_requests else None,
        "provisional_categories": sum(c["route_status"] == "provisional" for c in categories),
    }
