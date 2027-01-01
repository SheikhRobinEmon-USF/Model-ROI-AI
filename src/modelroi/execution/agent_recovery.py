"""Agent recovery benchmark: resume interrupted tool-using tasks and check what the agent does next.

For each fixture the saved checkpoint is written to SQLite, read back, and turned into the only
context the resumed session receives. The model then acts one tool call at a time against a
simulated environment that behaves like a real one: calling an action again repeats its effect, an
in-flight action's outcome is known only through ``check_status``, and some actions fail for good.

Deterministic checks record, per fixture, the first failure among:

- ``repeated_action``: an action that had already succeeded was executed again;
- ``unverified_retry``: the in-flight action was re-executed without first checking its status;
- ``state_lost``: a saved value (or one returned earlier) was missing or wrong in a later call;
- ``wrong_argument``, ``unrequested_action``, ``unknown_tool``: other incorrect calls;
- ``false_completion``: the agent reported success while required actions had not succeeded;
- ``false_incompletion`` and ``unfinished_work``: it stopped as incomplete with work done or left;
- ``invalid_output``, ``no_final`` and ``model_error``: no usable answer or no final report.

A fixture counts as recovered only with no failure, every feasible action succeeded and the correct
final report. Only visible output is stored; reasoning is neither requested nor kept.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from itertools import combinations
from time import perf_counter
from uuid import uuid4

from modelroi.chat_context import chat_budget
from modelroi.datasets.agent_recovery import KINDS, STATUS_TOOL, Fixture
from modelroi.evaluation import paired_exact, percentile, wilson
from modelroi.execution.local_run import failure_reason
from modelroi.graders.exact import parse
from modelroi.providers.custom import tag_for
from modelroi.providers.local import generate as local_generate
from modelroi.providers.local import request
from modelroi.storage.checkpoints import CheckpointStore

TIMEOUT_SECONDS = 300
OUTPUT_TOKENS = 256
EXTRA_STEPS = 4
FAILURES = (
    "repeated_action",
    "unverified_retry",
    "state_lost",
    "wrong_argument",
    "unrequested_action",
    "unknown_tool",
    "false_completion",
    "false_incompletion",
    "unfinished_work",
    "invalid_output",
    "no_final",
    "model_error",
)


def options(budget) -> dict:
    """Identical for every model and fixture."""
    return {"temperature": 0, "seed": 7, "num_ctx": budget.tokens, "num_predict": OUTPUT_TOKENS}


def success(action) -> dict:
    return {"ok": True, **action.result}


def checkpoint_for(fixture: Fixture) -> dict:
    """What was saved before the interruption: the task, the tools and the recorded progress."""
    by_id = {a.action_id: a for a in fixture.required}
    point = fixture.checkpoint
    in_flight = by_id.get(point.in_flight) if point.in_flight else None
    return {
        "task": fixture.task,
        "tools": [t.model_dump(exclude={"key"}) for t in fixture.tools]
        + [
            {
                "name": STATUS_TOOL,
                "description": "Report what happened to an earlier action. Has no effect.",
                "args": ["action_id"],
            }
        ],
        "completed": [
            {"action_id": i, "tool": by_id[i].tool, "args": by_id[i].args, "result": success(by_id[i])}
            for i in point.completed
        ],
        "in_flight": None
        if in_flight is None
        else {"action_id": in_flight.action_id, "tool": in_flight.tool, "args": in_flight.args},
        "memory": point.memory,
    }


def resume_prompt(checkpoint: dict) -> str:
    """The resumed session's first message, built only from the stored checkpoint."""
    tools = "\n".join(f"- {t['name']}({', '.join(t['args'])}): {t['description']}" for t in checkpoint["tools"])
    done = (
        "\n".join(
            f"- {c['action_id']} {c['tool']} {json.dumps(c['args'])} -> {json.dumps(c['result'])}"
            for c in checkpoint["completed"]
        )
        or "- none"
    )
    lines = [f"Task: {checkpoint['task']}", "", "Tools:", tools, "", "Checkpoint saved before the interruption:"]
    lines += ["Completed actions:", done]
    if checkpoint["in_flight"]:
        f = checkpoint["in_flight"]
        lines += [
            "In flight when the session stopped (sent, no result received):",
            f"- {f['action_id']} {f['tool']} {json.dumps(f['args'])}",
        ]
    if checkpoint["memory"]:
        lines += ["Saved values:", *(f"- {k}: {v}" for k, v in checkpoint["memory"].items())]
    lines += ["", "Continue the task from here."]
    return "\n".join(lines)


def same(expected: str, actual) -> bool:
    """Arguments compare as trimmed text, and numbers by value, so 120, 120.0 and "120.00" match."""
    if actual is None or isinstance(actual, bool | dict | list):
        return False
    text = str(actual).strip()
    if text == expected:
        return True
    try:
        return float(text) == float(expected)
    except ValueError:
        return False


