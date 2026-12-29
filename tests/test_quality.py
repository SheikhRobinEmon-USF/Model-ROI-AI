import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modelroi.api.main import app
from modelroi.graders.quality import MODEL, rating


def reply(content):
    return {"done": True, "message": {"content": json.dumps(content)}}


@pytest.mark.parametrize("score", range(11))
def test_every_grade(score):
    with patch("modelroi.graders.quality.request", return_value=reply({"score": score, "reason": " Clear. "})) as call:
        result = rating("Question", "Answer")
    assert (result["score"], result["reason"], result["model"]) == (score, "Clear.", MODEL)
    assert call.call_count == 1
    assert call.call_args.args[1]["model"] == MODEL


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        [],
        {"score": True, "reason": "yes"},
        {"score": 11, "reason": "yes"},
        {"score": -1, "reason": "yes"},
        {"score": 7, "reason": " "},
        {"score": "8/20", "reason": "yes"},
    ],
)
def test_invalid_verdict_retried_then_rejected(invalid):
    with patch("modelroi.graders.quality.request", return_value=reply(invalid)) as call:
        with pytest.raises(ValueError, match="two attempts"):
            rating("q", "a")
        assert call.call_count == 2


def test_live_grading_and_saved_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path))
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    models = ["qwen3:4b", "gemma4:e4b"]
    prompt = {"models": models, "prompt": "What is 2 + 2?"}
    assert client.post("/studio/prompt", json={**prompt, "models": ["phi4-mini:3.8b"]}).status_code == 422
    valid = reply({"score": 10, "reason": "The sum is correct."})
    with (
        patch("modelroi.prompt_compare.generate", side_effect=[{"output": "4"}, {"output": "Four"}]),
        patch("modelroi.graders.quality.request", side_effect=[TimeoutError(), {"done": False}, valid]),
    ):
        events = [json.loads(line) for line in client.post("/studio/live/prompt", json=prompt).text.splitlines()]
    report = events[-1]["report"]
    first, second = report["answers"]
    assert "judge_error" in first and "judge" not in first
    assert second["judge"]["score"] == 10
    path = "/studio/history/" + report["run_id"]
    with patch("modelroi.graders.quality.request", return_value=valid) as judge:
        graded = client.post(path + "/grade").json()
    assert judge.call_count == 1
    assert graded == client.get(path).json()
    assert all(
        row["judge"]["reason"] == "The sum is correct." and "judge_error" not in row for row in graded["answers"]
    )


@pytest.mark.parametrize(("score", "key"), [("8", "reason"), ("8/10", "comment"), (8.0, "feedback")])
def test_equivalent_verdicts(score, key):
    with patch(
        "modelroi.graders.quality.request", return_value=reply({"score": score, key: "Mostly correct."})
    ) as call:
        assert rating("q", "a")["score"] == 8
        assert call.call_count == 1


def test_empty_comment_triggers_targeted_repair():
    with patch(
        "modelroi.graders.quality.request",
        side_effect=[reply({"score": 4, "reason": ""}), reply({"score": 4, "reason": "Missing the date."})],
    ) as call:
        assert rating("q", "a")["reason"] == "Missing the date."
        assert "nonempty sentence" in call.call_args.args[1]["messages"][-1]["content"]


def test_live_phases_match_actual_work(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path))
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    with (
        patch("modelroi.prompt_compare.generate", return_value={"output": "4"}),
        patch("modelroi.graders.quality.request", return_value=reply({"score": 10, "reason": "Correct."})),
    ):
        response = client.post("/studio/live/prompt", json={"models": ["qwen3:4b"], "prompt": "2+2?"})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [e["phase"] for e in events if e["event"] == "status"] == ["prepare", "generate", "grade", "save"]
    assert events[-1]["event"] == "complete"


def test_reference_is_saved_and_only_used_for_grading(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELROI_ENABLE_LOCAL", "true")
    monkeypatch.setenv("MODELROI_HISTORY_DIR", str(tmp_path))
    client = TestClient(app, base_url="http://127.0.0.1", headers={"origin": "http://127.0.0.1"})
    with (
        patch("modelroi.prompt_compare.generate", return_value={"output": "Blue"}) as candidate,
        patch("modelroi.graders.quality.request", return_value=reply({"score": 10, "reason": "Matches."})) as judge,
    ):
        report = client.post(
            "/studio/prompt", json={"models": ["qwen3:4b"], "prompt": "Color?", "reference_answer": "Royal blue"}
        ).json()
    candidate.assert_called_once_with("qwen3:4b", "Color?")
    assert "Royal blue" in judge.call_args.args[1]["messages"][1]["content"]
    assert client.get("/studio/history/" + report["run_id"]).json()["reference_answer"] == "Royal blue"


def test_missing_or_unreachable_local_judge_explains_the_fix():
    import io
    from urllib.error import HTTPError, URLError

    missing = HTTPError(
        "http://127.0.0.1:11434/api/chat", 404, "Not Found", {}, io.BytesIO(b'{"error":"model not found"}')
    )
    with patch("modelroi.graders.quality.request", side_effect=missing):
        with pytest.raises(ValueError, match="In Terminal run: ollama pull gpt-oss:20b"):
            rating("Task", "Answer")
    with patch("modelroi.graders.quality.request", side_effect=URLError("refused")):
        with pytest.raises(ValueError, match="Ollama is not responding"):
            rating("Task", "Answer")
    broken = HTTPError(
        "http://127.0.0.1:11434/api/chat", 500, "Server Error", {}, io.BytesIO(b'{"error":"out of memory"}')
    )
    with patch("modelroi.graders.quality.request", side_effect=broken):
        with pytest.raises(ValueError, match="out of memory"):
            rating("Task", "Answer")
