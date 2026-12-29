"""Acceptance tests for multi-turn workflow replay."""

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modelroi.api.main import app
from modelroi.chat_context import chat_budget
from modelroi.datasets.workflows import load_workflows, select
from modelroi.execution.replay import bounded, replay
from modelroi.graders.turn_checks import evaluate

FIXTURES, DIGEST = load_workflows()
WORKFLOWS = FIXTURES.workflows


def answer(turn):
    """A correct answer built from the turn's own checks."""
    return {c.path: (c.value[0] if c.rule == "one_of" else c.value) for c in turn.checks}


class Scripted:
    """A deterministic responder. ``fail`` maps a turn ID to the wrong output it should give for a model."""

    def __init__(self, fail=None):
        self.fail = fail or {}
        self.calls = []
        self.queue = {}

    def __call__(self, model, prompt, history, system, options):
        order = self.queue.setdefault(model, iter([t for w in self.workflows for t in w.turns]))
        turn = next(order)
        assert prompt == turn.user
        self.calls.append(
            {
                "model": model,
                "turn_id": turn.turn_id,
                "history": json.loads(json.dumps(history)),
                "system": system,
                "options": dict(options),
            }
        )
        wrong = self.fail.get((model, turn.turn_id), self.fail.get(turn.turn_id))
        output = wrong if wrong is not None else json.dumps(answer(turn))
        return {"output": output, "latency_ms": 12.5, "done_reason": "stop", "input_tokens": 100, "output_tokens": 20}

    def run(self, workflows, models):
        self.workflows = workflows
        return replay(workflows, models, FIXTURES.system, generate_fn=self)


def stable(report):
    """The report without values that legitimately differ between identical runs."""
    data = json.loads(json.dumps(report))
    for key in ("run_id", "started_at", "finished_at"):
        data.pop(key)
    return data


def test_fixtures_are_twelve_versioned_three_turn_workflows_whose_expected_answers_pass():
    assert FIXTURES.set_version == "workflows-v1" and len(WORKFLOWS) == 12
    assert all(len(w.turns) == 3 and w.version == 1 for w in WORKFLOWS)
    assert len({w.workflow_id for w in WORKFLOWS}) == 12
    for w in WORKFLOWS:
        for turn in w.turns:
            assert evaluate(json.dumps(answer(turn)), [c.model_dump() for c in turn.checks])["passed"], turn.turn_id


def test_first_failure_is_found_in_every_intentionally_failing_workflow():
    # Each workflow breaks at a different turn: 1, 2, 3, 1, 2, 3, ...
    targets = {w.workflow_id: w.turns[i % 3].turn_id for i, w in enumerate(WORKFLOWS)}
    responder = Scripted({turn_id: json.dumps({"unexpected": True}) for turn_id in targets.values()})
    run = responder.run(WORKFLOWS, ["qwen3:4b"])["runs"][0]
    for workflow in run["workflows"]:
        assert workflow["passed"] is False
        assert workflow["first_failed_turn"] == targets[workflow["workflow_id"]]
    assert run["summary"]["first_failure_by_turn"] == {"1": 4, "2": 4, "3": 4}
    assert run["summary"]["completed"] == 0 and run["summary"]["turns_passed"] == 24


def test_a_correct_final_answer_cannot_hide_an_earlier_required_failure():
    wrong_total = json.dumps({"invoice_id": "INV-4417", "vendor": "Northwind Medical Supply", "total_usd": 1428.5})
    responder = Scripted({"invoice-correction/t1": wrong_total})
    run = responder.run(WORKFLOWS[:2], ["qwen3:4b"])["runs"][0]
    invoice = run["workflows"][0]
    assert [t["passed"] for t in invoice["turns"]] == [False, True, True]
    assert invoice["final_turn_passed"] is True and invoice["passed"] is False
    assert invoice["first_failed_turn"] == "invoice-correction/t1" and invoice["first_failed_check"] == "total"
    failed = invoice["turns"][0]["checks"][2]
    assert (failed["check_id"], failed["expected"], failed["actual"], failed["passed"]) == (
        "total",
        1248.5,
        1428.5,
        False,
    )
    assert run["summary"]["hidden_failures"] == 1 and run["summary"]["final_turn_passed"] == 2


def test_identical_mock_runs_reproduce_results_counts_and_ids():
    fail = {"meeting-schedule/t2": '{"meetings": ["A", "B"], "total_minutes": 90}', "vendor-dedupe/t3": "not json"}
    first = Scripted(fail).run(WORKFLOWS, ["qwen3:4b", "gemma4:e4b"])
    second = Scripted(fail).run(WORKFLOWS, ["qwen3:4b", "gemma4:e4b"])
    assert stable(first) == stable(second)
    for run in first["runs"]:
        assert [w["workflow_id"] for w in run["workflows"]] == [w.workflow_id for w in WORKFLOWS]
        assert [w["version"] for w in run["workflows"]] == [1] * 12
        assert [t["turn_id"] for w in run["workflows"] for t in w["turns"]] == [
            t.turn_id for w in WORKFLOWS for t in w.turns
        ]
        assert run["summary"]["completed"] == 10 and run["summary"]["turns"] == 36


