"""Acceptance tests for the frozen Hospital Ops model-choice suite."""

import json
import shutil
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modelroi.api.main import app
from modelroi.datasets import hospital_ops
from modelroi.datasets.holdout import HoldoutError, load_holdout
from modelroi.graders.exact import grade

CASES, MANIFEST = hospital_ops.load_suite()
HOSTED_KEYS = ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY", "CLOUDFLARE_API_TOKEN")


def copy_suite(tmp_path):
    folder = tmp_path / "suite"
    shutil.copytree(hospital_ops.FOLDER, folder)
    holdout = tmp_path / "holdout.json"
    shutil.copy(hospital_ops.HOLDOUT_MANIFEST, holdout)
    return folder, holdout


def rewrite(folder, lines, **manifest_changes):
    """Change the case file and update the manifest's hash and IDs to match, as a careless edit would."""
    data = ("\n".join(json.dumps(line, sort_keys=True, ensure_ascii=False) for line in lines) + "\n").encode()
    (folder / "cases.jsonl").write_bytes(data)
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest.update(dataset_sha256=hospital_ops.sha256(data), **manifest_changes)
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return hospital_ops.sha256(data)


def lines(folder):
    return [json.loads(line) for line in (folder / "cases.jsonl").read_text().splitlines()]


def test_suite_is_frozen_complete_and_rebuilds_from_its_snapshot_alone():
    assert "hospital_ops_copilot" not in sys.modules
    assert [c.case_id for c in CASES] == MANIFEST["case_ids"] and len(CASES) == 30
    assert MANIFEST["task_slices"] == {
        "hospital_ops_missing_scope": 10,
        "hospital_ops_peer_trend": 10,
        "hospital_ops_value_unit": 10,
    }
    assert MANIFEST["dataset_sha256"] == hospital_ops.FROZEN_DATASET_SHA256
    assert MANIFEST["evidence_label"] == "Hospital Ops engine-derived development evidence"
    assert MANIFEST["split"] == "dev" and MANIFEST["release_holdout"] is False
    assert len(MANIFEST["source"]["commit"]) == 40 and len(MANIFEST["source"]["data_artifact"]["sha256"]) == 64
    snapshot = json.loads((hospital_ops.FOLDER / "source_snapshot.json").read_text())
    data, manifest = hospital_ops.build(snapshot)
    assert data == (hospital_ops.FOLDER / "cases.jsonl").read_bytes()
    assert manifest == MANIFEST
    for case in CASES:
        assert grade(case, json.dumps(case.expected))["passed"]


def test_every_case_sends_the_same_instructions_and_a_packet_with_its_evidence():
    for case in CASES:
        assert case.input.startswith("Question: ") and "\n\nFact packet:\n" in case.input
        packet = json.loads(case.input.split("\n\nFact packet:\n", 1)[1])
        ids = {s["source_id"] for s in packet["sources"]}
        assert set(case.expected["source_ids"]) <= ids
        assert set(case.expected) == set(hospital_ops.OUTPUT_SCHEMA["required"])


def test_changed_frozen_hash_is_rejected(tmp_path):
    folder, holdout = copy_suite(tmp_path)
    rows = lines(folder)
    rows[0]["expected"]["value"] = 99.9
    (folder / "cases.jsonl").write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n")
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="The case file changed"):
        hospital_ops.load_suite(folder, holdout=holdout)
    # Updating the manifest to match does not help: the frozen hash is pinned in code.
    rewrite(folder, rows)
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="is not the frozen"):
        hospital_ops.load_suite(folder, holdout=holdout)


def test_missing_or_duplicate_ids_are_rejected(tmp_path):
    folder, holdout = copy_suite(tmp_path)
    rows = lines(folder)
    frozen = rewrite(folder, rows[:-1])
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="missing hoc-scope-05"):
        hospital_ops.load_suite(folder, frozen=frozen, holdout=holdout)
    frozen = rewrite(folder, rows + [rows[3]])
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="hoc-value-04 appears more than once"):
        hospital_ops.load_suite(folder, frozen=frozen, holdout=holdout)
    frozen = rewrite(folder, rows[1:] + rows[:1])
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="order differs"):
        hospital_ops.load_suite(folder, frozen=frozen, holdout=holdout)


