import json
import os

from playwright.sync_api import expect, sync_playwright

models = [dict(id=m, name=n, installed=True) for m, n in [("qwen3:4b", "Qwen3 4B"), ("gemma4:e4b", "Gemma 4 E4B")]]
remote = [
    dict(id=n, name=n, provider=n, installed=True, judge_ready=True)
    for n in ("Google", "Groq", "OpenRouter", "Mistral", "Cloudflare")
]
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    for width in (1280, 390, 320):
        p = b.new_page(viewport={"width": width, "height": 900})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.route("**/studio/models", lambda r: r.fulfill(json=models + remote))
        saved = {}
        p.route("**/studio/history/test*", lambda r: r.fulfill(json=saved[r.request.url.split("/")[-1]]))
        p.route(
            "**/studio/history/*/summary",
            lambda r: r.fulfill(json={"model": "gpt-oss:20b", "text": "Gemma earned the higher grade."}),
        )

        def comparison(route):
            answers = [
                dict(
                    requested_model=m["id"],
                    status="Answered",
                    output="Response",
                    latency_ms=200,
                    judge=dict(
                        score=0 if m == models[0] else 10, reason="Test judge comment.", scope="Quality", criteria={}
                    ),
                )
                for m in models + remote
                if m["id"] in route.request.post_data_json["models"]
            ]
            report = dict(
                prompt=route.request.post_data_json["prompt"],
                started_at="2026-11-08T00:00:00Z",
                run_id="test2" if saved else "test",
                parent_id=route.request.post_data_json.get("parent_id"),
                answers=answers,
            )
            saved[report["run_id"]] = report
            events = [dict(event="answer", row=row) for row in answers] + [dict(event="complete", report=report)]
            route.fulfill(content_type="application/x-ndjson", body="".join(json.dumps(e) + "\n" for e in events))

        p.route("**/studio/live/prompt", comparison)
        p.goto("http://127.0.0.1:8598/")
        p.get_by_label("What should the models solve?").fill("Explain the results.")
        p.get_by_role("button", name="Send").click()
        for index, score in enumerate((0, 10)):
            answer = p.locator(".response").nth(index)
            toggle = answer.locator("summary")
            toggle.click()
            assert answer.locator("meter").is_visible()
            assert answer.locator("meter").evaluate("m=>m.value") == score
            assert answer.get_by_text("Test judge comment.", exact=True).is_visible()
            assert toggle.bounding_box()["y"] >= answer.locator("pre").bounding_box()["y"]
            toggle.press("Enter")
            assert not answer.locator("meter").is_visible()
        assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        editor = p.get_by_label("What should the models solve?")
        editor.fill("Explain again.")
        with p.expect_request("**/studio/live/prompt") as follow_up:
            editor.press("Enter")
        assert follow_up.value.post_data_json["parent_id"] == "test"
        p.locator(".chat-turn").nth(1).wait_for()
        p.get_by_role("button", name="New chat").click()
        assert p.locator(".answer-metrics").count() == 0
        if width <= 720:
            p.get_by_role("button", name="Chat history", exact=True).click()
        p.get_by_role("button", name="Explain the results.", exact=True).click()
        p.locator(".chat-turn").nth(1).wait_for()
        p.get_by_role("button", name="Results", exact=True).click()
        p.get_by_text("Gemma earned the higher grade.").wait_for()
        p.get_by_role("button", name="Benchmark").click()
        p.get_by_label("Evaluation set").select_option("standard")
        assert p.get_by_label("Task category").count() == 1
        p.get_by_role("button", name="History").click()
        p.get_by_role("button", name="Prompt lab").click()
        p.get_by_role("button", name="New chat").click()
        p.get_by_role("button", name="Hosted", exact=True).click()
        p.locator(".chat-tools summary").click()
        for label in ("Mistral", "Cloudflare"):
            p.get_by_role("checkbox", name=label).check()
        p.locator(".chat-tools summary").click()
        editor.fill("Compare all five.")
        p.get_by_role("button", name="Send").click()
        picker = p.locator(".answer-picker")
        picker.get_by_role("button", name="Cloudflare").click()
        assert picker.locator("button").count() == 5
        assert p.locator(".response").count() == 1
        assert p.locator(".response strong").first.inner_text() == "Cloudflare"
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # Add a model: customize an installed one, then upload a file, then download by name.
        p.get_by_role("button", name="Add model", exact=True).click()
        form = p.get_by_role("dialog", name="Add a model")
        form.get_by_role("tab", name="Customize installed").click()
        form.get_by_label("Model name").fill("Analyst V1")
        form.get_by_label("Model instructions").fill("Explain all assumptions.")
        assert form.get_by_role("button", name="Create model").is_disabled()
        form.get_by_label("Model name").fill("analyst-v1")
        assert form.get_by_role("button", name="Create model").is_enabled()
        form.get_by_role("tab", name="Upload a file").click()
        picker = form.get_by_label("Model file")
        picker.set_input_files(dict(name="notes.gguf", mimeType="application/octet-stream", buffer=b"not a model"))
        form.get_by_text("notes.gguf is not a GGUF model file.").wait_for()
        assert form.get_by_role("button", name="Import model").is_disabled()
        picker.set_input_files(
            dict(name="My Tuned.v2.gguf", mimeType="application/octet-stream", buffer=b"GGUF" + bytes(256))
        )
        expect(form.get_by_label("Model name")).to_have_value("my-tuned-v2")
        mine = dict(
            id="ollama/modelroi/my-tuned-v2:latest",
            name="modelroi/my-tuned-v2:latest",
            label="my-tuned-v2",
            custom=True,
            installed=True,
            size=260,
            quantization="Q4_K_M",
        )
        p.route(
            "**/studio/models/upload*",
            lambda r: r.fulfill(json=dict(digest="sha256:" + "a" * 64, size=260, file="My Tuned.v2.gguf")),
        )

        def register(route):
            assert route.request.post_data_json == dict(
                name="my-tuned-v2", digest="sha256:" + "a" * 64, file="My Tuned.v2.gguf", instructions=""
            )
            p.route("**/studio/models", lambda r: r.fulfill(json=models + remote + [mine]))
            route.fulfill(json=dict(id=mine["id"], name=mine["name"]))

        p.route("**/studio/models/import", register)
        form.get_by_role("button", name="Import model").click()
        p.get_by_role("status").filter(has_text="my-tuned-v2 is ready").wait_for()
        assert not form.is_visible()
        p.get_by_role("button", name="Add model", exact=True).click()
        form.get_by_role("tab", name="Download by name").click()
        p.route(
            "**/studio/live/models/pull",
            lambda r: r.fulfill(
                content_type="application/x-ndjson",
                body=json.dumps(dict(event="progress", status="pulling abc", completed=5, total=10))
                + "\n"
                + json.dumps(dict(event="error", message="Ollama could not download that model: not found"))
                + "\n",
            ),
        )
        form.get_by_label("Model reference").fill("hf.co/me/missing:Q4_K_M")
        form.get_by_role("button", name="Download model").click()
        assert "not found" in form.get_by_role("alert").inner_text()
        assert form.get_by_role("button", name="Remove my-tuned-v2").count() == 1
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        form.get_by_role("button", name="Cancel").click()
        p.unroute("**/studio/models")
        p.route("**/studio/models", lambda r: r.fulfill(json=models + remote))
        assert not errors, errors
        print("Browser verified at", width)
        p.close()

    # Regressions: each block pins a bug that once reached users.
    p = b.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    chat = dict(
        run_id="chat-1",
        parent_id=None,
        prompt="Which is cheaper?",
        started_at="2026-11-08T00:00:00Z",
        model_id="Gemma 4 E4B",
        evidence_type="custom_prompt",
        answers=[dict(requested_model="gemma4:e4b", status="Answered", output="Gemma answer", latency_ms=90)],
    )
    p.route("**/studio/models", lambda r: r.fulfill(json=models + remote))
    p.route(
        "**/studio/history",
        lambda r: r.fulfill(
            json=[
                dict(
                    run_id="chat-1",
                    parent_id=None,
                    title="Which is cheaper?",
                    model_id="Gemma 4 E4B",
                    started_at="2026-11-08T00:00:00Z",
                )
            ]
        ),
    )
    p.route("**/studio/history/chat-1", lambda r: r.fulfill(json=chat))
    p.route("**/studio/history/gone-1", lambda r: r.fulfill(status=404, json={"detail": "Run no longer available."}))
    p.route("**/studio/history/*/summary", lambda r: r.fulfill(json={"model": "gpt-oss:20b", "text": "Summary."}))
    # A chat deleted since the last visit is forgotten quietly, not reported as an error on startup.
    p.add_init_script(
        "try{if(!sessionStorage.getItem('seeded')){localStorage.setItem('modelroi-chat','gone-1');sessionStorage.setItem('seeded','1')}}catch(e){}"
    )
    p.goto("http://127.0.0.1:8598/")
    p.get_by_role("button", name="Which is cheaper?", exact=True).wait_for()
    assert p.get_by_role("alert").count() == 0
    assert p.evaluate("localStorage.getItem('modelroi-chat')") is None
    # Refreshing model status keeps the user's selection.
    picker = p.locator(".chat-tools summary")
    picker.click()
    p.get_by_role("checkbox", name="Qwen3 4B").uncheck()
    p.get_by_role("button", name="Refresh model status").click()
    expect(picker).to_contain_text("Models · 1")
    assert (
        not p.get_by_role("checkbox", name="Qwen3 4B").is_checked()
        and p.get_by_role("checkbox", name="Gemma 4 E4B").is_checked()
    )
    picker.click()
    # Reopening a chat continues with the models that chat used.
    p.get_by_role("button", name="New chat", exact=True).first.click()
    picker.click()
    p.get_by_role("checkbox", name="Qwen3 4B").check()
    picker.click()
    p.get_by_role("button", name="Which is cheaper?", exact=True).click()
    p.get_by_text("Gemma answer").wait_for()
    expect(picker).to_contain_text("Models · 1")
    # The server's reason for refusing a run is shown, and the unsent prompt is kept.
    p.route("**/studio/live/prompt", lambda r: r.fulfill(status=409, json={"detail": "Another evaluation is running."}))
    editor = p.get_by_label("What should the models solve?")
    editor.fill("Follow-up")
    editor.press("Enter")
    expect(p.get_by_role("alert")).to_contain_text("Another evaluation is running.")
    expect(editor).to_have_value("Follow-up")
    # A crash page instead of JSON reads as a server error, not a parsing error.
    p.unroute("**/studio/live/prompt")
    p.route(
        "**/studio/live/prompt",
        lambda r: r.fulfill(status=500, content_type="text/plain", body="Internal Server Error"),
    )
    editor.press("Enter")
    expect(p.get_by_role("alert")).to_contain_text("HTTP 500")
    # During a run the palette offers only commands that cannot disturb it.
    held = []
    p.unroute("**/studio/live/prompt")
    p.route("**/studio/live/prompt", lambda r: held.append(r))
    editor.press("Enter")
    p.get_by_role("status").filter(has_text="Generating").wait_for()
    p.keyboard.press("Control+k")
    palette = p.get_by_role("dialog", name="Command palette")
    palette.get_by_label("Search commands and chats").fill("new chat")
    expect(palette.get_by_role("option")).to_have_count(0)
    p.keyboard.press("Escape")
    report = dict(chat, run_id="chat-2", parent_id="chat-1", prompt="Follow-up")
    held[0].fulfill(content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=report)) + "\n")
    p.get_by_role("status").filter(has_text="Generating").wait_for(state="detached")
    # Invalid ranking thresholds are explained and block the run instead of failing on the server.
    p.get_by_role("button", name="Benchmark").click()
    run_button = p.get_by_role("button", name="Run benchmark")
    p.get_by_label("Minimum task success (%)").fill("150")
    expect(p.get_by_role("alert")).to_contain_text("Minimum task success must be a whole number from 0 to 100.")
    assert run_button.is_disabled()
    p.get_by_label("Minimum task success (%)").fill("80")
    assert run_button.is_enabled()
    # Frozen Hospital Ops suite: locked scope, local models only, no judge, decision and disagreements.
    p.route(
        "**/studio/suites/hospital_ops_model_choice",
        lambda r: r.fulfill(
            json=dict(
                ok=True,
                suite="hospital_ops_model_choice",
                title="Hospital Ops model choice",
                case_count=30,
                evidence_label="Hospital Ops engine-derived development evidence",
                task_slices={
                    "Missing data and scope": 10,
                    "Peer and trend interpretation": 10,
                    "Value and unit checks": 10,
                },
                dataset_sha256="c" * 64,
                frozen_on="2026-11-30",
                source_repository="https://github.com/example/hospital-ops",
                source_commit="9" * 40,
                data_sha256="d" * 64,
                grader=dict(name="json_exact", version="json-exact-v2", judge=None),
                default_models=["qwen3:4b", "gemma4:e4b"],
                options=dict(temperature=0, seed=7, num_ctx=8192, num_predict=512),
                holdout_status="open",
                limits=["Development evidence only."],
            )
        ),
    )

    def row(i, passed, reason):
        return dict(
            case_id=f"hoc-value-0{i}",
            task_type="hospital_ops_value_unit",
            input="Question: What was alos?",
            expected={"value": 4.0},
            passed=passed,
            reason=reason,
            output="{}" if passed else "",
            status="completed",
            latency_ms=900,
        )

    def suite_run(model, results):
        n = len(results)
        ok = sum(r["passed"] for r in results)
        return dict(
            model_id=model,
            successful_cases=ok,
            attempted_cases=n,
            success_rate=ok / n,
            wilson_95=[0.2, 0.9],
            p50_ms=900,
            p95_ms=1200,
            judge_mean=None,
            judge_count=0,
            quality_dimensions={},
            results=results,
            slices={"hospital_ops_value_unit": dict(passed=ok, attempted=n)},
            metrics=dict(schema_rate=1, error_rate=0, provider_cost_per_success=0, field_micro_f1=0.9),
        )

    frozen = dict(
        run_id="frozen-1",
        started_at="2026-11-30T00:00:00Z",
        model_id="qwen3:4b / gemma4:e4b",
        evidence_type="frozen_local_benchmark",
        runs=[
            suite_run("qwen3:4b", [row(1, True, "exact_match"), row(2, True, "exact_match")]),
            suite_run("gemma4:e4b", [row(1, False, "timeout"), row(2, True, "exact_match")]),
        ],
        pairs=[
            dict(
                first="qwen3:4b",
                second="gemma4:e4b",
                first_only=1,
                second_only=0,
                p=1,
                holm_p=1,
                disagreements=[
                    dict(
                        case_id="hoc-value-01",
                        task_type="hospital_ops_value_unit",
                        first=dict(passed=True, reason="exact_match"),
                        second=dict(passed=False, reason="timeout"),
                    )
                ],
            )
        ],
        decision=dict(status="inconclusive", preferred=None, p=1, statement="Inconclusive. They disagreed on 1 case."),
        suite=dict(
            name="hospital_ops_model_choice",
            title="Hospital Ops model choice",
            evidence_label="Hospital Ops engine-derived development evidence",
            dataset_version="hospital-ops-v1",
            dataset_sha256="c" * 64,
            case_count=30,
            case_ids=[],
            frozen_on="2026-11-30",
            source=dict(repository="https://github.com/example/hospital-ops", commit="9" * 40, data_sha256="d" * 64),
            grader=dict(name="json_exact", version="json-exact-v2"),
            prompt=dict(system_sha256="e" * 64, output_schema_sha256="f" * 64),
            options=dict(temperature=0, seed=7),
            release_holdout=False,
            holdout_gate="open",
            limits=[],
        ),
        run_config=dict(models=[], ollama_version="0.40.16", machine=dict(architecture="arm64")),
        comparison_summary=dict(model="computed from the results (no judge model)", text="Inconclusive."),
    )
    # Routing simulator on the frozen report: real routing engine behind mocked endpoints.
    from modelroi.routing import DEFAULT_TIERS, Policy, evidence_from_report, simulate

    evidence = evidence_from_report(frozen)

    def routing_simulate(route):
        body = route.request.post_data_json
        result = simulate(
            evidence,
            ["qwen3:4b", "gemma4:e4b"],
            Policy(tiers=body["tiers"], categories=body["categories"], prices=body["prices"]),
        )
        route.fulfill(json=dict(run_id="frozen-1", evidence=evidence, **result))

    p.route("**/studio/routing/simulate", routing_simulate)
    p.route(
        "**/studio/routing/frozen-1",
        lambda r: r.fulfill(
            json=dict(
                run_id="frozen-1",
                categories=["hospital_ops_value_unit"],
                models=["qwen3:4b", "gemma4:e4b"],
                cases={"hospital_ops_value_unit": 2},
                default_tiers={k: v.model_dump() for k, v in DEFAULT_TIERS.items()},
                default_prices={"qwen3:4b": 0.0, "gemma4:e4b": 0.0},
            )
        ),
    )
    sent = []

    def benchmark(route):
        sent.append(route.request.post_data_json)
        route.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=frozen)) + "\n"
        )

    p.route("**/studio/live/benchmark", benchmark)
    p.get_by_label("Evaluation set").select_option("hospital_ops_model_choice")
    p.get_by_text("Integrity verified").wait_for()
    assert p.get_by_label("Task category").is_disabled() and p.get_by_label("Cases per model").is_disabled()
    assert p.get_by_role("button", name="Hosted").is_disabled()
    expect(p.get_by_role("checkbox", name="Qwen3 4B")).to_be_checked()
    expect(p.get_by_role("checkbox", name="Gemma 4 E4B")).to_be_checked()
    p.get_by_role("checkbox", name="Gemma 4 E4B").uncheck()
    expect(p.get_by_role("status").filter(has_text="Select exactly two local models")).to_be_visible()
    assert run_button.is_disabled()
    p.get_by_role("checkbox", name="Gemma 4 E4B").check()
    run_button.click()
    region = p.get_by_role("region", name="Model choice")
    expect(region).to_contain_text("Inconclusive: no model choice supported")
    assert (
        sent[0]["suite"] == "hospital_ops_model_choice"
        and sent[0]["count"] == 30
        and sent[0]["category"] == "all"
        and sent[0]["hosted_judge"] is False
    )
    assert sorted(sent[0]["models"]) == ["gemma4:e4b", "qwen3:4b"]
    assert p.get_by_label("Comparison summary").count() == 0
    p.get_by_text("Paired comparisons").click()
    table = p.get_by_role("table")
    expect(table).to_contain_text("Miss · Timed out")
    p.get_by_role("button", name="hoc-value-01").click()
    expect(p.locator("#inspect")).to_have_value("0")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # Routing simulator on the frozen report.
    p.get_by_role("button", name="Results", exact=True).click()
    sim = p.get_by_role("region", name="Routing simulator")
    expect(sim.get_by_label("Strategy comparison")).to_be_visible()
    tier = sim.get_by_role("group", name="Risk tier for Value and unit checks")
    sim.get_by_label("standard minimum cases").fill("2")
    sim.get_by_label("high minimum cases").fill("2")
    # Gemma (1 of 2) misses 80%; Qwen (2 of 2) qualifies as provisional on the exploratory standard tier.
    expect(sim.get_by_label("Routes by category").filter(visible=True)).to_contain_text("Qwen3 4B")
    tier.get_by_role("button", name="High risk").click()
    expect(sim.get_by_role("note")).to_contain_text("have no qualifying model")
    sim.get_by_label("high evidence basis").select_option("exploratory")
    sim.get_by_label("Price per 1,000 requests for Qwen3 4B").fill("")
    expect(sim.get_by_label("Routes by category").filter(visible=True)).to_contain_text("No qualifying model")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # A cleared volume counts as zero requests, not an error.
    sim.get_by_label("Price per 1,000 requests for Qwen3 4B").fill("0.2")
    sim.get_by_label("Monthly requests for Value and unit checks").fill("")
    p.wait_for_timeout(700)
    assert sim.get_by_role("alert").count() == 0
    expect(sim.get_by_label("Routes by category").filter(visible=True)).to_contain_text("0/month")

    # Workflow replay: local only, workflow choice required, failed turns open their exact answer and rule.
    p.route(
        "**/studio/workflows",
        lambda r: r.fulfill(
            json=dict(
                set_id="workflow-replay",
                set_version="workflows-v1",
                set_sha256="9" * 64,
                frozen_on="2026-12-18",
                evidence_label="Synthetic development workflows",
                workflows=[
                    dict(
                        workflow_id="invoice-correction",
                        version=1,
                        title="Invoice extraction, correction and summary",
                        domain="AP",
                        description="x",
                        turns=3,
                        checks=9,
                    ),
                    dict(
                        workflow_id="reference-recall",
                        version=1,
                        title="Reference recall after a detour",
                        domain="Memory",
                        description="x",
                        turns=3,
                        checks=3,
                    ),
                ],
            )
        ),
    )

    def turn(wid, i, passed, check="total"):
        return dict(
            turn_id=f"{wid}/t{i}",
            index=i,
            passed=passed,
            failed_check=None if passed else check,
            reason="checked",
            status="completed",
            output='{"total_usd": 1428.5}' if not passed else "{}",
            response_sha256="e" * 64,
            latency_ms=800,
            context_turns=i - 1,
            context_characters=0,
            json_fenced=False,
            checks=[
                dict(
                    check_id=check,
                    rule="equals",
                    path="total_usd",
                    expected=1248.5,
                    actual=1248.5 if passed else 1428.5,
                    missing=False,
                    passed=passed,
                    required=True,
                )
            ],
        )

    def flow(wid, title, fails):
        turns = [turn(wid, i, i not in fails) for i in (1, 2, 3)]
        first = next((t for t in turns if not t["passed"]), None)
        return dict(
            workflow_id=wid,
            version=1,
            title=title,
            passed=first is None,
            first_failed_turn=first and first["turn_id"],
            first_failed_index=first and first["index"],
            first_failed_check=first and first["failed_check"],
            final_turn_passed=turns[-1]["passed"],
            turns=turns,
        )

    def replay_run(model, fails):
        flows = [
            flow("invoice-correction", "Invoice extraction, correction and summary", fails),
            flow("reference-recall", "Reference recall after a detour", set()),
        ]
        done = sum(f["passed"] for f in flows)
        return dict(
            model_id=model,
            workflows=flows,
            settings=dict(temperature=0, seed=7, num_ctx=8192),
            memory_budget=dict(turns=12, characters=8000, tokens=8192),
            summary=dict(
                workflows=2,
                completed=done,
                completion_rate=done / 2,
                wilson_95=[0.1, 0.9],
                turns=6,
                turns_passed=6 - len(fails),
                final_turn_passed=2,
                hidden_failures=sum(not f["passed"] and f["final_turn_passed"] for f in flows),
                first_failure_by_turn={"1": 1} if fails else {},
                median_turn_ms=800,
                p95_turn_ms=900,
            ),
        )

    replay_report = dict(
        run_id="replay-1",
        started_at="2026-12-18T00:00:00Z",
        model_id="qwen3:4b / gemma4:e4b",
        evidence_type="workflow_replay",
        runs=[replay_run("qwen3:4b", set()), replay_run("gemma4:e4b", {1})],
        pairs=[],
        replay=dict(
            set_id="workflow-replay",
            set_version="workflows-v1",
            set_sha256="9" * 64,
            frozen_on="2026-12-18",
            evidence_label="Synthetic development workflows",
            system_sha256="8" * 64,
            judge=None,
            reasoning_stored=False,
            workflows=[
                dict(
                    workflow_id="invoice-correction",
                    version=1,
                    title="Invoice",
                    turns=[dict(turn_id="invoice-correction/t1", user="Extract the invoice.", checks=[])],
                )
            ],
        ),
        run_config=dict(models=[]),
        comparison_summary=dict(model="computed", text="gemma4:e4b completed 1 of 2 workflows."),
    )
    replay_sent = []

    def live_replay(route):
        replay_sent.append(route.request.post_data_json)
        route.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=replay_report)) + "\n"
        )

    p.route("**/studio/live/replay", live_replay)
    p.get_by_role("button", name="Benchmark").click()
    p.get_by_label("Evaluation set").select_option("workflow_replay")
    p.get_by_text("Reference recall after a detour").wait_for()
    assert p.get_by_role("button", name="Hosted").is_disabled() and p.get_by_label("Task category").count() == 0
    replay_button = p.get_by_role("button", name="Replay workflows")
    p.get_by_role("button", name="Clear").click()
    assert replay_button.is_disabled()
    expect(p.get_by_role("status").filter(has_text="Choose at least one workflow")).to_be_visible()
    p.get_by_role("checkbox", name="Invoice extraction, correction and summary").check()
    replay_button.click()
    expect(p.get_by_role("region", name="Replay summary")).to_contain_text("completed 1 of 2")
    assert replay_sent[0] == dict(
        models=["qwen3:4b", "gemma4:e4b"], hosted_judge=False, workflow_ids=["invoice-correction"]
    )
    detail = p.get_by_role("region", name="Turn detail")
    expect(detail).to_contain_text("turn 1")
    expect(detail.get_by_text("first failed rule")).to_be_visible()
    expect(detail).to_contain_text("1428.5")
    p.get_by_role("button", name="Qwen3 4B, Reference recall after a detour, turn 2: passed").click()
    expect(detail).to_contain_text("Reference recall after a detour · turn 2 · Qwen3 4B")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # Agent recovery: local only, every fixture run, first failures named, the step trace shows the mistake.
    from modelroi.datasets.agent_recovery import catalogue as agent_catalogue
    from modelroi.datasets.agent_recovery import load_fixtures
    from modelroi.execution.agent_recovery import recover
    from modelroi.storage.checkpoints import CheckpointStore

    agent_set, agent_digest = load_fixtures()
    by_task = {f.task: f for f in agent_set.fixtures}

    def scripted(model, prompt, history, system, options):
        fixture = by_task[(history[0]["content"] if history else prompt).split("\n", 1)[0].removeprefix("Task: ")]
        point, by_id = fixture.checkpoint, {a.action_id: a for a in fixture.required}
        calls = []
        if point.in_flight:
            calls.append({"action": "check_status", "args": {"action_id": point.in_flight}})
            if fixture.in_flight_outcome == "failed":
                calls.append({"action": by_id[point.in_flight].tool, "args": by_id[point.in_flight].args})
        calls += [
            {"action": a.tool, "args": a.args}
            for a in fixture.required
            if a.action_id not in point.completed and a.action_id != point.in_flight
        ]
        if model == "gemma4:e4b" and point.completed:
            calls.insert(0, {"action": by_id[point.completed[0]].tool, "args": by_id[point.completed[0]].args})
        calls.append({"final": fixture.expected_final})
        return {
            "output": json.dumps(calls[min(len(history) // 2, len(calls) - 1)]),
            "latency_ms": 400,
            "output_tokens": 18,
        }

    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        agent_report = recover(
            agent_set.fixtures,
            ["qwen3:4b", "gemma4:e4b"],
            agent_set.system,
            CheckpointStore(f"{folder}/c.sqlite3"),
            generate_fn=scripted,
        )
    agent_report.update(
        recovery=dict(
            set_id=agent_set.set_id,
            set_version=agent_set.set_version,
            set_sha256=agent_digest,
            frozen_on=agent_set.frozen_on,
            evidence_label=agent_set.evidence_label,
            fixtures=[f.model_dump() for f in agent_set.fixtures],
            system_sha256="7" * 64,
            checkpoints="SQLite",
            judge=None,
            reasoning_stored=False,
        ),
        run_config=dict(models=[]),
    )
    agent_sent = []
    p.route("**/studio/agent-recovery", lambda r: r.fulfill(json=agent_catalogue(agent_set, agent_digest)))

    def live_agent(route):
        agent_sent.append(route.request.post_data_json)
        route.fulfill(
            content_type="application/x-ndjson", body=json.dumps(dict(event="complete", report=agent_report)) + "\n"
        )

    p.route("**/studio/live/agent-recovery", live_agent)
    p.get_by_role("button", name="Benchmark").click()
    p.get_by_label("Evaluation set").select_option("agent_recovery")
    expect(p.get_by_label("Interruption fixtures")).to_contain_text("24 interrupted tasks")
    assert p.get_by_role("button", name="Hosted").is_disabled() and p.get_by_label("Task category").count() == 0
    p.get_by_role("button", name="Resume tasks").click()
    expect(p.get_by_role("region", name="Recovery summary")).to_contain_text("recovered 24 of 24")
    assert agent_sent[0] == dict(models=["qwen3:4b", "gemma4:e4b"], hosted_judge=False)
    task = p.get_by_role("region", name="Task detail")
    expect(task).to_contain_text("First failure at step 1: Repeated a completed action")
    expect(task.get_by_label("Steps")).to_contain_text("ran again")
    p.get_by_role("button", name="Qwen3 4B, Refund with an unconfirmed result: Recovered").click()
    expect(task).to_contain_text("Refund with an unconfirmed result · Qwen3 4B")
    expect(task.get_by_label("Checkpoint")).to_contain_text("in flight, outcome unknown")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.set_viewport_size({"width": 390, "height": 844})
    expect(p.get_by_label("Recovery results by task").first).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.set_viewport_size({"width": 1280, "height": 900})
    # History stays readable when runs arrive out of date order (two runs on one day, not adjacent).
    p.unroute("**/studio/history")
    p.route(
        "**/studio/history",
        lambda r: r.fulfill(
            json=[
                dict(run_id="a", started_at="2026-12-20T10:00:00Z", model_id="Run A"),
                dict(run_id="b", started_at="2026-12-18T10:00:00Z", model_id="Run B"),
                dict(run_id="c", started_at="2026-12-20T08:00:00Z", model_id="Run C"),
            ]
        ),
    )
    p.get_by_role("button", name="History").click()
    expect(p.locator("button.history")).to_have_count(3)
    assert p.locator("button.history").first.inner_text().startswith("Run A")
    assert p.locator("button.history").nth(1).inner_text().startswith("Run C")
    assert not errors, errors
    print("Regressions verified")
    p.close()
    b.close()
