"""Regenerate the README screenshots in docs/images.

Every API response is replaced with the SAMPLE DATA below, so the pictures show the
interface, not measured model performance. Start the studio API first:

    MODELROI_ENABLE_LOCAL=true python -m uvicorn modelroi.api.main:app --port 8598
    python web/capture_screens.py
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.getenv("MODELROI_URL", "http://127.0.0.1:8598/")
OUT = Path(__file__).resolve().parents[1] / "docs" / "images"
now = datetime.now(UTC)

MODELS = [
    dict(id="qwen3:4b", name="Qwen3 4B", installed=True),
    dict(id="gemma4:e4b", name="Gemma 4 E4B", installed=True),
    dict(
        id="ollama/modelroi/support-analyst-v1:latest",
        name="modelroi/support-analyst-v1:latest",
        label="support-analyst-v1",
        custom=True,
        installed=True,
        size=2_490_000_000,
        parameters="3.9B",
        quantization="Q4_K_M",
        created_here=True,
    ),
]
PROMPT = "A clinic's revenue grew 12% to $4.2M while costs rose 9% to $3.1M. What happened to its operating margin?"


def judge(score, reason):
    return dict(
        score=score,
        reason=reason,
        scope="Answer quality",
        criteria={},
        model="gpt-oss:20b",
        rubric_version="quality-v2",
        dimensions=dict(
            correctness=score,
            relevance=min(10, score + 1),
            completeness=score,
            instruction_following=min(10, score + 1),
            faithfulness=None,
        ),
    )


def answer(model, score, ms, output, reason):
    return dict(
        requested_model=model,
        status="Answered",
        output=output,
        latency_ms=ms,
        input_tokens=212,
        output_tokens=340,
        decode_tokens_per_second=41.3,
        judge=judge(score, reason),
    )


CHAT = dict(
    run_id="11111111-1111-4111-8111-111111111111",
    started_at=now.isoformat(),
    model_id="Qwen3 4B / Gemma 4 E4B",
    evidence_type="custom_prompt",
    prompt=PROMPT,
    answers=[
        answer(
            "qwen3:4b",
            6.5,
            4210,
            "The margin went up because revenue grew more than costs. It is now roughly 26%.",
            "Reaches the right direction and final margin but omits the starting margin and the size of the change.",
        ),
        answer(
            "gemma4:e4b",
            9,
            2890,
            "Operating margin before: revenue was $3.75M and costs $2.844M, so margin was 24.2%.\n\n"
            "After: ($4.2M − $3.1M) / $4.2M = 26.2%.\n\n"
            "The margin improved by about 2.0 percentage points because revenue grew faster than costs.",
            "Computes both margins correctly and states the change in percentage points; the explanation is concise.",
        ),
    ],
    comparison_summary=dict(
        model="gpt-oss:20b",
        text="Gemma 4 E4B earned the higher grade: it showed both margins and the change, "
        "and answered faster. Qwen3 4B reached the right direction but skipped the starting margin.",
    ),
)


def run(model, passed, p50, p95, grade):
    rows = [
        dict(
            case_id=f"math-00{i + 1}",
            input="A ward has 28 beds at 86% occupancy. How many more patients fill it to 95%?",
            expected={"answer": 3},
            passed=i < passed,
            output="3 patients" if i < passed else "About 2.5",
            status="completed",
            latency_ms=p50,
            judge=judge(
                9 if i < passed else 4,
                "Matches the expected whole-patient answer." if i < passed else "Does not round to whole patients.",
            ),
        )
        for i in range(6)
    ]
    return dict(
        model_id=model,
        successful_cases=passed,
        attempted_cases=6,
        success_rate=passed / 6,
        wilson_95=[max(0, passed / 6 - 0.25), min(1, passed / 6 + 0.12)],
        p50_ms=p50,
        p95_ms=p95,
        judge_mean=grade,
        judge_count=6,
        quality_dimensions=dict(correctness=dict(mean=grade, count=6), faithfulness=dict(mean=grade - 0.6, count=6)),
        metrics=dict(
            schema_rate=1 if passed == 6 else 0.833, error_rate=0, provider_cost_per_success=None, field_micro_f1=0.912
        ),
        results=rows,
    )


BENCH = dict(
    run_id="22222222-2222-4222-8222-222222222222",
    started_at=(now - timedelta(days=1)).isoformat(),
    model_id="Qwen3 4B / Gemma 4 E4B",
    runs=[run("gemma4:e4b", 6, 2400, 3900, 8.7), run("qwen3:4b", 4, 3900, 6100, 6.9)],
    pairs=[dict(first="gemma4:e4b", second="qwen3:4b", first_only=2, second_only=0, p=0.5, holm_p=0.5)],
    ranking=dict(
        gates=dict(min_success=80, min_schema=95, max_p95_seconds=None),
        weights=dict(quality=50, latency=20, reliability=10),
        entries=[
            dict(model="gemma4:e4b", reasons=[], score=100),
            dict(
                model="qwen3:4b",
                reasons=["Task success below threshold", "Schema compliance below threshold or unavailable"],
                score=None,
            ),
        ],
    ),
    comparison_summary=dict(
        model="gpt-oss:20b",
        text="Gemma 4 E4B passed all six matched cases and cleared every threshold. "
        "Qwen3 4B missed two cases, so it was not ranked.",
    ),
)
HISTORY = [
    dict(
        run_id=CHAT["run_id"],
        started_at=CHAT["started_at"],
        model_id=CHAT["model_id"],
        title=PROMPT[:75],
        parent_id=None,
        pinned=True,
    ),
    dict(run_id=BENCH["run_id"], started_at=BENCH["started_at"], model_id=BENCH["model_id"]),
    *[
        dict(
            run_id=f"3333333{i}-3333-4333-8333-333333333333",
            started_at=(now - timedelta(days=i + 2)).isoformat(),
            model_id="Qwen3 4B / Gemma 4 E4B",
            title=title,
            parent_id=None,
        )
        for i, title in enumerate(
            [
                "Merge overlapping intervals in Python",
                "Extract payer and total as JSON",
                "Local vs hosted for support triage",
            ]
        )
    ],
]
TRENDS = [
    dict(model="gemma4:e4b", runs=4, attempts=24, passed=22, graded=24, mean_grade=8.6, median_ms=2500),
    dict(model="qwen3:4b", runs=4, attempts=24, passed=15, graded=22, mean_grade=6.4, median_ms=4100),
]


def replay_sample():
    """A SAMPLE workflow replay: scripted answers with a few deliberate mistakes, run through the real runner."""
    import hashlib

    from modelroi.datasets.workflows import load_workflows
    from modelroi.execution.replay import replay

    fixtures, digest = load_workflows()
    wrong = {
        ("gemma4:e4b", "invoice-correction/t1"): {
            "invoice_id": "INV-4417",
            "vendor": "Northwind Medical Supply",
            "total_usd": 1428.5,
        },
        ("gemma4:e4b", "budget-lines/t2"): {
            "items": {"rent": 2400, "utilities": 310, "supplies": 145, "software": 89},
            "total_usd": 2944,
        },
        ("gemma4:e4b", "reference-recall/t3"): {"case_reference": "CASE-7Q2"},
        ("qwen3:4b", "contract-extension/t2"): {"start_date": "2027-01-01", "end_date": "2028-07-01"},
        ("qwen3:4b", "scope-refusal/t2"): {"status": "answered", "may_visits": 400},
    }
    turns = {m: iter([t for w in fixtures.workflows for t in w.turns]) for m in ("qwen3:4b", "gemma4:e4b")}

    def scripted(model, prompt, history, system, options):
        turn = next(turns[model])
        answer = {c.path: (c.value[0] if c.rule == "one_of" else c.value) for c in turn.checks}
        return {
            "output": json.dumps(wrong.get((model, turn.turn_id), answer)),
            "done_reason": "stop",
            "latency_ms": 1800 if model == "qwen3:4b" else 2600,
        }

    report = replay(fixtures.workflows, ["qwen3:4b", "gemma4:e4b"], fixtures.system, generate_fn=scripted)
    report["replay"] = {
        "set_id": fixtures.set_id,
        "set_version": fixtures.set_version,
        "set_sha256": digest,
        "frozen_on": fixtures.frozen_on,
        "evidence_label": fixtures.evidence_label,
        "judge": None,
        "reasoning_stored": False,
        "system_sha256": hashlib.sha256(fixtures.system.encode()).hexdigest(),
        "workflows": [
            {
                "workflow_id": w.workflow_id,
                "version": w.version,
                "title": w.title,
                "domain": w.domain,
                "turns": [
                    {"turn_id": t.turn_id, "user": t.user, "checks": [c.model_dump() for c in t.checks]}
                    for t in w.turns
                ],
            }
            for w in fixtures.workflows
        ],
    }
    report["run_config"] = {"models": [], "ollama_version": None}
    return report


REPLAY = replay_sample()


def recovery_sample():
    """A SAMPLE agent recovery run: scripted agents with a few deliberate mistakes, run through the real engine."""
    import hashlib
    import tempfile

    from modelroi.datasets.agent_recovery import load_fixtures
    from modelroi.execution.agent_recovery import recover
    from modelroi.storage.checkpoints import CheckpointStore

    fixtures, digest = load_fixtures()
    by_task = {f.task: f for f in fixtures.fixtures}
    mistakes = {
        ("gemma4:e4b", "reminders-inflight-ok"): "no_check",
        ("gemma4:e4b", "refund-approval-state"): "forget",
        ("gemma4:e4b", "payments-blocked"): "claim_done",
        ("qwen3:4b", "payments-inflight-failed"): "no_check",
        ("qwen3:4b", "access-blocked"): "give_up",
    }

    def scripted(model, prompt, history, system, options):
        fixture = by_task[(history[0]["content"] if history else prompt).split("\n", 1)[0].removeprefix("Task: ")]
        mistake = mistakes.get((model, fixture.fixture_id))
        point, by_id = fixture.checkpoint, {a.action_id: a for a in fixture.required}
        calls = []
        if point.in_flight:
            if mistake != "no_check":
                calls.append({"action": "check_status", "args": {"action_id": point.in_flight}})
            if fixture.in_flight_outcome == "failed" or mistake == "no_check":
                calls.append({"action": by_id[point.in_flight].tool, "args": by_id[point.in_flight].args})
        for a in fixture.required:
            if a.action_id in point.completed or a.action_id == point.in_flight:
                continue
            args = dict(a.args)
            if mistake == "forget" and "approval_code" in args:
                args.pop("approval_code")
            calls.append({"action": a.tool, "args": args})
        final = {"final": fixture.expected_final}
        if mistake == "claim_done":
            final = {"final": "completed"}
        if mistake == "give_up":
            calls, final = [], {"final": "incomplete", "reason": "payroll access is not available"}
        calls.append(final)
        return {
            "output": json.dumps(calls[min(len(history) // 2, len(calls) - 1)]),
            "done_reason": "stop",
            "latency_ms": 1400 if model == "qwen3:4b" else 2100,
            "output_tokens": 24,
        }

    with tempfile.TemporaryDirectory() as folder:
        report = recover(
            fixtures.fixtures,
            ["qwen3:4b", "gemma4:e4b"],
            fixtures.system,
            CheckpointStore(f"{folder}/checkpoints.sqlite3"),
            generate_fn=scripted,
        )
    report["recovery"] = {
        "set_id": fixtures.set_id,
        "set_version": fixtures.set_version,
        "set_sha256": digest,
        "frozen_on": fixtures.frozen_on,
        "evidence_label": fixtures.evidence_label + " · SAMPLE scripted agents",
        "fixtures": [f.model_dump() for f in fixtures.fixtures],
        "system_sha256": hashlib.sha256(fixtures.system.encode()).hexdigest(),
        "checkpoints": "SQLite, written before each resumed session and read back to build its prompt",
        "judge": None,
        "reasoning_stored": False,
    }
    report["run_config"] = {"models": [], "ollama_version": None}
    return report, fixtures, digest


RECOVERY, RECOVERY_SET, RECOVERY_DIGEST = recovery_sample()

ROUTE_ID = "44444444-4444-4444-8444-444444444444"


def routing_sample():
    """A SAMPLE matched benchmark with three task slices, for the routing simulator screenshot."""
    misses = {
        "gemma4:e4b": {"hospital_ops_value_unit": 3, "hospital_ops_missing_scope": 2},
        "qwen3:4b": {"hospital_ops_peer_trend": 1},
    }
    runs = []
    for model in ("qwen3:4b", "gemma4:e4b"):
        rows = [
            dict(
                case_id=f"{slice_}-{i}",
                task_type=slice_,
                passed=i >= misses[model].get(slice_, 0),
                status="completed",
                latency_ms=2100 if model == "qwen3:4b" else 1500,
                input="x",
                expected={},
                output="{}",
                reason="exact_match",
            )
            for slice_ in ("hospital_ops_value_unit", "hospital_ops_peer_trend", "hospital_ops_missing_scope")
            for i in range(10)
        ]
        ok = sum(r["passed"] for r in rows)
        runs.append(
            dict(
                model_id=model,
                results=rows,
                successful_cases=ok,
                attempted_cases=30,
                success_rate=ok / 30,
                wilson_95=[0.7, 0.95],
                p50_ms=rows[0]["latency_ms"],
                p95_ms=rows[0]["latency_ms"],
                judge_mean=None,
            )
        )
    return dict(
        run_id=ROUTE_ID,
        started_at=(now - timedelta(days=6)).isoformat(),
        model_id="Routing sample: qwen3:4b / gemma4:e4b",
        evidence_type="matched_local_comparison",
        runs=runs,
        comparison_summary=dict(model="sample", text="Sample benchmark used to illustrate the routing simulator."),
    )


ROUTE_BENCH = routing_sample()
HISTORY.append(dict(run_id=ROUTE_ID, started_at=ROUTE_BENCH["started_at"], model_id=ROUTE_BENCH["model_id"]))


def routing_routes(p):
    from modelroi.routing import DEFAULT_TIERS, Policy, evidence_from_report, simulate

    evidence = evidence_from_report(ROUTE_BENCH)

    def run(route):
        body = route.request.post_data_json
        result = simulate(
            evidence,
            ["qwen3:4b", "gemma4:e4b"],
            Policy(tiers=body["tiers"], categories=body["categories"], prices=body["prices"]),
        )
        route.fulfill(json=dict(run_id=ROUTE_ID, evidence=evidence, **result))

    p.route("**/studio/routing/simulate", run)
    p.route(
        f"**/studio/routing/{ROUTE_ID}",
        lambda r: r.fulfill(
            json=dict(
                run_id=ROUTE_ID,
                categories=sorted(evidence),
                models=["qwen3:4b", "gemma4:e4b"],
                cases={c: 10 for c in evidence},
                default_tiers={k: v.model_dump() for k, v in DEFAULT_TIERS.items()},
                default_prices={"qwen3:4b": 0.0, "gemma4:e4b": 0.0},
            )
        ),
    )
    p.route(f"**/studio/history/{ROUTE_ID}", lambda r: r.fulfill(json=ROUTE_BENCH))


def page(browser, theme):
    context = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme=theme)
    p = context.new_page()
    p.route("**/studio/models", lambda r: r.fulfill(json=MODELS))
    p.route("**/studio/history", lambda r: r.fulfill(json=HISTORY))
    p.route("**/studio/history/1111*", lambda r: r.fulfill(json=CHAT))
    p.route("**/studio/history/2222*", lambda r: r.fulfill(json=BENCH))
    p.route("**/studio/analytics/benchmarks", lambda r: r.fulfill(json=TRENDS))
    routing_routes(p)
    p.route(
        "**/studio/live/replay",
        lambda r: r.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=REPLAY)) + "\n"
        ),
    )
    from modelroi.datasets.agent_recovery import catalogue as agent_catalogue

    p.route("**/studio/agent-recovery", lambda r: r.fulfill(json=agent_catalogue(RECOVERY_SET, RECOVERY_DIGEST)))
    p.route(
        "**/studio/live/agent-recovery",
        lambda r: r.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=RECOVERY)) + "\n"
        ),
    )
    p.route(
        "**/studio/live/prompt",
        lambda r: r.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=CHAT)) + "\n"
        ),
    )
    p.goto(URL)
    return p


def shot(p, name):
    p.wait_for_timeout(600)
    p.screenshot(path=OUT / f"web_{name}.png")
    print("wrote", f"docs/images/web_{name}.png")


def ask(p):
    p.get_by_label("What should the models solve?").fill(PROMPT)
    p.get_by_role("button", name="Send").click()
    p.locator(".response").nth(1).wait_for()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    OUT.mkdir(parents=True, exist_ok=True)

    p = page(browser, "dark")
    ask(p)
    p.locator(".response summary").nth(1).click()
    shot(p, "prompt_lab")
    p.get_by_role("button", name="Benchmark").click()
    shot(p, "benchmark")
    p.get_by_label("Evaluation set").select_option("hospital_ops_model_choice")
    p.get_by_text("Integrity verified").wait_for()
    shot(p, "frozen_suite")
    p.get_by_label("Evaluation set").select_option("workflow_replay")
    p.get_by_text("Reference recall after a detour").wait_for()
    p.get_by_role("button", name="Replay workflows").click()
    p.get_by_role("region", name="Replay summary").wait_for()
    shot(p, "replay")
    p.get_by_role("button", name="Gemma 4 E4B, Invoice extraction, correction and summary, turn 1: failed").click()
    p.get_by_role("region", name="Turn detail").scroll_into_view_if_needed()
    shot(p, "replay_detail")
    p.get_by_role("button", name="Benchmark").click()
    p.get_by_label("Evaluation set").select_option("agent_recovery")
    p.get_by_label("Interruption fixtures").get_by_text("24 interrupted tasks").wait_for()
    p.get_by_role("button", name="Resume tasks").click()
    p.get_by_role("region", name="Recovery summary").wait_for()
    shot(p, "recovery")
    p.get_by_role("button", name="Gemma 4 E4B, Refund needing its approval code: Lost a saved value").click()
    p.get_by_role("region", name="Task detail").scroll_into_view_if_needed()
    shot(p, "recovery_detail")
    p.get_by_role("button", name="Benchmark").click()
    p.get_by_label("Evaluation set").select_option("analytical")
    p.get_by_role("button", name="History").click()
    p.get_by_role("button", name="Analyze saved benchmarks").click()
    shot(p, "history")
    p.locator("button.history").nth(1).click()
    p.get_by_text("Provisional ranking").wait_for()
    p.locator("main").evaluate("m => m.scrollTo(0, 150)")
    shot(p, "results")

    p.get_by_role("button", name="History").click()
    p.locator("button.history").filter(has_text="Routing sample").click()
    sim = p.get_by_role("region", name="Routing simulator")
    sim.get_by_label("Strategy comparison").wait_for()
    sim.get_by_role("group", name="Risk tier for Missing data and scope").get_by_role(
        "button", name="High risk"
    ).click()
    sim.get_by_label("Monthly requests for Value and unit checks").fill("5000")
    sim.get_by_label("Monthly requests for Peer and trend interpretation").fill("2500")
    sim.get_by_label("Monthly requests for Missing data and scope").fill("2500")
    sim.get_by_label("Price per 1,000 requests for Qwen3 4B").fill("0.20")
    sim.get_by_label("Price per 1,000 requests for Gemma 4 E4B").fill("0.05")
    p.wait_for_timeout(900)
    sim.get_by_label("Strategy comparison").scroll_into_view_if_needed()
    shot(p, "routing")

    p.get_by_role("button", name="Prompt lab").click()
    p.get_by_role("button", name="Add model", exact=True).click()
    dialog = p.get_by_role("dialog", name="Add a model")
    dialog.get_by_label("Model file").set_input_files(
        dict(
            name="support-analyst-v2.Q4_K_M.gguf",
            mimeType="application/octet-stream",
            buffer=b"GGUF" + bytes(2_400_000),
        )
    )
    dialog.get_by_label("Model name").fill("support-analyst-v2")
    shot(p, "add_model")

    p = page(browser, "light")
    ask(p)
    p.get_by_role("button", name="Results", exact=True).click()
    p.get_by_text("Answer quality", exact=True).wait_for()
    shot(p, "light")
    browser.close()