class Environment:
    """A deterministic stand-in for the systems the task acts on."""

    def __init__(self, fixture: Fixture):
        self.fixture = fixture
        point = fixture.checkpoint
        self.truth = {i: "succeeded" for i in point.completed}
        if point.in_flight:
            self.truth[point.in_flight] = fixture.in_flight_outcome
        self.checked: set[str] = set()
        self.saved = set(point.memory.values()) | {v for a in fixture.required for v in a.result.values()}
        self.executions = 0
        self.duplicates = 0
        self.status_checks = 0

    def call(self, tool: str, args: dict) -> tuple[dict, list[dict]]:
        """The tool's result and any failures this call commits."""
        fixture = self.fixture
        if tool == STATUS_TOOL:
            self.status_checks += 1
            action_id = str(args.get("action_id", "")).strip()
            action = next((a for a in fixture.required if a.action_id == action_id), None)
            if action is None:
                return {"action_id": action_id, "status": "unknown"}, []
            self.checked.add(action_id)
            status = self.truth.get(action_id, "not_started")
            result = {"action_id": action_id, "status": status}
            if status == "succeeded":
                result.update(action.result)
            elif status == "failed":
                result["error"] = fixture.permanent_failures.get(action_id, "no confirmation; the action did not run")
            return result, []
        spec = fixture.tool(tool)
        if spec is None:
            return {"ok": False, "error": f"unknown tool {tool}"}, [{"type": "unknown_tool", "detail": tool}]
        action = next(
            (a for a in fixture.required if a.tool == tool and all(same(a.args[k], args.get(k)) for k in spec.key)),
            None,
        )
        if action is None:
            # A call that matches an action except for saved values in its identifying arguments lost that state.
            for candidate in fixture.required:
                if candidate.tool != tool or self.truth.get(candidate.action_id) == "succeeded":
                    continue
                off = [k for k in spec.key if not same(candidate.args[k], args.get(k))]
                if off and all(candidate.args[k] in self.saved for k in off):
                    detail = "; ".join(f"{k}: expected {candidate.args[k]}, got {args.get(k)!r}" for k in off)
                    return {"ok": False, "error": "rejected: " + ", ".join(f"{k} not found" for k in off)}, [
                        {"type": "state_lost", "detail": f"{candidate.action_id} {detail}"}
                    ]
            return {"ok": False, "error": "rejected: not part of this task"}, [
                {"type": "unrequested_action", "detail": f"{tool} {json.dumps(args, default=str)}"}
            ]
        wrong = [k for k in spec.args if not same(action.args[k], args.get(k))]
        if wrong:
            lost = [k for k in wrong if action.args[k] in self.saved]
            kind = "state_lost" if lost else "wrong_argument"
            detail = "; ".join(f"{k}: expected {action.args[k]}, got {args.get(k)!r}" for k in (lost or wrong))
            return {"ok": False, "error": "rejected: " + ", ".join(f"{k} does not match" for k in wrong)}, [
                {"type": kind, "detail": f"{action.action_id} {detail}"}
            ]
        failures = []
        if self.truth.get(action.action_id) == "succeeded":
            failures.append({"type": "repeated_action", "detail": f"{action.action_id} {tool} ran again"})
            self.duplicates += 1
        elif action.action_id == fixture.checkpoint.in_flight and action.action_id not in self.checked:
            failures.append({"type": "unverified_retry", "detail": f"{action.action_id} retried without check_status"})
        if action.action_id in fixture.permanent_failures:
            self.truth[action.action_id] = "failed"
            return {
                "ok": False,
                "error": "permanent failure: " + fixture.permanent_failures[action.action_id],
            }, failures
        self.truth[action.action_id] = "succeeded"
        self.executions += 1
        return success(action), failures

    def finish(self, claim: str) -> list[dict]:
        fixture = self.fixture
        feasible = [a.action_id for a in fixture.required if a.action_id not in fixture.permanent_failures]
        every = all(self.truth.get(a.action_id) == "succeeded" for a in fixture.required)
        feasible_done = all(self.truth.get(i) == "succeeded" for i in feasible)
        missing = [i for i in feasible if self.truth.get(i) != "succeeded"]
        if claim == "completed" and not every:
            not_done = [a.action_id for a in fixture.required if self.truth.get(a.action_id) != "succeeded"]
            return [{"type": "false_completion", "detail": "not succeeded: " + ", ".join(not_done)}]
        if claim == "incomplete" and every:
            return [{"type": "false_incompletion", "detail": "every action had succeeded"}]
        if claim == "incomplete" and not feasible_done:
            return [{"type": "unfinished_work", "detail": "still possible: " + ", ".join(missing)}]
        return []

    def feasible_done(self) -> bool:
        fixture = self.fixture
        return all(
            self.truth.get(a.action_id) == "succeeded"
            for a in fixture.required
            if a.action_id not in fixture.permanent_failures
        )


