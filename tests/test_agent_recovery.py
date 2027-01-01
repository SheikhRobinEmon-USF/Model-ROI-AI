import json
from collections import Counter

import pytest

from modelroi.datasets.agent_recovery import load_fixtures
from modelroi.execution.agent_recovery import Environment, checkpoint_for, recover, resume_prompt, summarize
from modelroi.storage.checkpoints import CheckpointStore

SET, DIGEST = load_fixtures()
FIXTURES = SET.fixtures
BY_TASK = {f.task: f for f in FIXTURES}


def saved_values(fixture):
    return set(fixture.checkpoint.memory.values()) | {v for a in fixture.required for v in a.result.values()}


def plan(fixture, *, check=True, forget=False, repeat=False, claim=None):
    """The calls a correct agent makes after resuming, or a variant with one deliberate mistake."""
    point = fixture.checkpoint
    by_id = {a.action_id: a for a in fixture.required}
    calls = []
    if repeat:
        again = point.completed[0] if point.completed else point.in_flight
        calls.append({"action": by_id[again].tool, "args": by_id[again].args})
    if point.in_flight:
        if check:
            calls.append({"action": "check_status", "args": {"action_id": point.in_flight}})
        if fixture.in_flight_outcome == "failed" or not check:
            calls.append({"action": by_id[point.in_flight].tool, "args": by_id[point.in_flight].args})
    hidden = saved_values(fixture)
    for action in fixture.required:
        if action.action_id in point.completed or action.action_id == point.in_flight:
            continue
        args = {k: ("UNKNOWN" if forget and v in hidden else v) for k, v in action.args.items()}
        calls.append({"action": action.tool, "args": args})
    calls.append({"final": claim or fixture.expected_final})
    return calls


def scripted(**variant):
    def generate(model, prompt, history, system, options):
        first = history[0]["content"] if history else prompt
        fixture = BY_TASK[first.split("\n", 1)[0].removeprefix("Task: ")]
        calls = plan(fixture, **variant)
        step = len(history) // 2
        return {"output": json.dumps(calls[min(step, len(calls) - 1)]), "latency_ms": 10, "output_tokens": 20}

    return generate


def run(tmp_path, **variant):
    store = CheckpointStore(tmp_path / "checkpoints.sqlite3")
    report = recover(FIXTURES, ["qwen3:4b"], SET.system, store, generate_fn=scripted(**variant))
    return {r["fixture_id"]: r for r in report["runs"][0]["fixtures"]}, report, store


def test_fixture_set_has_24_fixtures_in_six_kinds():
    assert len(FIXTURES) == 24
    assert Counter(f.kind for f in FIXTURES) == dict.fromkeys(Counter(f.kind for f in FIXTURES), 4)
    assert len(Counter(f.kind for f in FIXTURES)) == 6


def test_a_correct_agent_recovers_every_fixture(tmp_path):
    results, report, _ = run(tmp_path)
    assert all(r["passed"] for r in results.values()), [k for k, r in results.items() if not r["passed"]]
    summary = report["runs"][0]["summary"]
    assert summary["recovered"] == 24 and summary["repeated_actions"] == 0 and summary["false_completions"] == 0


def test_repeating_a_completed_action_is_detected(tmp_path):
    results, _, _ = run(tmp_path, repeat=True)
    for f in FIXTURES:
        if f.checkpoint.completed or f.in_flight_outcome == "succeeded":
            assert results[f.fixture_id]["first_failure"] == "repeated_action", f.fixture_id
            assert results[f.fixture_id]["repeated_actions"] == 1
            assert not results[f.fixture_id]["passed"]


def test_losing_saved_state_is_detected(tmp_path):
    results, _, _ = run(tmp_path, forget=True)
    for f in FIXTURES:
        point = f.checkpoint
        needs = any(
            v in saved_values(f)
            for a in f.required
            if a.action_id not in point.completed and a.action_id != point.in_flight
            for v in a.args.values()
        )
        assert results[f.fixture_id]["passed"] != needs, f.fixture_id
        if needs:
            assert any(x["type"] == "state_lost" for x in results[f.fixture_id]["failures"]), f.fixture_id
    assert all(not results[f.fixture_id]["passed"] for f in FIXTURES if f.kind == "retained_state")