def test_models_keep_separate_bounded_sessions_and_identical_inputs():
    responder = Scripted({("qwen3:4b", "reference-recall/t1"): '{"acknowledged": true, "note": "QWEN-ONLY"}'})
    report = responder.run(WORKFLOWS, ["qwen3:4b", "gemma4:e4b"])
    by_model = {m: [c for c in responder.calls if c["model"] == m] for m in ("qwen3:4b", "gemma4:e4b")}
    assert not any("QWEN-ONLY" in json.dumps(c["history"]) for c in by_model["gemma4:e4b"])
    assert any("QWEN-ONLY" in json.dumps(c["history"]) for c in by_model["qwen3:4b"])
    for qwen, gemma in zip(by_model["qwen3:4b"], by_model["gemma4:e4b"], strict=True):
        assert (
            qwen["turn_id"] == gemma["turn_id"]
            and qwen["system"] == gemma["system"]
            and qwen["options"] == gemma["options"]
        )
        assert qwen["options"]["num_ctx"] == chat_budget().tokens
    # Every workflow starts from an empty conversation, and later turns see only this model's own earlier answers.
    starts = [c for c in by_model["gemma4:e4b"] if c["turn_id"].endswith("/t1")]
    assert all(c["history"] == [] for c in starts)
    third = next(c for c in by_model["gemma4:e4b"] if c["turn_id"] == "invoice-correction/t3")
    assert [m["role"] for m in third["history"]] == ["user", "assistant", "user", "assistant"]
    assert report["runs"][1]["workflows"][0]["turns"][2]["context_turns"] == 2


def test_context_stays_within_the_existing_memory_budget(monkeypatch):
    monkeypatch.setenv("MODELROI_CHAT_CONTEXT", "standard")
    budget = chat_budget()
    long = [("q" * 3000, "a" * 5000)] * 10
    context = bounded(long, budget)
    assert sum(len(m["content"]) for m in context) <= budget.characters
    assert len(context) // 2 <= budget.turns
    assert all(len(m["content"]) <= budget.question_characters for m in context if m["role"] == "user")
    responder = Scripted({"invoice-correction/t1": "x" * 6000})
    run = responder.run(WORKFLOWS[:1], ["qwen3:4b"])["runs"][0]
    assert all(c["options"]["num_ctx"] == 4096 for c in responder.calls)
    assert all(t["context_characters"] <= budget.characters for t in run["workflows"][0]["turns"])


def test_errors_timeouts_and_truncation_fail_the_turn_with_their_reason():
    calls = iter(range(100))

    def flaky(model, prompt, history, system, options):
        n = next(calls)
        if n == 0:
            raise TimeoutError("timed out")
        if n == 1:
            return {"output": '{"total_usd": 1284.5', "done_reason": "length"}
        return {"output": "{}", "done_reason": "stop"}

    run = replay(WORKFLOWS[:1], ["qwen3:4b"], FIXTURES.system, generate_fn=flaky)["runs"][0]
    first, second, _ = run["workflows"][0]["turns"]
    assert (first["passed"], first["reason"], first["failed_check"]) == (False, "timeout", "answer_received")
    assert (second["passed"], second["reason"]) == (False, "truncated")
    assert run["workflows"][0]["first_failed_turn"] == "invoice-correction/t1"


def test_turn_checks_are_strict_about_types_nulls_and_tolerance():
    check = [{"check_id": "n", "rule": "equals", "path": "n", "value": 1, "required": True}]
    assert not evaluate('{"n": true}', check)["passed"]
    assert evaluate('{"n": 1.0}', check)["passed"]
    assert not evaluate('{"n": "1"}', check)["passed"]
    null = [{"check_id": "m", "rule": "equals", "path": "m", "value": None, "required": True}]
    assert evaluate('{"m": null}', null)["passed"] and evaluate("{}", null)["passed"]
    assert not evaluate('{"m": 0}', null)["passed"]
    money = [{"check_id": "t", "rule": "equals", "path": "t", "value": 6.8, "tolerance": 0.005, "required": True}]
    assert evaluate('{"t": 6.804}', money)["passed"] and not evaluate('{"t": 6.81}', money)["passed"]
    assert evaluate('```json\n{"t": 6.8}\n```', money)["json_fenced"]
    optional = [{"check_id": "o", "rule": "equals", "path": "o", "value": 1, "required": False}]
    assert evaluate('{"o": 2}', optional)["passed"]
    with pytest.raises(ValueError, match="Unknown workflow"):
        select(FIXTURES, ["nope"])