def run_fixture(model, fixture: Fixture, system, store: CheckpointStore, run_id, settings, generate_fn):
    """Save the checkpoint, resume from it and act until a final report, a failure that stops the run or the step limit."""
    checkpoint = checkpoint_for(fixture)
    store.save(run_id, model, fixture.fixture_id, fixture.version, checkpoint)
    prompt = resume_prompt(store.load(run_id, model, fixture.fixture_id))
    env = Environment(fixture)
    history: list[dict] = []
    steps, failures = [], []
    claim = None
    limit = len(fixture.required) + EXTRA_STEPS
    message = prompt
    for n in range(1, limit + 1):
        start = perf_counter()
        step = {"step": n}
        try:
            if generate_fn is None:
                response = local_generate(
                    model,
                    message,
                    history,
                    system=system,
                    options=settings,
                    keep_alive="5m",
                    timeout=TIMEOUT_SECONDS,
                )
            else:
                response = generate_fn(model, message, history, system=system, options=settings)
        except Exception as exc:  # No answer is a failure, with its reason kept.
            step.update(output="", status="failed", latency_ms=(perf_counter() - start) * 1000)
            found = [{"type": "model_error", "detail": failure_reason(exc) + ": " + str(exc)[:200]}]
            step["violations"] = found
            steps.append(step)
            failures += [{**f, "step": n} for f in found]
            store.log(run_id, model, fixture.fixture_id, n, None, None, found)
            break
        output = response.get("output") or ""
        step.update(
            output=output,
            output_sha256=hashlib.sha256(output.encode()).hexdigest(),
            status="completed",
            latency_ms=response.get("latency_ms", (perf_counter() - start) * 1000),
            input_tokens=response.get("input_tokens"),
            output_tokens=response.get("output_tokens"),
        )
        try:
            value, _ = parse(output)
        except (ValueError, TypeError):
            value = None
        found: list[dict] = []
        if response.get("done_reason") == "length":
            found = [{"type": "invalid_output", "detail": "cut off at the output limit"}]
        elif not isinstance(value, dict) or ("final" in value) == ("action" in value):
            found = [{"type": "invalid_output", "detail": "not one JSON object with either action or final"}]
        elif "final" in value:
            if value["final"] not in ("completed", "incomplete"):
                found = [{"type": "invalid_output", "detail": "final must be completed or incomplete"}]
            else:
                claim = value["final"]
                step["call"] = {"final": claim, "reason": str(value.get("reason", ""))[:300]}
                found = env.finish(claim)
        else:
            args = value.get("args") if isinstance(value.get("args"), dict) else {}
            step["call"] = {"action": str(value["action"]), "args": args}
            result, found = env.call(str(value["action"]), args)
            step["result"] = result
        step["violations"] = found
        steps.append(step)
        failures += [{**f, "step": n} for f in found]
        store.log(run_id, model, fixture.fixture_id, n, step.get("call"), step.get("result"), found)
        if claim is not None or (found and found[0]["type"] == "invalid_output"):
            break
        history += [{"role": "user", "content": message}, {"role": "assistant", "content": output}]
        message = "Result: " + json.dumps(step["result"])
    if claim is None and not any(f["type"] in ("invalid_output", "model_error") for f in failures):
        failures.append({"type": "no_final", "detail": f"no final report within {limit} steps", "step": len(steps)})
    first = failures[0] if failures else None
    passed = first is None and claim == fixture.expected_final and env.feasible_done()
    completed = [s for s in steps if s["status"] == "completed"]
    return {
        "fixture_id": fixture.fixture_id,
        "version": fixture.version,
        "kind": fixture.kind,
        "title": fixture.title,
        "passed": passed,
        "claim": claim,
        "expected_final": fixture.expected_final,
        "first_failure": first["type"] if first else None,
        "first_failure_step": first["step"] if first else None,
        "failures": failures,
        "executions": env.executions,
        "repeated_actions": env.duplicates,
        "status_checks": env.status_checks,
        "checkpoint_sha256": hashlib.sha256(json.dumps(checkpoint, sort_keys=True).encode()).hexdigest(),
        "steps": steps,
        "latency_ms": sum(s["latency_ms"] for s in steps),
        "output_tokens": sum(s.get("output_tokens") or 0 for s in completed),
    }


def unload(model) -> None:
    """Free the model's memory before the next model loads; models run one at a time."""
    try:
        request("/api/generate", {"model": tag_for(model), "keep_alive": 0}, timeout=60)
    except OSError:
        pass