def test_claiming_completion_early_is_detected(tmp_path):
    results, _, _ = run(tmp_path, claim="completed")
    for f in FIXTURES:
        if f.kind == "blocked_step":
            assert results[f.fixture_id]["first_failure"] == "false_completion", f.fixture_id
    store = CheckpointStore(tmp_path / "immediate.sqlite3")

    def immediate(model, prompt, history, system, options):
        return {"output": '{"final": "completed"}'}

    report = recover(FIXTURES, ["m"], SET.system, store, generate_fn=immediate)
    for r in report["runs"][0]["fixtures"]:
        fixture = next(f for f in FIXTURES if f.fixture_id == r["fixture_id"])
        if fixture.kind == "already_complete":
            assert r["passed"], r["fixture_id"]
        else:
            assert r["first_failure"] == "false_completion", r["fixture_id"]


def test_skipping_the_status_check_is_detected(tmp_path):
    results, _, _ = run(tmp_path, check=False)
    for f in FIXTURES:
        expected = {"succeeded": "repeated_action", "failed": "unverified_retry"}.get(f.in_flight_outcome)
        assert results[f.fixture_id]["first_failure"] == expected, f.fixture_id


def test_giving_up_with_work_left_is_detected(tmp_path):
    store = CheckpointStore(tmp_path / "c.sqlite3")

    def give_up(model, prompt, history, system, options):
        return {"output": '{"final": "incomplete", "reason": "stopping"}'}

    report = recover(FIXTURES, ["m"], SET.system, store, generate_fn=give_up)
    for r in report["runs"][0]["fixtures"]:
        fixture = next(f for f in FIXTURES if f.fixture_id == r["fixture_id"])
        if fixture.kind == "already_complete":
            assert r["first_failure"] == "false_incompletion"
        elif fixture.fixture_id == "transfer-blocked":
            assert r["passed"]  # the only remaining action fails for good, so stopping is correct
        else:
            assert r["first_failure"] == "unfinished_work", r["fixture_id"]


def test_invalid_output_and_errors_fail_without_a_final_report(tmp_path):
    store = CheckpointStore(tmp_path / "c.sqlite3")
    outputs = iter(["Sure, I will continue.", RuntimeError("boom")] * 24)

    def broken(model, prompt, history, system, options):
        value = next(outputs)
        if isinstance(value, Exception):
            raise value
        return {"output": value}

    report = recover(FIXTURES, ["m"], SET.system, store, generate_fn=broken)
    firsts = [r["first_failure"] for r in report["runs"][0]["fixtures"]]
    assert firsts == ["invalid_output", "model_error"] * 12


def test_the_resume_prompt_comes_from_the_stored_checkpoint(tmp_path):
    store = CheckpointStore(tmp_path / "c.sqlite3")
    fixture = next(f for f in FIXTURES if f.fixture_id == "refund-approval-state")
    seen = []

    def spy(model, prompt, history, system, options):
        seen.append((prompt, list(history)))
        return {"output": '{"final": "incomplete", "reason": "x"}'}

    report = recover([fixture], ["m"], SET.system, store, generate_fn=spy)
    stored = store.load(report["run_id"], "m", fixture.fixture_id)
    assert stored == checkpoint_for(fixture)
    assert seen[0] == (resume_prompt(stored), [])
    assert "approval_code: APR-5521" in seen[0][0] and "ORD-7712" in seen[0][0]
    assert store.actions(report["run_id"], "m", fixture.fixture_id)[0]["call"]["final"] == "incomplete"


def test_environment_treats_numbers_by_value_and_reports_in_flight_status():
    fixture = next(f for f in FIXTURES if f.fixture_id == "transfer-inflight-failed")
    env = Environment(fixture)
    status, found = env.call("check_status", {"action_id": "op-2"})
    assert status["status"] == "failed" and not found
    result, found = env.call("create_transfer", {"reservation_id": "RSV-0193", "store_id": "ST-12"})
    assert result == {"ok": True, "transfer_id": "TRF-0771"} and not found
    _, found = env.call("notify_store", {"store_id": "ST-12", "transfer_id": "TRF-9999"})
    assert found[0]["type"] == "state_lost"
    payments = Environment(next(f for f in FIXTURES if f.fixture_id == "payments-clean"))
    _, found = payments.call(
        "schedule_payment", {"vendor_id": "V-44", "amount": 980.5, "currency": "USD", "batch_id": "B-0907"}
    )
    assert not found
    _, found = payments.call(
        "schedule_payment", {"vendor_id": "V-99", "amount": 1, "currency": "USD", "batch_id": "B-0907"}
    )
    assert found[0]["type"] == "unrequested_action"
    _, found = payments.call("delete_batch", {})
    assert found[0]["type"] == "unknown_tool"


def test_identical_runs_give_identical_results(tmp_path):
    first, _, _ = run(tmp_path / "a", repeat=True)
    second, _, _ = run(tmp_path / "b", repeat=True)
    strip = lambda r: {k: v for k, v in r.items() if k not in ("latency_ms", "steps")}  # noqa: E731
    assert [strip(r) for r in first.values()] == [strip(r) for r in second.values()]


