"""Matched-case comparisons for local Ollama models."""

from collections import defaultdict
from itertools import zip_longest
from uuid import uuid4

from modelroi.execution.local_run import run
from modelroi.providers.custom import PREFIX, tag_for
from modelroi.providers.hosted import ROUTES

MODELS = {"qwen3:4b": "Qwen3 4B", "gemma4:e4b": "Gemma 4 E4B"}
ALL_MODELS = {**MODELS, **{model: route.label for model, route in ROUTES.items()}}


def mix_workloads(cases):
    groups = defaultdict(list)
    for case in cases:
        groups[case.task_type].append(case)
    return [case for batch in zip_longest(*groups.values()) for case in batch if case is not None]


def compare(cases, models, progress=None, generate_fn=None, generate_options=None, response_schema=None):
    if len(set(models)) != len(models) or not 2 <= len(models) <= 5 or not cases:
        raise ValueError("Select two different models and at least one case.")
    runs = []
    for index, model in enumerate(models):
        if model not in ALL_MODELS and not model.startswith(PREFIX):
            raise ValueError("Unsupported model")

        def update(done, total, index=index, model=model):
            if progress:
                progress((index * total + done) / (len(models) * total), ALL_MODELS.get(model, tag_for(model)))

        runs.append(
            run(
                cases,
                model=model,
                progress=update,
                generate_fn=generate_fn,
                generate_options=generate_options,
                response_schema=response_schema,
            )
        )
    return {
        "run_id": str(uuid4()),
        "started_at": runs[0]["started_at"],
        "model_id": " / ".join(ALL_MODELS.get(m, tag_for(m)) for m in models),
        "evidence_type": "matched_local_comparison",
        "runs": runs,
    }