def test_development_cases_cannot_be_awarded_release_holdout_status(tmp_path):
    folder, holdout = copy_suite(tmp_path)
    rows = lines(folder)
    rewrite(folder, rows, release_holdout=True)
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="release-holdout status"):
        hospital_ops.load_suite(folder, holdout=holdout)
    rows[5]["split"] = "holdout"
    rewrite(folder, rows)
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="release-holdout status"):
        hospital_ops.load_suite(folder, holdout=holdout)
    folder, holdout = copy_suite(tmp_path / "again")
    registry = json.loads(holdout.read_text())
    registry["cases"] = [
        {
            "case_id": "hoc-peer-02",
            "author": "A",
            "reviewer": "B",
            "provenance": "x",
            "reviewed_expected_output": {"x": 1},
            "frozen_on": "2026-12-01",
            "previously_unused": True,
        }
    ]
    holdout.write_text(json.dumps(registry))
    with pytest.raises(hospital_ops.SuiteIntegrityError, match="hoc-peer-02"):
        hospital_ops.load_suite(folder, holdout=holdout)


def test_holdout_gate_stays_open_until_reviewed_cases_and_results_exist(tmp_path):
    assert load_holdout(hospital_ops.HOLDOUT_MANIFEST)["gate"] == "open"
    path = tmp_path / "holdout.json"
    case = {
        "author": "Ana",
        "reviewer": "Ben",
        "provenance": "CMS worksheet G, hand-checked",
        "reviewed_expected_output": {"value": 1},
        "frozen_on": "2026-12-01",
        "previously_unused": True,
    }
    cases = [{**case, "case_id": f"holdout-{i}"} for i in range(10)]
    path.write_text(json.dumps({"status": "ready", "cases": cases[:9], "results": [{"run": 1}]}))
    with pytest.raises(HoldoutError, match="cannot be marked ready"):
        load_holdout(path)
    path.write_text(json.dumps({"status": "open", "cases": cases, "results": []}))
    assert load_holdout(path)["gate"] == "open"
    path.write_text(json.dumps({"status": "ready", "cases": cases, "results": [{"run": 1}]}))
    assert load_holdout(path)["gate"] == "ready"
    path.write_text(json.dumps({"status": "open", "cases": [{**cases[0], "reviewer": "Ana"}], "results": []}))
    with pytest.raises(HoldoutError, match="reviewer other than its author"):
        load_holdout(path)
    path.write_text(
        json.dumps({"status": "open", "first_candidate_tuning_on": "2026-11-01", "cases": cases, "results": []})
    )
    with pytest.raises(HoldoutError, match="before any candidate tuning"):
        load_holdout(path)


def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    for key in HOSTED_KEYS:
        monkeypatch.delenv(key, raising=False)
    return TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})


SUITE_RUN = {"suite": "hospital_ops_model_choice", "count": 30, "category": "all", "models": ["qwen3:4b", "gemma4:e4b"]}


def test_hosted_requests_and_changed_scope_are_rejected(tmp_path, monkeypatch):
    client = studio(tmp_path, monkeypatch)
    with patch("modelroi.api.studio.request") as ollama:
        for change, message in [
            ({"models": ["mistral-small-latest", "qwen/qwen3.8-27b"]}, "local models only"),
            (
                {"models": ["ollama/modelroi/a:latest", "ollama/modelroi/b:latest"], "hosted_judge": True},
                "local models only",
            ),
            ({"count": 6}, "locked to all 30 cases"),
            ({"category": "hospital_ops_value_unit"}, "locked to all 30 cases"),
            ({"models": ["qwen3:4b"]}, "exactly two local models"),
        ]:
            if "ollama/" in str(change.get("models")):
                ollama.return_value = {"models": [{"name": "modelroi/a:latest"}, {"name": "modelroi/b:latest"}]}
            reply = client.post("/studio/benchmark", json={**SUITE_RUN, **change})
            assert reply.status_code == 422 and message in reply.text, (change, reply.text)
        ollama.return_value = {"models": [{"name": "qwen3:4b"}, {"name": "gemma4:e4b"}]}
        hosted_local_mix = client.post(
            "/studio/benchmark", json={**SUITE_RUN, "models": ["qwen3:4b", "mistral-small-latest"]}
        )
        assert hosted_local_mix.status_code == 422