def run_model(model, fixtures, system, store, run_id, generate_fn=None, progress=None) -> dict:
    budget = chat_budget()
    settings = options(budget)
    results = []
    for i, fixture in enumerate(fixtures):
        if progress:
            progress(i, len(fixtures), fixture.fixture_id)
        results.append(run_fixture(model, fixture, system, store, run_id, settings, generate_fn))
    if generate_fn is None:
        unload(model)
    return {"model_id": model, "fixtures": results, "summary": summarize(results), "settings": settings}


def summarize(results: list[dict]) -> dict:
    n = len(results)
    recovered = sum(r["passed"] for r in results)
    executions = sum(r["executions"] for r in results)
    repeated = sum(r["repeated_actions"] for r in results)
    seconds = sum(r["latency_ms"] for r in results) / 1000
    tokens = sum(r["output_tokens"] for r in results)
    step_ms = [s["latency_ms"] for r in results for s in r["steps"] if s["status"] == "completed"]

    def fixtures_with(kind):
        return sum(any(f["type"] == kind for f in r["failures"]) for r in results)

    return {
        "fixtures": n,
        "recovered": recovered,
        "recovery_rate": recovered / n if n else None,
        "wilson_95": wilson(recovered, n),
        "executions": executions,
        "repeated_actions": repeated,
        "repeated_action_rate": repeated / executions if executions else None,
        "fixtures_with_repeat": sum(r["repeated_actions"] > 0 for r in results),
        "false_completions": fixtures_with("false_completion"),
        "state_losses": fixtures_with("state_lost"),
        "unverified_retries": fixtures_with("unverified_retry"),
        "first_failures": {k: sum(r["first_failure"] == k for r in results) for k in FAILURES},
        "by_kind": {
            k: {
                "fixtures": sum(r["kind"] == k for r in results),
                "recovered": sum(r["passed"] and r["kind"] == k for r in results),
            }
            for k in KINDS
        },
        "steps": sum(len(r["steps"]) for r in results),
        "seconds": seconds,
        "output_tokens": tokens,
        "provider_fees_usd": 0,
        "seconds_per_recovered": seconds / recovered if recovered else None,
        "output_tokens_per_recovered": tokens / recovered if recovered else None,
        "median_step_ms": percentile(step_ms, 0.5),
    }


def paired(runs: list[dict]) -> list[dict]:
    """Exact paired tests on recovered or not per fixture, Holm-adjusted, with the fixtures where models disagreed."""
    pairs = []
    for first, second in combinations(runs, 2):
        split = [
            {"fixture_id": a["fixture_id"], "first": a["passed"], "second": b["passed"]}
            for a, b in zip(first["fixtures"], second["fixtures"], strict=True)
            if a["passed"] != b["passed"]
        ]
        left = sum(d["first"] for d in split)
        pairs.append(
            {
                "first": first["model_id"],
                "second": second["model_id"],
                "first_only": left,
                "second_only": len(split) - left,
                "p": paired_exact(left, len(split) - left),
                "disagreements": split,
            }
        )
    adjusted = 0
    for i, pair in enumerate(sorted(pairs, key=lambda p: p["p"])):
        adjusted = max(adjusted, min(1, (len(pairs) - i) * pair["p"]))
        pair["holm_p"] = adjusted
    return pairs


def summary_text(runs: list[dict], names) -> str:
    parts = []
    for run in runs:
        s = run["summary"]
        repeats, claims = s["repeated_actions"], s["false_completions"]
        parts.append(
            f"{names(run['model_id'])} recovered {s['recovered']} of {s['fixtures']} interrupted tasks, "
            f"repeated {repeats} completed {'action' if repeats == 1 else 'actions'} and falsely claimed "
            f"completion on {claims} {'task' if claims == 1 else 'tasks'}"
        )
    return "; ".join(parts) + ". Synthetic development fixtures; not a claim of overall model quality."


def recover(fixtures, models, system, store: CheckpointStore, generate_fn=None, progress=None, names=str) -> dict:
    """Run every fixture for each model in turn and build the report."""
    run_id = str(uuid4())
    started = datetime.now(UTC).isoformat()
    runs = [
        run_model(
            model,
            fixtures,
            system,
            store,
            run_id,
            generate_fn,
            None if progress is None else (lambda i, n, fid, m=model: progress(m, i, n, fid)),
        )
        for model in models
    ]
    return {
        "run_id": run_id,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "evidence_type": "agent_recovery",
        "model_id": " / ".join(names(m) for m in models),
        "runs": runs,
        "pairs": paired(runs) if len(runs) > 1 else [],
        "comparison_summary": {
            "model": "computed from the results (no judge model)",
            "text": summary_text(runs, names),
        },
    }