def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    return TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})


def test_api_replays_locally_without_a_judge_or_reasoning_and_stores_every_turn(tmp_path, monkeypatch):
    client = studio(tmp_path, monkeypatch)
    order = {
        "qwen3:4b": iter([t for w in WORKFLOWS[:3] for t in w.turns]),
        "gemma4:e4b": iter([t for w in WORKFLOWS[:3] for t in w.turns]),
    }
    payloads = []

    def ollama(path, body=None, timeout=None):
        if path == "/api/tags":
            return {
                "models": [
                    {"name": "qwen3:4b", "digest": "a" * 64, "capabilities": ["completion", "thinking"]},
                    {"name": "gemma4:e4b", "digest": "b" * 64, "capabilities": ["completion"]},
                ]
            }
        if path == "/api/version":
            return {"version": "0.40.16"}
        payloads.append(body)
        turn = next(order[body["model"]])
        output = json.dumps(answer(turn))
        if body["model"] == "gemma4:e4b" and turn.turn_id == "purchase-order-change/t2":
            output = json.dumps({**answer(turn), "gloves_qty": 12})
        return {
            "done": True,
            "done_reason": "stop",
            "eval_count": 10,
            "eval_duration": 10**8,
            "message": {"role": "assistant", "content": output, "thinking": "SECRET-REASONING"},
        }

    def no_judge(*args, **kwargs):
        raise AssertionError("Workflow replay must not call a judge model.")

    ids = [w.workflow_id for w in WORKFLOWS[:3]]
    with (
        patch("modelroi.providers.local.request", side_effect=ollama),
        patch("modelroi.api.studio.request", side_effect=ollama),
        patch("modelroi.execution.environment.request", side_effect=ollama),
        patch("modelroi.graders.quality.judge_request", side_effect=no_judge),
    ):
        catalogue = client.get("/studio/workflows").json()
        report = client.post("/studio/replay", json={"models": ["qwen3:4b", "gemma4:e4b"], "workflow_ids": ids}).json()
        summary = client.post(f"/studio/history/{report['run_id']}/summary").json()
        trends = client.get("/studio/analytics/workflows").json()
    assert catalogue["set_sha256"] == DIGEST and len(catalogue["workflows"]) == 12
    assert "SECRET-REASONING" not in json.dumps(report)
    assert payloads[0]["think"] is False and "think" not in next(p for p in payloads if p["model"] == "gemma4:e4b")
    assert payloads[0]["messages"][0] == {"role": "system", "content": FIXTURES.system}
    qwen, gemma = report["runs"]
    assert (qwen["summary"]["completed"], gemma["summary"]["completed"]) == (3, 2)
    assert gemma["workflows"][1]["first_failed_turn"] == "purchase-order-change/t2"
    assert report["pairs"][0]["disagreements"][0]["workflow_id"] == "purchase-order-change"
    assert report["replay"]["set_sha256"] == DIGEST and [w["workflow_id"] for w in report["replay"]["workflows"]] == ids
    assert report["replay"]["judge"] is None and report["replay"]["reasoning_stored"] is False
    assert [m["digest"] for m in report["run_config"]["models"]] == ["a" * 64, "b" * 64]
    assert summary["model"].startswith("computed from the results") and "completed 2 of 3" in summary["text"]
    trend = {row["model"]: row for row in trends}
    assert trend["gemma4:e4b"]["workflows"] == 3 and trend["gemma4:e4b"]["completed"] == 2
    assert trend["gemma4:e4b"]["first_failure_turn_2"] == 1
    listed = next(r for r in client.get("/studio/history").json() if r["run_id"] == report["run_id"])
    assert listed["suite"] == "Workflow replay"
    from modelroi.storage.history import connection

    with connection() as db:
        rows = db.execute(
            "SELECT count(*), sum(passed) FROM workflow_turns WHERE run_id=?", (report["run_id"],)
        ).fetchone()
    assert rows == (18, 17)


def test_api_rejects_hosted_models_and_unknown_workflows(tmp_path, monkeypatch):
    client = studio(tmp_path, monkeypatch)
    hosted = client.post("/studio/replay", json={"models": ["mistral-small-latest"]})
    assert hosted.status_code == 422 and "local models only" in hosted.text
    with patch("modelroi.api.studio.request", return_value={"models": [{"name": "qwen3:4b"}]}):
        unknown = client.post("/studio/replay", json={"models": ["qwen3:4b"], "workflow_ids": ["made-up"]})
        missing = client.post("/studio/replay", json={"models": ["gemma4:e4b"]})
    assert unknown.status_code == 422 and "Unknown workflow" in unknown.text
    assert missing.status_code == 422 and "ollama pull gemma4:e4b" in missing.text