def test_suite_runs_both_models_identically_with_no_judge_and_keeps_every_outcome(tmp_path, monkeypatch):
    client = studio(tmp_path, monkeypatch)
    expected = {case.input: case.expected for case in CASES}
    chats = []

    def ollama(path, body=None, timeout=None):
        if path == "/api/tags":
            return {
                "models": [
                    {
                        "name": "qwen3:4b",
                        "digest": "a" * 64,
                        "capabilities": ["completion", "thinking"],
                        "details": {"family": "qwen3", "parameter_size": "4.0B", "quantization_level": "Q4_K_M"},
                    },
                    {
                        "name": "gemma4:e4b",
                        "digest": "b" * 64,
                        "capabilities": ["completion"],
                        "details": {"family": "gemma4", "parameter_size": "8.0B", "quantization_level": "Q4_K_M"},
                    },
                ]
            }
        if path == "/api/version":
            return {"version": "0.40.16"}
        assert path == "/api/chat"
        chats.append((body, timeout))
        prompt = body["messages"][-1]["content"]
        answer = dict(expected[prompt])
        index = len([c for c in chats if c[0]["model"] == body["model"]])
        if body["model"] == "gemma4:e4b":
            if index == 1:
                raise TimeoutError("timed out")
            if index == 2:
                return {"done": True, "done_reason": "length", "message": {"content": '{"status": "answ'}}
            if index == 3:
                return {"done": True, "done_reason": "stop", "message": {"content": "The value is 7.8 percent."}}
            if index in (4, 5):
                answer["status"] = "out_of_scope"
        return {
            "done": True,
            "done_reason": "stop",
            "message": {"content": json.dumps(answer)},
            "eval_count": 40,
            "eval_duration": 10**9,
            "prompt_eval_count": 900,
        }

    def no_judge(*args, **kwargs):
        raise AssertionError("The frozen suite must not call a judge model.")

    with (
        patch("modelroi.providers.local.request", side_effect=ollama),
        patch("modelroi.api.studio.request", side_effect=ollama),
        patch("modelroi.execution.environment.request", side_effect=ollama),
        patch("modelroi.graders.quality.judge_request", side_effect=no_judge),
        patch("modelroi.api.studio.rating", side_effect=no_judge),
    ):
        report = client.post("/studio/benchmark", json=SUITE_RUN).json()
        again = client.post("/studio/benchmark", json=SUITE_RUN).json()
        summary = client.post(f"/studio/history/{report['run_id']}/summary").json()

    runs = {run["model_id"]: run for run in report["runs"]}
    assert sum(len(run["results"]) for run in report["runs"]) == 60
    assert (
        [r["case_id"] for r in runs["qwen3:4b"]["results"]]
        == MANIFEST["case_ids"]
        == [r["case_id"] for r in runs["gemma4:e4b"]["results"]]
    )
    assert runs["qwen3:4b"]["successful_cases"] == 30 and runs["gemma4:e4b"]["successful_cases"] == 25
    reasons = [r["reason"] for r in runs["gemma4:e4b"]["results"][:5]]
    assert reasons == [
        "timeout",
        "output_truncated",
        "invalid_json",
        "field_or_type_mismatch",
        "field_or_type_mismatch",
    ]
    assert all(run["judge_count"] == 0 and run["judge_mean"] is None for run in report["runs"])
    assert runs["gemma4:e4b"]["slices"]["hospital_ops_value_unit"] == {"passed": 5, "attempted": 10}

    # Both models received byte-identical instructions, packets, options and output schema, in the same order.
    by_model = {m: [c for c in chats[:60] if c[0]["model"] == m] for m in ("qwen3:4b", "gemma4:e4b")}
    for (qwen, q_timeout), (gemma, g_timeout) in zip(by_model["qwen3:4b"], by_model["gemma4:e4b"], strict=True):
        assert qwen["messages"] == gemma["messages"] and qwen["format"] == gemma["format"] == hospital_ops.OUTPUT_SCHEMA
        assert qwen["options"] == gemma["options"] == hospital_ops.OPTIONS and q_timeout == g_timeout == 300
        assert qwen["messages"][0] == {"role": "system", "content": hospital_ops.SYSTEM_PROMPT}
        assert json.dumps(expected[qwen["messages"][1]["content"]]) not in json.dumps(qwen)

    pair = report["pairs"][0]
    assert (pair["first_only"], pair["second_only"], len(pair["disagreements"])) == (5, 0, 5)
    assert pair["disagreements"][0] == {
        "case_id": "hoc-value-01",
        "task_type": "hospital_ops_value_unit",
        "first": {"passed": True, "reason": "exact_match"},
        "second": {"passed": False, "reason": "timeout"},
    }
    assert (
        report["decision"]["status"] == "inconclusive"
        and "claims no overall superiority" in report["decision"]["statement"]
    )
    assert report["suite"]["dataset_sha256"] == again["suite"]["dataset_sha256"] == hospital_ops.FROZEN_DATASET_SHA256
    assert again["runs"][0]["attempted_cases"] == report["runs"][0]["attempted_cases"] == 30
    assert report["suite"]["release_holdout"] is False and report["suite"]["holdout_gate"] == "open"
    assert report["suite"]["grader"]["version"] == MANIFEST["grader"]["version"]
    config = report["run_config"]
    assert config["ollama_version"] == "0.40.16" and config["machine"]["logical_cpus"]
    assert [m["digest"] for m in config["models"]] == ["a" * 64, "b" * 64]
    assert report["costs"] == {"provider_fees_usd": 0, "total_compute_cost": "not measured"}
    assert summary["model"].startswith("computed from the results") and "Inconclusive" in summary["text"]

    listed = client.get("/studio/history").json()
    assert {row["run_id"] for row in listed} >= {report["run_id"], again["run_id"]}
    assert next(r for r in listed if r["run_id"] == report["run_id"])["suite"] == "Hospital Ops model choice"
    saved = client.get(f"/studio/history/{report['run_id']}").json()
    assert sum(len(run["results"]) for run in saved["runs"]) == 60 and saved["decision"] == report["decision"]


