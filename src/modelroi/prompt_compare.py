"""Compare free-form responses without assuming a reference answer."""

import json
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

from modelroi.chat_context import chat_budget
from modelroi.comparison import ALL_MODELS
from modelroi.execution.performance import emit, rate_once
from modelroi.graders.quality import MODEL, rating
from modelroi.providers import hosted
from modelroi.providers.local import generate


def evaluate(prompt, models, previous=(), *, history_chars=None):
    rows = []
    for tag in models:
        emit(
            "status",
            phase="generate",
            message=f"Generating answer with {ALL_MODELS.get(tag, tag.removeprefix('ollama/'))}",
        )
        row = {"requested_model": tag}
        try:
            history = []
            budget = chat_budget()
            remaining = history_chars or budget.characters
            for turn in previous:
                prior = next((a.get("output") for a in turn["answers"] if a["requested_model"] == tag), None)
                if not prior or remaining < 200:
                    continue
                question = turn["prompt"][: min(budget.question_characters, remaining // 2)]
                answer = prior[: remaining - len(question)]
                history[:0] = [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
                remaining -= len(question) + len(answer)
            runner = hosted.generate if tag in hosted.ROUTES else generate
            response = runner(tag, prompt, history) if history else runner(tag, prompt)
            if history:
                row["conversation_context"] = history
            row.update(response)
            row["status"] = "Truncated" if response.get("done_reason") == "length" else "Answered"
        except (ValueError, OSError, KeyError) as exc:
            row.update(status="Error", error=str(exc))
        rows.append(row)
        emit("answer", row=row.copy())
    return {
        "run_id": str(uuid4()),
        "started_at": datetime.now(UTC).isoformat(),
        "model_id": " / ".join(ALL_MODELS.get(tag, tag.removeprefix("ollama/")) for tag in models),
        "evidence_type": "custom_prompt",
        "prompt": prompt,
        "answers": rows,
    }


def grade_remaining(report):
    judge = report.get("judge_model", MODEL)
    grader = partial(rating, model=judge) if judge == hosted.JUDGE else rating
    for row in report["answers"]:
        if not row.get("output", "").strip() or row["status"] == "Error" or "judge" in row:
            continue
        try:
            question = report["prompt"]
            if row.get("conversation_context"):
                question = (
                    json.dumps(row["conversation_context"], ensure_ascii=False) + "\nCurrent question: " + question
                )
            if row["status"] == "Truncated":
                question += "\nEvaluator note: generation stopped at the output limit. Evaluate only the delivered portion and account for missing content."
            if report.get("reference_answer"):
                question = json.dumps(
                    {
                        "task": question,
                        "reference_answer": report["reference_answer"],
                        "grading_guidance": "Compare meaning, correctness and completeness against the reference. Accept valid equivalent answers.",
                    },
                    ensure_ascii=False,
                )
            emit(
                "status",
                phase="grade",
                message=f"{judge} is grading {ALL_MODELS.get(row['requested_model'], row['requested_model'])}",
            )
            row["judge"] = rate_once(grader, question, row["output"])
            if row["status"] == "Truncated":
                row["judge"]["scope"] += " (partial answer)"
            row.pop("judge_error", None)
            row.pop("judge_split", None)
        except (ValueError, OSError, KeyError) as exc:
            row["judge_error"] = f"{judge} could not score this answer ({exc})."
        emit("answer", row=row.copy())
