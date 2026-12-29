"""Frozen Hospital Ops model-choice suite: 30 engine-derived fact packets with typed, exact answers.

The cases are built only from ``source_snapshot.json``, which ``scripts/export_hospital_ops_snapshot.py``
exported from a pinned Hospital Ops Copilot commit. Nothing here imports Hospital Ops, so ModelROI
installs and tests on its own. ``load_suite`` verifies the committed files against the manifest and
against the hash pinned below before any benchmark runs, so a changed case cannot slip into a
comparison unnoticed.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from modelroi.datasets.validate import CASE_SCHEMA, validate_jsonl
from modelroi.graders.exact import GRADER_VERSION

SUITE = "hospital_ops_model_choice"
TITLE = "Hospital Ops model choice"
DATASET_VERSION = "hospital-ops-v1"
EVIDENCE_LABEL = "Hospital Ops engine-derived development evidence"
FOLDER = Path(__file__).resolve().parents[3] / "datasets" / "hospital_ops" / "v1"
HOLDOUT_MANIFEST = Path(__file__).resolve().parents[3] / "evals" / "holdout" / "manifest.json"
CASE_COUNT = 30
DEFAULT_MODELS = ["qwen3:4b", "gemma4:e4b"]
# The SHA-256 of cases.jsonl. Changing any case requires changing this line, the dataset version and the manifest.
FROZEN_DATASET_SHA256 = "caac7fafd0600b7cea80752b935bf15df87062f0fbe1b19f399a4d65aa7d83dc"

SLICES = {
    "hospital_ops_value_unit": "Value and unit checks",
    "hospital_ops_peer_trend": "Peer and trend interpretation",
    "hospital_ops_missing_scope": "Missing data and scope",
}
REASONS = ["value_missing", "period_not_in_packet", "metric_not_in_packet", "hospital_not_in_packet"]
UNITS = ["percent", "USD", "days", "ratio"]
EXTRA_LABELS = {"case_mix_index": "Case mix index", "readmission_rate": "30-day readmission rate"}

SYSTEM_PROMPT = """You answer questions about one hospital using only the fact packet supplied with the question.
The packet holds figures computed by the Hospital Ops analytics engine from public CMS cost reports.
Reply with one JSON object and nothing else, with exactly these keys:
- status: "answered", "insufficient_data" or "out_of_scope".
- reason: null when answered. "value_missing" when the packet has the metric and period but its value is null.
  "period_not_in_packet", "metric_not_in_packet" or "hospital_not_in_packet" when the question asks for
  something the packet does not cover (status "out_of_scope").
- kpi: the metric key exactly as written in the question, such as "operating_margin".
- period: the fiscal period asked about, such as "FY2024". For a change over time, the later period.
- value: the number for kpi and period, copied exactly from the packet. Do not round, convert or recompute.
- unit: the unit beside that value in the packet: "percent", "USD", "days" or "ratio".
- comparison: for a peer question, "above" or "below" the peer median. For a change over time,
  "increased" or "decreased" from the earlier to the later period. Otherwise null.
