"""Deterministic per-turn checks for workflow replay. No judge model and no hidden reasoning are involved.

A turn passes only when its answer is one JSON object (a single fenced block is unwrapped) and every
required check passes. Results keep the expected and actual value of each check, so a reviewer can
see exactly which rule failed.
"""

from __future__ import annotations

from modelroi.graders.exact import parse

RULES = ("equals", "one_of")
_MISSING = object()


def lookup(value, path: str):
    """Follow a dotted path through objects and list indexes; _MISSING when any step is absent."""
    for part in path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return _MISSING
    return value


def same(actual, expected, tolerance: float = 0.0) -> bool:
    """Numbers compare by value within the tolerance; booleans never equal numbers; containers compare deeply."""
    numeric = (int, float)
    if type(actual) in numeric and type(expected) in numeric:
        return abs(actual - expected) <= tolerance + 1e-9
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(same(actual[k], expected[k], tolerance) for k in expected)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same(a, e, tolerance) for a, e in zip(actual, expected, strict=True)
        )
    return actual == expected


def evaluate(output: str, checks: list[dict]) -> dict:
    """Score one answer. ``failed_check`` names the first required check that failed, in fixture order."""
    try:
        answer, fenced = parse(output)
    except (ValueError, TypeError):
        answer, fenced = None, False
    if not isinstance(answer, dict):
        results = [
            {
                "check_id": "json_object",
                "rule": "json_object",
                "path": None,
                "expected": "one JSON object",
                "actual": None,
                "passed": False,
                "required": True,
            }
        ]
        return {"passed": False, "failed_check": "json_object", "checks": results, "json_fenced": False}
    results = []
    for check in checks:
        actual = lookup(answer, check["path"])
        expected = check["value"]
        tolerance = check.get("tolerance", 0.0)
        if check["rule"] == "one_of":
            passed = actual is not _MISSING and any(same(actual, option, tolerance) for option in expected)
        elif expected is None:
            # A null expectation accepts an explicit null or an omitted key: the point is that no value was invented.
            passed = actual is _MISSING or actual is None
        else:
            passed = actual is not _MISSING and same(actual, expected, tolerance)
        results.append(
            {
                "check_id": check["check_id"],
                "rule": check["rule"],
                "path": check["path"],
                "expected": expected,
                "actual": None if actual is _MISSING else actual,
                "missing": actual is _MISSING,
                "passed": passed,
                "required": check.get("required", True),
            }
        )
    failed = next((r["check_id"] for r in results if r["required"] and not r["passed"]), None)
    return {"passed": failed is None, "failed_check": failed, "checks": results, "json_fenced": fenced}