def test_a_clear_paired_difference_is_reported_without_overall_claims():
    from modelroi.api.studio import decide, paired

    case = {"task_type": "hospital_ops_value_unit", "reason": "exact_match", "status": "completed"}
    a = {
        "model_id": "a",
        "attempted_cases": 30,
        "successful_cases": 30,
        "results": [{**case, "case_id": f"c{i}", "passed": True} for i in range(30)],
    }
    b = {
        "model_id": "b",
        "attempted_cases": 30,
        "successful_cases": 20,
        "results": [{**case, "case_id": f"c{i}", "passed": i >= 10} for i in range(30)],
    }
    pair = paired([a, b])[0]
    decision = decide([a, b], pair)
    assert decision["status"] == "difference_detected" and decision["preferred"] == "a"
    assert "these 30 development cases only" in decision["statement"]


def test_suite_info_reports_integrity(tmp_path, monkeypatch):
    client = studio(tmp_path, monkeypatch)
    info = client.get("/studio/suites/hospital_ops_model_choice").json()
    assert info["ok"] and info["case_count"] == 30 and info["holdout_status"] == "open"
    with patch.object(hospital_ops, "FROZEN_DATASET_SHA256", "0" * 64):
        broken = client.get("/studio/suites/hospital_ops_model_choice").json()
        assert not broken["ok"] and "frozen" in broken["error"]
        reply = client.post("/studio/benchmark", json=SUITE_RUN)
        assert reply.status_code == 409 and "nothing ran" in reply.json()["detail"]


def test_an_ollama_refusal_keeps_its_explanation_as_the_miss_reason():
    import io
    from urllib.error import HTTPError

    from modelroi.execution.local_run import run

    refused = HTTPError(
        "http://127.0.0.1:11434/api/chat",
        400,
        "Bad Request",
        {},
        io.BytesIO(b'{"error":"Failed to initialize samplers"}'),
    )
    tags = {"models": [{"name": "qwen3:4b", "capabilities": ["completion"]}]}
    with patch("modelroi.providers.local.request", side_effect=[tags] + [refused] * 2):
        result = run(
            CASES[:2],
            model="qwen3:4b",
            generate_options={
                "system": hospital_ops.SYSTEM_PROMPT,
                "response_format": hospital_ops.OUTPUT_SCHEMA,
                "options": hospital_ops.OPTIONS,
                "timeout": 300,
            },
            response_schema=hospital_ops.OUTPUT_SCHEMA,
        )
    row = result["results"][0]
    assert row["reason"] == "inference_error" and not row["passed"]
    assert row["error"] == "Ollama could not run qwen3:4b: Failed to initialize samplers"