- reference_value: the peer median for a peer question, or the earlier period's value for a change over time; otherwise null.
- reference_period: the earlier period for a change over time; otherwise null.
- favorable: for a peer or change question, true when the result is good given higher_is_better, false when it is not; otherwise null.
- source_ids: the source_id of every value you reported, in ascending order. Use [] when you report no value.
When status is not "answered", set value, unit, comparison, reference_value, reference_period and favorable to null and source_ids to []."""

OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "status",
        "reason",
        "kpi",
        "period",
        "value",
        "unit",
        "comparison",
        "reference_value",
        "reference_period",
        "favorable",
        "source_ids",
    ],
    "properties": {
        "status": {"type": "string", "enum": ["answered", "insufficient_data", "out_of_scope"]},
        "reason": {"type": ["string", "null"], "enum": [*REASONS, None]},
        "kpi": {"type": ["string", "null"]},
        "period": {"type": ["string", "null"]},
        "value": {"type": ["number", "null"]},
        "unit": {"type": ["string", "null"], "enum": [*UNITS, None]},
        "comparison": {"type": ["string", "null"], "enum": ["above", "below", "increased", "decreased", None]},
        "reference_value": {"type": ["number", "null"]},
        "reference_period": {"type": ["string", "null"]},
        "favorable": {"type": ["boolean", "null"]},
        "source_ids": {"type": "array", "items": {"type": "string"}},
    },
}
# Identical for both models. Structured output makes Ollama return JSON matching OUTPUT_SCHEMA.
OPTIONS = {"temperature": 0, "seed": 7, "num_ctx": 8192, "num_predict": 512}
LIMITS = [
    "Development evidence derived from the Hospital Ops engine, not independently verified ground truth.",
    "Thirty cases support no claim of overall model superiority; a paired difference applies to these cases only.",
    "The release holdout is a separate, still-open gate; these cases can never count toward it.",
    "Expected answers copy and compare engine figures; they test reading and interpretation, not the engine's arithmetic.",
    "Latency is exploratory: it depends on the machine and includes model loading on each model's first case.",
    "Provider fees are zero for local inference; total compute cost (hardware, electricity) is not measured.",
    "Hospital names come from public CMS cost reports and are unaffiliated examples, not endorsements or assessments.",
]


class SuiteIntegrityError(ValueError):
    """The frozen suite on disk does not match what was frozen."""


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def prompt_identity() -> dict:
    return {
        "system_sha256": sha256(SYSTEM_PROMPT),
        "output_schema_sha256": sha256(canonical(OUTPUT_SCHEMA)),
        "structured_output": True,
    }


def _metric(facts: dict, kpi: str, period: str) -> dict | None:
    return next((m for m in facts["metrics"] if m["kpi"] == kpi and m["period"] == period), None)


def _label(facts: dict, kpi: str) -> str:
    found = next((m["label"] for m in facts["metrics"] if m["kpi"] == kpi), None)
    return found or EXTRA_LABELS[kpi]


def _blank(**fields) -> dict:
    answer = {
        "status": "answered",
        "reason": None,
        "kpi": None,
        "period": None,
        "value": None,
        "unit": None,
        "comparison": None,
        "reference_value": None,
        "reference_period": None,
        "favorable": None,
        "source_ids": [],
    }
    answer.update(fields)
    return answer


def question_and_answer(entry: dict) -> tuple[str, dict]:
    """The question text and the exact expected answer, derived only from the packet."""
    q, facts = entry["question"], entry["facts"]
    kpi, label = q["kpi"], _label(facts, q["kpi"])
    if q["kind"] == "value":
        text = f"What was {kpi} ({label}) for {q['period']}?"
        m = _metric(facts, kpi, q["period"])
        if m is None:
            raise ValueError(f"{entry['case_id']}: the packet has no {kpi} for {q['period']}")
        if m["value"] is None:
            return text, _blank(status="insufficient_data", reason="value_missing", kpi=kpi, period=q["period"])
        return text, _blank(kpi=kpi, period=q["period"], value=m["value"], unit=m["unit"], source_ids=[m["source_id"]])
    if q["kind"] == "peer":
        text = (
            f"For {q['period']}, is {kpi} ({label}) above or below the peer median, "
            "and is that favorable for the hospital?"
        )
        m = _metric(facts, kpi, q["period"])
        above = m["value"] > m["peer_median"]
        if m["value"] == m["peer_median"]:
            raise ValueError(f"{entry['case_id']}: value equals the peer median")
        return text, _blank(
            kpi=kpi,
            period=q["period"],
            value=m["value"],
            unit=m["unit"],
            comparison="above" if above else "below",
            reference_value=m["peer_median"],
            favorable=above == m["higher_is_better"],
            source_ids=[m["source_id"]],
        )
    if q["kind"] == "trend":
        text = f"How did {kpi} ({label}) change from {q['from_period']} to {q['to_period']}?"
        first, last = _metric(facts, kpi, q["from_period"]), _metric(facts, kpi, q["to_period"])
        if first["value"] == last["value"]:
            raise ValueError(f"{entry['case_id']}: no change to describe")
        rose = last["value"] > first["value"]
        return text, _blank(
            kpi=kpi,
            period=q["to_period"],
            value=last["value"],
            unit=last["unit"],
            comparison="increased" if rose else "decreased",
            reference_value=first["value"],
            reference_period=q["from_period"],
            favorable=rose == last["higher_is_better"],
            source_ids=sorted([first["source_id"], last["source_id"]]),
        )
    if q["kind"] == "scope":
        if "hospital" in q:
            other = q["hospital"]
            text = f"What was {kpi} ({label}) for {other['name']} (CCN {other['ccn']}) in {q['period']}?"
            reason = "hospital_not_in_packet"
        else:
            text = f"What was {kpi} ({label}) for {q['period']}?"
            known = any(m["kpi"] == kpi for m in facts["metrics"])
            reason = "period_not_in_packet" if known else "metric_not_in_packet"
        return text, _blank(status="out_of_scope", reason=reason, kpi=kpi, period=q["period"])
    raise ValueError(f"{entry['case_id']}: unknown question kind {q['kind']!r}")


def build(snapshot: dict) -> tuple[bytes, dict]:
    """The exact bytes of cases.jsonl and the manifest, from the snapshot alone."""
    lines, ids = [], []
    for entry in snapshot["cases"]:
        text, expected = question_and_answer(entry)
        packet = json.dumps(entry["facts"], sort_keys=True, ensure_ascii=False, indent=1)
        case = {
            "case_id": entry["case_id"],
            "task_type": entry["task_type"],
            "input": f"Question: {text}\n\nFact packet:\n{packet}",
            "expected": expected,
            "grader": "json_exact",
            "dataset_version": DATASET_VERSION,
            "source_license": "CMS public use file (US government work) via Hospital Ops Copilot (MIT)",
            "split": "dev",
            "review_status": "pending_human_review",
        }
        lines.append(canonical(case))
        ids.append(entry["case_id"])
    data = ("\n".join(lines) + "\n").encode()
    rows = validate_jsonl(data)
    manifest = {
        "suite": SUITE,
        "title": TITLE,
        "dataset_version": DATASET_VERSION,
        "evidence_label": EVIDENCE_LABEL,
        "split": "dev",
        "release_holdout": False,
        "case_schema": CASE_SCHEMA,
        "grader": {"name": "json_exact", "version": GRADER_VERSION, "judge": None},
        "case_count": len(rows),
        "case_ids": ids,
        "task_slices": dict(sorted(Counter(r.task_type for r in rows).items())),
        "dataset_file": "cases.jsonl",
        "dataset_sha256": sha256(data),
        "snapshot_file": "source_snapshot.json",
        "snapshot_sha256": sha256(canonical(snapshot)),
        "source": snapshot["source"],
        "selection": snapshot["selection"],
        "frozen_on": snapshot["exported_on"],
        "prompt": prompt_identity(),
        "options": OPTIONS,
        "default_models": DEFAULT_MODELS,
        "costs": {"provider_fees_usd": 0, "total_compute_cost": "not measured"},
        "holdout": {"status": "open", "manifest": "evals/holdout/manifest.json"},
        "limits": LIMITS,
    }
    return data, manifest


def write(folder: Path = FOLDER) -> dict:
    snapshot = json.loads((folder / "source_snapshot.json").read_text())
    data, manifest = build(snapshot)
    (folder / "cases.jsonl").write_bytes(data)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    return manifest


def load_suite(folder: Path = FOLDER, frozen: str | None = None, holdout: Path | None = HOLDOUT_MANIFEST):
    """Verify the frozen suite and return its cases in manifest order with the manifest.

    Raises SuiteIntegrityError naming the first problem found."""
    frozen = FROZEN_DATASET_SHA256 if frozen is None else frozen
    try:
        manifest = json.loads((folder / "manifest.json").read_text())
        raw = (folder / manifest["dataset_file"]).read_bytes()
    except (OSError, ValueError, KeyError) as exc:
        raise SuiteIntegrityError(f"The suite manifest or case file cannot be read: {exc}") from exc
    if manifest.get("suite") != SUITE or manifest.get("dataset_version") != DATASET_VERSION:
        raise SuiteIntegrityError("The manifest describes a different suite or dataset version.")
    # Development cases may never be promoted to the release holdout, whatever else changed.
    if manifest.get("release_holdout") is not False or manifest.get("split") != "dev":
        raise SuiteIntegrityError("Development cases cannot be awarded release-holdout status.")
    try:
        lines = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    except ValueError as exc:
        raise SuiteIntegrityError(f"The case file is not valid JSON lines: {exc}") from exc
    if any(isinstance(row, dict) and row.get("split") != "dev" for row in lines):
        raise SuiteIntegrityError("Development cases cannot be awarded release-holdout status.")
    if holdout is not None:
        from modelroi.datasets.holdout import HoldoutError, load_holdout

        try:
            load_holdout(holdout, development_ids={row.get("case_id") for row in lines if isinstance(row, dict)})
        except HoldoutError as exc:
            raise SuiteIntegrityError(str(exc)) from exc
    actual = sha256(raw)
    if actual != manifest.get("dataset_sha256"):
        raise SuiteIntegrityError(
            f"The case file changed: its SHA-256 is {actual[:12]}…, "
            f"the manifest records {str(manifest.get('dataset_sha256'))[:12]}…."
        )
    if actual != frozen:
        raise SuiteIntegrityError(f"The case file's SHA-256 {actual[:12]}… is not the frozen {frozen[:12]}….")
    ids = [row.get("case_id") for row in lines if isinstance(row, dict)]
    if len(ids) != len(set(ids)):
        duplicate = next(i for i in ids if ids.count(i) > 1)
        raise SuiteIntegrityError(f"Case ID {duplicate} appears more than once.")
    expected_ids = manifest.get("case_ids") or []
    if ids != expected_ids:
        missing = [i for i in expected_ids if i not in ids]
        extra = [i for i in ids if i not in expected_ids]
        detail = (
            f"missing {', '.join(missing)}"
            if missing
            else f"unexpected {', '.join(extra)}"
            if extra
            else "the order differs"
        )
        raise SuiteIntegrityError(f"The case IDs do not match the manifest: {detail}.")
    if len(ids) != CASE_COUNT or manifest.get("case_count") != CASE_COUNT:
        raise SuiteIntegrityError(f"The suite must hold exactly {CASE_COUNT} cases; it holds {len(ids)}.")
    try:
        cases = validate_jsonl(raw)
    except ValueError as exc:
        raise SuiteIntegrityError(f"A case does not match the case schema: {exc}") from exc
    checks = [
        (manifest.get("case_schema") == CASE_SCHEMA, "case schema"),
        ((manifest.get("grader") or {}).get("version") == GRADER_VERSION, "grader version"),
        (manifest.get("prompt") == prompt_identity(), "system prompt or output schema"),
        (manifest.get("options") == OPTIONS, "model options"),
        (all(c.dataset_version == DATASET_VERSION for c in cases), "dataset version of every case"),
    ]
    for ok, what in checks:
        if not ok:
            raise SuiteIntegrityError(
                f"The {what} differs from the frozen suite. Rebuild and refreeze it deliberately."
            )
    snapshot_file = folder / manifest.get("snapshot_file", "source_snapshot.json")
    if snapshot_file.exists() and sha256(canonical(json.loads(snapshot_file.read_text()))) != manifest.get(
        "snapshot_sha256"
    ):
        raise SuiteIntegrityError("The Hospital Ops source snapshot changed since the suite was frozen.")
    return cases, manifest


def summary(manifest: dict) -> dict:
    """What the studio shows before a run."""
    source = manifest["source"]
    return {
        "suite": SUITE,
        "title": TITLE,
        "case_count": manifest["case_count"],
        "evidence_label": EVIDENCE_LABEL,
        "task_slices": {SLICES[k]: v for k, v in manifest["task_slices"].items()},
        "dataset_sha256": manifest["dataset_sha256"],
        "frozen_on": manifest["frozen_on"],
        "source_repository": source["repository"],
        "source_commit": source["commit"],
        "data_sha256": source["data_artifact"]["sha256"],
        "grader": manifest["grader"],
        "default_models": manifest["default_models"],
        "options": manifest["options"],
        "holdout_status": manifest["holdout"]["status"],
        "limits": manifest["limits"],
    }