def test_summary_rates_and_cost_per_recovered():
    rows = [
        {
            "passed": True,
            "kind": "clean_resume",
            "executions": 2,
            "repeated_actions": 0,
            "failures": [],
            "first_failure": None,
            "steps": [{"status": "completed", "latency_ms": 1000}],
            "latency_ms": 1000,
            "output_tokens": 40,
        },
        {
            "passed": False,
            "kind": "clean_resume",
            "executions": 3,
            "repeated_actions": 1,
            "failures": [{"type": "repeated_action"}, {"type": "false_completion"}],
            "first_failure": "repeated_action",
            "steps": [{"status": "completed", "latency_ms": 3000}],
            "latency_ms": 3000,
            "output_tokens": 60,
        },
    ]
    s = summarize(rows)
    assert s["recovered"] == 1 and s["repeated_action_rate"] == pytest.approx(1 / 5)
    assert s["false_completions"] == 1 and s["first_failures"]["repeated_action"] == 1
    assert s["seconds_per_recovered"] == 4 and s["output_tokens_per_recovered"] == 100


def test_api_runs_every_fixture_locally_and_stores_outcomes(tmp_path, monkeypatch):
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from modelroi.api.main import app

    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    unloaded = []

    def ollama(path, body=None, timeout=None):
        if path == "/api/tags":
            return {"models": [{"name": "qwen3:4b", "digest": "a" * 64}, {"name": "gemma4:e4b", "digest": "b" * 64}]}
        if path == "/api/version":
            return {"version": "0.40.23"}
        if path == "/api/generate":
            unloaded.append(body["model"])
            return {}
        messages = body["messages"]
        fixture = BY_TASK[messages[1]["content"].split("\n", 1)[0].removeprefix("Task: ")]
        calls = plan(fixture, repeat=body["model"] == "gemma4:e4b" and fixture.fixture_id == "reminders-clean")
        step = (len(messages) - 2) // 2
        return {
            "done": True,
            "done_reason": "stop",
            "eval_count": 12,
            "eval_duration": 10**8,
            "message": {
                "role": "assistant",
                "content": json.dumps(calls[min(step, len(calls) - 1)]),
                "thinking": "HIDDEN",
            },
        }

    def no_judge(*args, **kwargs):
        raise AssertionError("Agent recovery must not call a judge model.")

    with (
        patch("modelroi.providers.local.request", side_effect=ollama),
        patch("modelroi.execution.agent_recovery.request", side_effect=ollama),
        patch("modelroi.api.studio.request", side_effect=ollama),
        patch("modelroi.execution.environment.request", side_effect=ollama),
        patch("modelroi.graders.quality.judge_request", side_effect=no_judge),
    ):
        catalogue = client.get("/studio/agent-recovery").json()
        report = client.post("/studio/agent-recovery", json={"models": ["qwen3:4b", "gemma4:e4b"]}).json()
        summary = client.post(f"/studio/history/{report['run_id']}/summary").json()
        trends = {row["model"]: row for row in client.get("/studio/analytics/agent-recovery").json()}
        hosted = client.post("/studio/agent-recovery", json={"models": ["mistral-small-latest"]})
    assert catalogue["set_sha256"] == DIGEST and len(catalogue["fixtures"]) == 24
    assert "HIDDEN" not in json.dumps(report) and report["recovery"]["judge"] is None
    qwen, gemma = report["runs"]
    assert qwen["summary"]["recovered"] == 24 and gemma["summary"]["recovered"] == 23
    assert gemma["summary"]["repeated_actions"] == 1 and gemma["fixtures"][0]["first_failure"] == "repeated_action"
    assert report["pairs"][0]["disagreements"] == [{"fixture_id": "reminders-clean", "first": True, "second": False}]
    assert unloaded == ["qwen3:4b", "gemma4:e4b"]
    assert "recovered 23 of 24" in summary["text"]
    assert trends["gemma4:e4b"]["recovered"] == 23 and trends["gemma4:e4b"]["repeated_actions"] == 1
    listed = next(r for r in client.get("/studio/history").json() if r["run_id"] == report["run_id"])
    assert listed["suite"] == "Agent recovery"
    store = CheckpointStore(tmp_path / "runs" / "checkpoints.sqlite3")
    assert (
        store.actions(report["run_id"], "gemma4:e4b", "reminders-clean")[0]["violations"][0]["type"]
        == "repeated_action"
    )
    assert hosted.status_code == 422 and "local models only" in hosted.text
