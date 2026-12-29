"""Replay fixed multi-turn workflows against local models, one model at a time.

Every model receives the identical user turns in the same order. Each model keeps only its own
conversation: its previous answers, trimmed to the studio's existing memory budget, never another
model's. Each turn is scored deterministically, and a workflow passes only when every required check
in every turn passes, so a correct final answer cannot hide an earlier failure. Only the visible
answer is stored; reasoning traces are neither requested nor kept.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from itertools import combinations
from time import perf_counter
from uuid import uuid4

from modelroi.chat_context import chat_budget
from modelroi.evaluation import paired_exact, percentile, wilson
from modelroi.execution.local_run import failure_reason
from modelroi.graders.turn_checks import evaluate
from modelroi.providers.local import generate as local_generate

TIMEOUT_SECONDS = 300
OUTPUT_TOKENS = 512


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def options(budget) -> dict:
    """Identical for every model and turn. The context window is the existing budget, never larger."""
    return {"temperature": 0, "seed": 7, "num_ctx": budget.tokens, "num_predict": OUTPUT_TOKENS}


def bounded(history: list[tuple[str, str]], budget) -> list[dict]:
    """This model's own earlier turns, newest first priority, within the turn and character budget."""
    kept, remaining = [], budget.characters
    for user, answer in reversed(history[-budget.turns :]):
        if remaining < 200:
            break
        question = user[: min(budget.question_characters, remaining // 2)]
        reply = answer[: max(0, remaining - len(question))]
        kept[:0] = [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        remaining -= len(question) + len(reply)
    return kept


def run_model(model: str, workflows, system: str, generate_fn=None, progress=None) -> dict:
    """Replay every workflow for one model. Each workflow starts from an empty conversation."""
    budget = chat_budget()
    settings = options(budget)
    total = sum(len(w.turns) for w in workflows)
    done = 0
    results = []
    for w_index, workflow in enumerate(workflows):
        history: list[tuple[str, str]] = []
        turns = []
        for t_index, turn in enumerate(workflow.turns):
            context = bounded(history, budget)
            last_call = w_index == len(workflows) - 1 and t_index == len(workflow.turns) - 1
            start = perf_counter()
            row = {
                "turn_id": turn.turn_id,
                "index": t_index + 1,
                "user_sha256": sha256(turn.user),
                "context_turns": len(context) // 2,
                "context_characters": sum(len(m["content"]) for m in context),
            }
            try:
                if generate_fn is None:
                    response = local_generate(
                        model,
                        turn.user,
                        context,
                        system=system,
                        options=settings,
                        keep_alive=0 if last_call else "5m",
                        timeout=TIMEOUT_SECONDS,
                    )
                else:
                    response = generate_fn(model, turn.user, context, system=system, options=settings)
                output = response.get("output") or ""
                score = evaluate(output, [c.model_dump() for c in turn.checks])
                truncated = response.get("done_reason") == "length"
                row.update(
                    output=output,
                    latency_ms=response.get("latency_ms", (perf_counter() - start) * 1000),
                    input_tokens=response.get("input_tokens"),
                    output_tokens=response.get("output_tokens"),
                    status="completed",
                    reason="truncated" if truncated else "checked",
                    **score,
                )
                if truncated:
                    row.update(passed=False, failed_check=row["failed_check"] or "complete_answer")
            except Exception as exc:  # A failed attempt is a failed turn, with its reason kept.
                output = ""
                row.update(
                    output="",
                    latency_ms=(perf_counter() - start) * 1000,
                    status="failed",
                    reason=failure_reason(exc),
                    error=str(exc)[:300],
                    passed=False,
                    failed_check="answer_received",
                    checks=[],
                    json_fenced=False,
                )
            row["response_sha256"] = sha256(output)
            turns.append(row)
            history.append((turn.user, output))
            done += 1
            if progress:
                progress(done, total, workflow.workflow_id, t_index + 1)
        first = next((t for t in turns if not t["passed"]), None)
        results.append(
            {
                "workflow_id": workflow.workflow_id,
                "version": workflow.version,
                "title": workflow.title,
                "passed": first is None,
                "first_failed_turn": first["turn_id"] if first else None,
                "first_failed_index": first["index"] if first else None,
                "first_failed_check": first["failed_check"] if first else None,
                "final_turn_passed": turns[-1]["passed"],
                "turns": turns,
            }
        )
    return {
        "model_id": model,
        "workflows": results,
        "summary": summarize(results),
        "settings": settings,
        "memory_budget": {
            "turns": budget.turns,
            "characters": budget.characters,
            "question_characters": budget.question_characters,
            "tokens": budget.tokens,
        },
    }


def summarize(workflows: list[dict]) -> dict:
    n = len(workflows)
    completed = sum(w["passed"] for w in workflows)
    turns = [t for w in workflows for t in w["turns"]]
    by_turn: dict[str, int] = {}
    for w in workflows:
        if w["first_failed_index"]:
            key = str(w["first_failed_index"])
            by_turn[key] = by_turn.get(key, 0) + 1
    latencies = [t["latency_ms"] for t in turns if t["status"] == "completed"]
    return {
        "workflows": n,
        "completed": completed,
        "completion_rate": completed / n if n else None,
        "wilson_95": wilson(completed, n),
        "turns": len(turns),
        "turns_passed": sum(t["passed"] for t in turns),
        "turn_pass_rate": sum(t["passed"] for t in turns) / len(turns) if turns else None,
        "final_turn_passed": sum(w["final_turn_passed"] for w in workflows),
        # Workflows a final-answer-only score would count as passes although an earlier turn failed.
        "hidden_failures": sum(w["final_turn_passed"] and not w["passed"] for w in workflows),
        "first_failure_by_turn": dict(sorted(by_turn.items())),
        "failed_turns": len(turns) - sum(t["passed"] for t in turns),
        "median_turn_ms": percentile(latencies, 0.5),
        "p95_turn_ms": percentile(latencies, 0.95),
    }


def paired(runs: list[dict]) -> list[dict]:
    """Exact paired tests on whole-workflow outcomes, Holm-adjusted, with the workflows where models disagreed."""
    pairs = []
    for first, second in combinations(runs, 2):
        disagreements = [
            {
                "workflow_id": a["workflow_id"],
                "first": {"passed": a["passed"], "first_failed_turn": a["first_failed_turn"]},
                "second": {"passed": b["passed"], "first_failed_turn": b["first_failed_turn"]},
            }
            for a, b in zip(first["workflows"], second["workflows"], strict=True)
            if a["passed"] != b["passed"]
        ]
        left = sum(d["first"]["passed"] for d in disagreements)
        right = len(disagreements) - left
        pairs.append(
            {
                "first": first["model_id"],
                "second": second["model_id"],
                "first_only": left,
                "second_only": right,
                "p": paired_exact(left, right),
                "disagreements": disagreements,
            }
        )
    adjusted = 0
    for i, pair in enumerate(sorted(pairs, key=lambda pair: pair["p"])):
        adjusted = max(adjusted, min(1, (len(pairs) - i) * pair["p"]))
        pair["holm_p"] = adjusted
    return pairs


def summary_text(runs: list[dict], names) -> str:
    parts = []
    for run in runs:
        s = run["summary"]
        where = ", ".join(f"turn {k}: {v}" for k, v in s["first_failure_by_turn"].items()) or "none"
        parts.append(
            f"{names(run['model_id'])} completed {s['completed']} of {s['workflows']} workflows "
            f"(first failures by turn: {where})"
        )
    hidden = sum(run["summary"]["hidden_failures"] for run in runs)
    note = (
        f" A final-answer-only score would have passed {hidden} of these workflows although an earlier turn failed."
        if hidden
        else ""
    )
    return "; ".join(parts) + "." + note + " Synthetic development workflows; not a claim of overall model quality."


def replay(workflows, models: list[str], system: str, generate_fn=None, progress=None, names=str) -> dict:
    """Replay the workflows for each model in turn and build the report."""
    started = datetime.now(UTC).isoformat()
    runs = []
    for model in models:
        runs.append(
            run_model(
                model,
                workflows,
                system,
                generate_fn,
                None
                if progress is None
                else (lambda done, total, wid, turn, m=model: progress(m, done, total, wid, turn)),
            )
        )
    return {
        "run_id": str(uuid4()),
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "evidence_type": "workflow_replay",
        "model_id": " / ".join(names(m) for m in models),
        "runs": runs,
        "pairs": paired(runs) if len(runs) > 1 else [],
        "comparison_summary": {
            "model": "computed from the results (no judge model)",
            "text": summary_text(runs, names),
        },
    }
