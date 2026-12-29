"""Release holdout gate. It stays open until independently authored cases and their results exist.

The holdout is a separate release dependency: its cases and results never mix with development
suites, and no development case can ever be listed in it.
"""

from __future__ import annotations

import json
from pathlib import Path

MINIMUM_CASES = 10
REQUIRED_FIELDS = ("case_id", "author", "reviewer", "provenance", "reviewed_expected_output", "frozen_on")


class HoldoutError(ValueError):
    """The holdout manifest breaks a release-holdout rule."""


def load_holdout(path: Path, development_ids: set[str] = frozenset()) -> dict:
    """Validate the holdout manifest and return it with a computed ``gate`` of "open" or "ready"."""
    try:
        manifest = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise HoldoutError(f"The holdout manifest cannot be read: {exc}") from exc
    cases = manifest.get("cases", [])
    ids = [case.get("case_id") for case in cases]
    reused = sorted(set(ids) & set(development_ids))
    if reused:
        raise HoldoutError("Development cases cannot be awarded release-holdout status: " + ", ".join(reused) + ".")
    if len(ids) != len(set(ids)):
        raise HoldoutError("A holdout case ID appears more than once.")
    for case in cases:
        missing = [f for f in REQUIRED_FIELDS if not case.get(f)]
        if missing:
            raise HoldoutError(f"Holdout case {case.get('case_id') or '(unnamed)'} lacks {', '.join(missing)}.")
        if case.get("previously_unused") is not True:
            raise HoldoutError(f"Holdout case {case['case_id']} must be marked previously_unused.")
        if case["author"] == case["reviewer"]:
            raise HoldoutError(f"Holdout case {case['case_id']} needs a reviewer other than its author.")
    tuning = manifest.get("first_candidate_tuning_on")
    if tuning and any(case["frozen_on"] >= tuning for case in cases):
        raise HoldoutError("Holdout cases must be frozen before any candidate tuning.")
    ready = len(cases) >= MINIMUM_CASES and bool(manifest.get("results"))
    manifest["gate"] = "ready" if ready else "open"
    if manifest.get("status") not in ("open", "ready") or (manifest.get("status") == "ready" and not ready):
        raise HoldoutError(
            f"The holdout gate cannot be marked ready: it needs at least {MINIMUM_CASES} reviewed "
            "cases and recorded results."
        )
    return manifest
