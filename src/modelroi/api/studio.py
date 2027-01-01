"""Local studio API, enabled only by the desktop launcher."""

import hashlib
import json
import os
import shutil
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from itertools import combinations
from pathlib import Path
from queue import Queue
from threading import Lock, Thread
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool

from modelroi.chat_context import chat_budget
from modelroi.comparison import MODELS, compare, mix_workloads
from modelroi.datasets import hospital_ops
from modelroi.datasets.agent_recovery import catalogue as agent_catalogue
from modelroi.datasets.agent_recovery import load_fixtures
from modelroi.datasets.analytical import analytical_cases
from modelroi.datasets.attachments import extract
from modelroi.datasets.validate import validate_jsonl
from modelroi.datasets.workflows import catalogue, load_workflows
from modelroi.datasets.workflows import select as select_workflows
from modelroi.evaluation import paired_exact
from modelroi.evaluation_policy import Gates, rank_runs
from modelroi.execution.agent_recovery import recover
from modelroi.execution.agent_recovery import summary_text as recovery_summary
from modelroi.execution.environment import machine, ollama_version
from modelroi.execution.local_run import run
from modelroi.execution.performance import current, emit, rate_once, run_scope
from modelroi.execution.replay import replay
from modelroi.execution.replay import summary_text as replay_summary
from modelroi.graders.quality import comparison_summary, rating
from modelroi.prompt_compare import evaluate, grade_remaining
from modelroi.providers import custom, hosted
from modelroi.providers.local import delete, generate, installed_match, ollama_error, push_blob, request, stream
from modelroi.routing import DEFAULT_TIERS, Policy, evidence_from_report, simulate
from modelroi.storage.checkpoints import CheckpointStore
from modelroi.storage.history import (
    agent_analytics,
    benchmark_analytics,
    delete_chat,
    directory,
    list_runs,
    load,
    save,
    workflow_analytics,
)


def private(req: Request):
    host = req.headers.get("host", "")
    if os.environ.get("MODELROI_ENABLE_LOCAL", "").lower() != "true" or host.split(":")[0] not in {
        "localhost",
        "127.0.0.1",
    }:
        raise HTTPException(403, "Start the local launcher to use the studio.")
    if req.method == "POST" and req.headers.get("origin") != f"http://{host}":
        raise HTTPException(403, "Use the local studio tab.")


router = APIRouter(prefix="/studio", dependencies=[Depends(private)])
lock = Lock()


@contextmanager
def exclusive():
    if not lock.acquire(False):
        raise HTTPException(409, "Another evaluation is running.")
    try:
        if current.get() is None:
            with run_scope():
                yield
        else:
            yield
    finally:
        lock.release()


class Settings(BaseModel):
    hosted_judge: bool = False
    models: list[str] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def known_models(self):
        ids = set(self.models)
        custom_ids = {model for model in ids if model.startswith(custom.PREFIX)}
        fixed = ids - custom_ids
        if len(ids) != len(self.models) or not (fixed <= MODELS.keys() or fixed <= hosted.ROUTES.keys()):
            raise ValueError("Select distinct supported responders.")
        if self.hosted_judge and fixed & MODELS.keys():
            raise ValueError("Choose local judging for built-in local responders.")
        if custom_ids:
            try:
                available = custom.inventory(request("/api/tags").get("models", []), MODELS)
            except OSError as exc:
                raise ValueError("Open Ollama to test a custom model.") from exc
            if not custom_ids <= {item["id"] for item in available}:
                raise ValueError("Refresh the model list and select an installed custom model.")
        return self


class Question(Settings):
    long_context: bool = False
    reference_answer: str = Field(default="", max_length=4000)
    parent_id: UUID | None = None
    prompt: str = Field(min_length=1, max_length=8000)


class Benchmark(Settings):
    gates: Gates = Field(default_factory=Gates)
    suite: Literal["analytical", "standard", "hospital_ops_model_choice"]
    count: int = Field(ge=1, le=50)
    category: str = "all"


@router.get("/models")
def models():
    try:
        tags = request("/api/tags").get("models", [])
    except OSError:
        tags = []
    return (
        [{"id": tag, "name": name, "installed": bool(installed_match(tag, tags))} for tag, name in MODELS.items()]
        + [
            {
                "id": tag,
                "name": route.label,
                "provider": route.provider,
                "installed": hosted.configured(route),
                "judge_ready": hosted.configured(hosted.JUDGE_ROUTE),
            }
            for tag, route in hosted.ROUTES.items()
        ]
        + custom.inventory(tags, MODELS)
    )


SUITE_TIMEOUT_SECONDS = 300
OLLAMA_DOWN = "Ollama is not responding. Open the Ollama app, then try again."
GGUF_HELP = (
    "That file is not a GGUF model. Export or convert your weights to GGUF first, "
    "for example with llama.cpp's convert_hf_to_gguf.py."
)


def ollama_failure(exc, fallback):
    """Prefer Ollama's own message; a refused connection means the service is not running."""
    detail = ollama_error(exc)
    if detail:
        return HTTPException(422, "Ollama could not do that: " + detail)
    return HTTPException(503, fallback if getattr(exc, "code", None) else OLLAMA_DOWN)


def installed_tags():
    try:
        return request("/api/tags").get("models", [])
    except OSError as exc:
        raise HTTPException(503, OLLAMA_DOWN) from exc


def free_name(name, installed):
    target = custom.NAMESPACE + name + ":latest"
    if installed_match(target, installed):
        raise HTTPException(409, "That model name already exists. Choose a new version name.")
    return target


class ModelDeployment(BaseModel):
    name: str = Field(pattern=custom.NAME)
    base: str = Field(min_length=1, max_length=250)
    instructions: str = Field(min_length=1, max_length=8000)


@router.post("/models/deploy")
def deploy(body: ModelDeployment):
    with exclusive():
        installed = installed_tags()
        target = free_name(body.name, installed)
        bases = set(MODELS) | {custom.tag_for(m["id"]) for m in custom.inventory(installed, MODELS)}
        if body.base not in bases or not installed_match(body.base, installed):
            raise HTTPException(422, "Select an installed local base model.")
        if not body.instructions.strip():
            raise HTTPException(422, "Enter instructions for this responder.")
        try:
            result = request(
                "/api/create",
                {"model": target, "from": body.base, "system": body.instructions.strip(), "stream": False},
                timeout=600,
            )
        except (OSError, ValueError) as exc:
            raise ollama_failure(exc, "Ollama could not load the base model.") from exc
        if result.get("status") != "success":
            raise HTTPException(502, "Ollama did not confirm deployment.")
        return {"id": custom.PREFIX + target, "name": target}


def upload_folder():
    """Uploads are staged beside saved runs, on disk, never in a memory-backed temp directory."""
    folder = directory().parent / "uploads"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for stale in folder.glob("*.part"):
        stale.unlink(missing_ok=True)
    return folder


@router.post("/models/upload")
async def upload_model(req: Request, name: str):
    """Receive a GGUF file, verify it and hand it to Ollama's blob store."""
    if not name.lower().endswith(".gguf"):
        raise HTTPException(422, GGUF_HELP)
    with exclusive():
        folder = upload_folder()
        declared = int(req.headers.get("content-length") or 0)
        # The file exists twice until Ollama has copied it into its own store.
        if declared and shutil.disk_usage(folder).free < 2 * declared:
            raise HTTPException(
                507, f"Not enough free disk space. Importing this model needs about {2 * declared / 1e9:.1f} GB free."
            )
        staged = folder / "model.part"
        digest, size = hashlib.sha256(), 0
        try:
            with staged.open("wb") as target:
                async for part in req.stream():
                    if size < 4 and not (b"GGUF"[size : size + len(part)] == part[: 4 - size]):
                        raise HTTPException(422, GGUF_HELP)
                    digest.update(part)
                    target.write(part)
                    size += len(part)
            if size < 4:
                raise HTTPException(422, GGUF_HELP)
            blob = "sha256:" + digest.hexdigest()
            try:
                await run_in_threadpool(push_blob, blob, staged, size)
            except OSError as exc:
                raise ollama_failure(exc, "Ollama rejected the uploaded file.") from exc
            return {"digest": blob, "size": size, "file": Path(name).name}
        finally:
            staged.unlink(missing_ok=True)


class ModelImport(BaseModel):
    name: str = Field(pattern=custom.NAME)
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    file: str = Field(min_length=6, max_length=255, pattern=r"(?i)^[^/\\]+\.gguf$")
    instructions: str = Field(default="", max_length=8000)


@router.post("/models/import")
def import_model(body: ModelImport):
    """Register an uploaded GGUF file as a model the studio can compare."""
    with exclusive():
        target = free_name(body.name, installed_tags())
        payload = {"model": target, "files": {body.file: body.digest}, "stream": False}
        if body.instructions.strip():
            payload["system"] = body.instructions.strip()
        try:
            result = request("/api/create", payload, timeout=1800)
        except (OSError, ValueError) as exc:
            raise ollama_failure(exc, "Ollama could not read that model file.") from exc
        if result.get("status") != "success":
            raise HTTPException(502, "Ollama did not confirm the import.")
        return {"id": custom.PREFIX + target, "name": target}


class ModelPull(BaseModel):
    model: str = Field(min_length=1, max_length=260)

    @model_validator(mode="after")
    def pullable(self):
        self.model = self.model.strip().removeprefix("https://")
        if self.model.startswith("huggingface.co/"):
            self.model = "hf.co/" + self.model.removeprefix("huggingface.co/")
        if not custom.REFERENCE.match(self.model) or custom.is_cloud(self.model):
            raise ValueError("Enter a model name such as llama3.2:1b or hf.co/user/repo:Q4_K_M.")
        return self


@router.post("/live/models/pull")
def pull_model(body: ModelPull):
    """Download a model through Ollama, relaying its progress line by line."""

    def lines():
        def event(**fields):
            return json.dumps(fields) + "\n"

        if not lock.acquire(False):
            yield event(event="error", message="Another evaluation is running.")
            return
        try:
            for update in stream("/api/pull", {"model": body.model, "stream": True}):
                if update.get("error"):
                    yield event(event="error", message="Ollama could not download that model: " + str(update["error"]))
                    return
                yield event(
                    event="progress",
                    status=update.get("status", ""),
                    completed=update.get("completed"),
                    total=update.get("total"),
                )
            match = installed_match(body.model, request("/api/tags").get("models", [])) or {}
            name = match.get("name") or body.model
            yield event(event="complete", model={"id": name if name in MODELS else custom.PREFIX + name, "name": name})
        except OSError as exc:
            detail = ollama_error(exc)
            yield event(
                event="error", message="Ollama could not download that model: " + detail if detail else OLLAMA_DOWN
            )
        finally:
            lock.release()

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


class ModelRemoval(BaseModel):
    id: str = Field(min_length=1, max_length=300)


@router.post("/models/remove")
def remove_model(body: ModelRemoval):
    """Delete one of the user's own models from Ollama. Built-in candidates and the judge are never removable."""
    with exclusive():
        if body.id in MODELS or custom.tag_for(body.id) == custom.JUDGE:
            raise HTTPException(422, "Built-in models and the judge cannot be removed here.")
        if body.id not in {m["id"] for m in custom.inventory(installed_tags(), MODELS)}:
            raise HTTPException(404, "That model is no longer installed.")
        try:
            delete(custom.tag_for(body.id))
        except OSError as exc:
            raise ollama_failure(exc, "Ollama could not remove that model.") from exc
        return {"removed": body.id}


@router.post("/prompt")
def prompt(body: Question):
    with exclusive():
        previous = []
        parent = body.parent_id
        if body.long_context and not (body.hosted_judge or any(m in hosted.ROUTES for m in body.models)):
            raise HTTPException(422, "Long hosted context requires hosted responders.")
        max_turns = 32 if body.long_context else chat_budget().turns
        while parent and len(previous) < max_turns:
            turn = saved(parent)
            if turn.get("evidence_type") != "custom_prompt":
                raise HTTPException(422, "Choose a previous chat turn.")
            previous.append(turn)
            parent = turn.get("parent_id")
        emit("status", phase="prepare", message="Preparing the prompt and conversation context")
        if body.long_context:
            result = evaluate(body.prompt, body.models, previous, history_chars=24000)
            result["context_mode"] = "hosted_long"
        else:
            result = evaluate(body.prompt, body.models, previous) if previous else evaluate(body.prompt, body.models)
        if body.hosted_judge or any(m in hosted.ROUTES for m in body.models):
            result["judge_model"] = hosted.JUDGE
        if body.reference_answer.strip():
            result["reference_answer"] = body.reference_answer.strip()
        if body.parent_id:
            result["parent_id"] = str(body.parent_id)
        grade_remaining(result)
        emit("status", phase="save", message="Saving results to local history")
        save(result)
        return result


def add_slices(result):
    """Pass counts per task type, so a difference can be traced to the kind of case behind it."""
    for model_run in result.get("runs", [result]):
        slices = {}
        for row in model_run["results"]:
            item = slices.setdefault(row["task_type"], {"passed": 0, "attempted": 0})
            item["attempted"] += 1
            item["passed"] += bool(row["passed"])
        model_run["slices"] = slices


def paired(runs):
    """Exact paired tests between every two runs, Holm-adjusted, with the cases where they disagreed."""
    pairs = []
    for first, second in combinations(runs, 2):
        disagreements = [
            {
                "case_id": a["case_id"],
                "task_type": a["task_type"],
                "first": {"passed": a["passed"], "reason": a.get("reason")},
                "second": {"passed": b["passed"], "reason": b.get("reason")},
            }
            for a, b in zip(first["results"], second["results"], strict=True)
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


def display_name(model_id):
    """The tag a person installed, without the studio's prefixes: qwen3:4b, my-model."""
    return custom.tag_for(model_id).removeprefix(custom.NAMESPACE).removesuffix(":latest")


def decide(runs, pair):
    """A model choice only when the paired evidence supports one; otherwise say it is inconclusive."""
    a, b = ({**run, "model_id": display_name(run["model_id"])} for run in runs)
    n = a["attempted_cases"]
    failed = sum(
        r["status"] == "failed" or r.get("reason") == "output_truncated" for run in runs for r in run["results"]
    )
    note = (
        f" Counts include {failed} attempts that produced no usable answer (timeout, error or truncation), "
        "scored as misses."
        if failed
        else ""
    )
    scope = (
        f" This applies to these {n} development cases only, is not independent ground truth and claims no "
        "overall superiority; the release holdout is still open."
    )
    if pair["holm_p"] < 0.05 and a["successful_cases"] != b["successful_cases"]:
        lead, trail = (a, b) if a["successful_cases"] > b["successful_cases"] else (b, a)
        preferred = next(run["model_id"] for run in runs if display_name(run["model_id"]) == lead["model_id"])
        return {
            "status": "difference_detected",
            "preferred": preferred,
            "p": pair["p"],
            "statement": (
                f"{lead['model_id']} passed {lead['successful_cases']} of {n} cases and "
                f"{trail['model_id']} passed {trail['successful_cases']}. The paired exact test on the "
                f"{len(pair['disagreements'])} cases where they disagreed found a difference "
                f"(p = {pair['p']:.3f})."
            )
            + scope
            + note,
        }
    return {
        "status": "inconclusive",
        "preferred": None,
        "p": pair["p"],
        "statement": (
            f"Inconclusive. {a['model_id']} passed {a['successful_cases']} of {n} cases and "
            f"{b['model_id']} passed {b['successful_cases']}. They disagreed on "
            f"{len(pair['disagreements'])} cases, which does not support choosing a model "
            f"(paired exact p = {pair['p']:.3f})."
        )
        + scope
        + note,
    }


def installed_models(ids):
    """Identity of each requested local model as Ollama reports it, or a 422 naming the one to install."""
    installed = installed_tags()
    models = []
    for model in ids:
        entry = installed_match(custom.tag_for(model), installed)
        if entry is None:
            tag = custom.tag_for(model)
            raise HTTPException(422, f"{tag} is not installed. In Terminal run: ollama pull {tag}")
        details = entry.get("details") or {}
        models.append(
            {
                "id": model,
                "tag": entry.get("name") or entry.get("model"),
                "digest": entry.get("digest"),
                "family": details.get("family"),
                "parameters": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
            }
        )
    return models


def frozen_benchmark(body):
    """Run the frozen Hospital Ops suite: two local models, identical inputs, deterministic grading, no judge."""
    if body.hosted_judge or any(m in hosted.ROUTES for m in body.models):
        raise HTTPException(
            422,
            "The Hospital Ops suite runs on local models only. Hosted responders and hosted grading are not allowed.",
        )
    if len(body.models) != 2:
        raise HTTPException(422, "Select exactly two local models to compare on the Hospital Ops suite.")
    if body.count != hospital_ops.CASE_COUNT or body.category != "all":
        raise HTTPException(
            422,
            f"The Hospital Ops suite is locked to all {hospital_ops.CASE_COUNT} cases. "
            "Case count and category cannot change it.",
        )
    try:
        cases, manifest = hospital_ops.load_suite()
    except hospital_ops.SuiteIntegrityError as exc:
        raise HTTPException(409, f"The frozen suite failed its integrity check, so nothing ran. {exc}") from exc
    models = installed_models(body.models)
    options = {
        "system": hospital_ops.SYSTEM_PROMPT,
        "response_format": hospital_ops.OUTPUT_SCHEMA,
        "options": hospital_ops.OPTIONS,
        "timeout": SUITE_TIMEOUT_SECONDS,
    }
    emit(
        "status",
        phase="prepare",
        message=f"Verified the frozen suite · {len(cases)} cases · SHA-256 {manifest['dataset_sha256'][:12]}",
    )
    environment = {"machine": machine(), "ollama_version": ollama_version()}
    started = datetime.now(UTC).isoformat()
    result = compare(
        cases,
        body.models,
        generate_options=options,
        response_schema=hospital_ops.OUTPUT_SCHEMA,
        progress=lambda fraction, model: emit(
            "status", phase="generate", message=f"Evaluating {model} · {fraction:.0%} of generations complete"
        ),
    )
    for model_run in result["runs"]:
        model_run.update(judge_mean=None, judge_count=0, quality_dimensions={})
    add_slices(result)
    result["pairs"] = paired(result["runs"])
    result["decision"] = decide(result["runs"], result["pairs"][0])
    try:
        from modelroi.datasets.holdout import load_holdout

        gate = load_holdout(hospital_ops.HOLDOUT_MANIFEST)["gate"]
    except ValueError:
        gate = "open"
    result.update(
        evidence_type="frozen_local_benchmark",
        suite={
            "name": hospital_ops.SUITE,
            "title": hospital_ops.TITLE,
            "evidence_label": manifest["evidence_label"],
            "dataset_version": manifest["dataset_version"],
            "dataset_sha256": manifest["dataset_sha256"],
            "case_count": manifest["case_count"],
            "case_ids": manifest["case_ids"],
            "frozen_on": manifest["frozen_on"],
            "source": {
                "repository": manifest["source"]["repository"],
                "commit": manifest["source"]["commit"],
                "data_sha256": manifest["source"]["data_artifact"]["sha256"],
            },
            "grader": manifest["grader"],
            "prompt": manifest["prompt"],
            "options": {**hospital_ops.OPTIONS, "timeout_seconds": SUITE_TIMEOUT_SECONDS},
            "release_holdout": False,
            "holdout_gate": gate,
            "limits": manifest["limits"],
        },
        run_config={
            "models": models,
            "started_at": started,
            "finished_at": datetime.now(UTC).isoformat(),
            **environment,
        },
        costs={"provider_fees_usd": 0, "total_compute_cost": "not measured"},
        comparison_summary={"model": "computed from the results (no judge model)", "text": result_text(result)},
    )
    emit("status", phase="save", message="Saving all outcomes to local history")
    save(result)
    return result


def result_text(result):
    slices = []
    for key, label in hospital_ops.SLICES.items():
        parts = [
            f"{display_name(run['model_id'])} {run['slices'].get(key, {}).get('passed', 0)}/{run['slices'].get(key, {}).get('attempted', 0)}"
            for run in result["runs"]
        ]
        slices.append(f"{label}: " + ", ".join(parts))
    return result["decision"]["statement"] + " By slice: " + "; ".join(slices) + "."


@router.get("/suites/hospital_ops_model_choice")
def frozen_suite():
    """The frozen suite's identity, and whether it currently passes its integrity check."""
    try:
        _, manifest = hospital_ops.load_suite()
    except hospital_ops.SuiteIntegrityError as exc:
        return {"suite": hospital_ops.SUITE, "title": hospital_ops.TITLE, "ok": False, "error": str(exc)}
    return {**hospital_ops.summary(manifest), "ok": True}


@router.post("/benchmark")
def benchmark(body: Benchmark):
    with exclusive():
        if body.suite == hospital_ops.SUITE:
            return frozen_benchmark(body)
        emit("status", phase="prepare", message="Selecting matched benchmark cases")
        cases = (
            analytical_cases()
            if body.suite == "analytical"
            else validate_jsonl((Path(__file__).resolve().parents[3] / "datasets/v1/draft_cases.jsonl").read_bytes())
        )
        if body.category != "all":
            cases = [case for case in cases if case.task_type == body.category]
        if not cases:
            raise HTTPException(422, "No cases match that category.")
        cases = mix_workloads(cases)[: body.count]
        emit("status", phase="generate", message="Running the first benchmark case")
        remote = body.hosted_judge or any(m in hosted.ROUTES for m in body.models)
        runner = None
        if remote:

            def runner(model, prompt):
                if model in hosted.ROUTES:
                    return hosted.generate(model, prompt)
                return generate(model, prompt)

        if len(body.models) > 1:
            result = compare(
                cases,
                body.models,
                generate_fn=runner,
                progress=lambda fraction, model: emit(
                    "status", phase="generate", message=f"Evaluating {model} · {fraction:.0%} of generations complete"
                ),
            )
        else:
            result = run(
                cases,
                model=body.models[0],
                generate_fn=runner,
                progress=lambda done, total: emit(
                    "status", phase="generate", message=f"Evaluated {done} of {total} cases"
                ),
            )
        if remote:
            result["judge_model"] = hosted.JUDGE
            result["evidence_type"] = "hosted_benchmark"
        grader = partial(rating, model=hosted.JUDGE) if remote else rating
        for model_run in result.get("runs", [result]):
            if remote:
                model_run.update(evidence_type="hosted_benchmark", provider_api_cost_usd=None)
            scores = []
            for index, row in enumerate(model_run["results"], 1):
                if not row.get("output", "").strip():
                    continue
                try:
                    emit(
                        "status",
                        phase="grade",
                        message=f"Grading {model_run['model_id']} · case {index} of {len(model_run['results'])}",
                    )
                    task = json.dumps({"task": row["input"], "reference_answer": row["expected"]}, ensure_ascii=False)
                    if row.get("done_reason") == "length":
                        task += "\nEvaluator note: the delivered answer was truncated."
                    row["judge"] = rate_once(grader, task, row["output"])
                    scores.append(row["judge"]["score"])
                except (ValueError, OSError, KeyError) as exc:
                    row["judge_error"] = str(exc)
            model_run["judge_mean"] = sum(scores) / len(scores) if scores else None
            model_run["judge_count"] = len(scores)
            dimension_values = {}
            for row in model_run["results"]:
                for key, value in ((row.get("judge") or {}).get("dimensions") or {}).items():
                    if value is not None:
                        dimension_values.setdefault(key, []).append(value)
            model_run["quality_dimensions"] = {
                key: {"mean": sum(values) / len(values), "count": len(values)}
                for key, values in dimension_values.items()
            }
        add_slices(result)
        if "runs" in result:
            result["pairs"] = paired(result["runs"])
            result["ranking"] = rank_runs(result["runs"], body.gates)
        emit("status", phase="save", message="Saving results to local history")
        save(result)
        return result


class Replay(Settings):
    workflow_ids: list[str] = Field(default_factory=list, max_length=50)


@router.get("/workflows")
def workflow_catalogue():
    fixtures, digest = load_workflows()
    return catalogue(fixtures, digest)


@router.post("/replay")
def replay_run(body: Replay):
    """Replay fixed multi-turn workflows for each selected local model, one model at a time, with no judge."""
    with exclusive():
        if body.hosted_judge or any(m in hosted.ROUTES for m in body.models):
            raise HTTPException(
                422, "Workflow replay runs on local models only. Hosted responders and hosted grading are not allowed."
            )
        fixtures, digest = load_workflows()
        try:
            workflows = select_workflows(fixtures, body.workflow_ids)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        models = installed_models(body.models)
        emit(
            "status",
            phase="prepare",
            message=f"Replaying {len(workflows)} workflows for {len(models)} "
            f"{'model' if len(models) == 1 else 'models'}, one model at a time",
        )
        environment = {"machine": machine(), "ollama_version": ollama_version()}
        names = {m["id"]: display_name(m["id"]) for m in models}

        def progress(model, done, total, workflow_id, turn):
            emit(
                "status",
                phase="generate",
                message=f"{names[model]} · {workflow_id} · turn {turn} · {done} of {total} turns",
            )

        result = replay(workflows, body.models, fixtures.system, progress=progress, names=lambda m: names.get(m, m))
        result["replay"] = {
            "set_id": fixtures.set_id,
            "set_version": fixtures.set_version,
            "set_sha256": digest,
            "frozen_on": fixtures.frozen_on,
            "evidence_label": fixtures.evidence_label,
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
                for w in workflows
            ],
            "system_sha256": hashlib.sha256(fixtures.system.encode()).hexdigest(),
            "judge": None,
            "reasoning_stored": False,
        }
        result["run_config"] = {"models": models, **environment}
        result["costs"] = {"provider_fees_usd": 0, "total_compute_cost": "not measured"}
        emit("status", phase="save", message="Saving every turn to local history")
        save(result)
        return result


@router.post("/live/replay")
def live_replay(body: Replay):
    return stream_run(replay_run, body)


@router.get("/analytics/workflows")
def historical_workflows():
    return workflow_analytics()


@router.get("/agent-recovery")
def agent_recovery_catalogue():
    fixtures, digest = load_fixtures()
    return agent_catalogue(fixtures, digest)


@router.post("/agent-recovery")
def agent_recovery_run(body: Settings):
    """Resume every interrupted-task fixture for each selected local model, one model at a time, with no judge."""
    with exclusive():
        if body.hosted_judge or any(m in hosted.ROUTES for m in body.models):
            raise HTTPException(
                422, "Agent recovery runs on local models only. Hosted responders and hosted grading are not allowed."
            )
        fixtures, digest = load_fixtures()
        models = installed_models(body.models)
        emit(
            "status",
            phase="prepare",
            message=f"Resuming {len(fixtures.fixtures)} interrupted tasks for {len(models)} "
            f"{'model' if len(models) == 1 else 'models'}, one model at a time",
        )
        environment = {"machine": machine(), "ollama_version": ollama_version()}
        names = {m["id"]: display_name(m["id"]) for m in models}

        def progress(model, done, total, fixture_id):
            emit("status", phase="generate", message=f"{names[model]} · {fixture_id} · {done + 1} of {total} tasks")

        store = CheckpointStore(directory() / "checkpoints.sqlite3")
        result = recover(
            fixtures.fixtures, body.models, fixtures.system, store, progress=progress, names=lambda m: names.get(m, m)
        )
        result["recovery"] = {
            "set_id": fixtures.set_id,
            "set_version": fixtures.set_version,
            "set_sha256": digest,
            "frozen_on": fixtures.frozen_on,
            "evidence_label": fixtures.evidence_label,
            "fixtures": [f.model_dump() for f in fixtures.fixtures],
            "system_sha256": hashlib.sha256(fixtures.system.encode()).hexdigest(),
            "checkpoints": "SQLite, written before each resumed session and read back to build its prompt",
            "judge": None,
            "reasoning_stored": False,
        }
        result["run_config"] = {"models": models, **environment}
        result["costs"] = {"provider_fees_usd": 0, "total_compute_cost": "not measured"}
        emit("status", phase="save", message="Saving every step to local history")
        save(result)
        return result


@router.post("/live/agent-recovery")
def live_agent_recovery(body: Settings):
    return stream_run(agent_recovery_run, body)


@router.get("/analytics/agent-recovery")
def historical_agent_recovery():
    return agent_analytics()


FIELD_NAMES = {
    "min_success": "minimum success",
    "min_cases": "minimum cases",
    "max_p95_ms": "maximum p95",
    "monthly_requests": "monthly requests",
    "basis": "evidence",
    "tier": "risk tier",
}


def readable(exc: ValidationError) -> str:
    """The first invalid setting in plain words, e.g. 'Standard tier minimum cases: enter a whole number.'"""
    error = exc.errors()[0]
    loc = [str(part) for part in error["loc"]]
    if loc and loc[0] == "tiers" and len(loc) > 2:
        where = f"{loc[1].capitalize()} tier {FIELD_NAMES.get(loc[2], loc[2])}"
    elif loc and loc[0] == "categories" and len(loc) > 2:
        where = f"{loc[1].replace('_', ' ')} {FIELD_NAMES.get(loc[2], loc[2])}"
    elif loc and loc[0] == "prices" and len(loc) > 1:
        where = f"Price for {loc[1]}"
    else:
        where = " ".join(loc) or "Settings"
    kind = error["type"]
    what = (
        "enter a whole number"
        if kind.startswith("int")
        else "enter a number"
        if kind.startswith("float")
        else error["msg"].removeprefix("Value error, ").rstrip(".").lower()
    )
    return f"{where}: {what}." if loc else error["msg"].removeprefix("Value error, ")


def routing_report(run_id: UUID):
    report = saved(run_id)
    try:
        evidence = evidence_from_report(report)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    models = [run["model_id"] for run in (report.get("runs") or [report])]
    return report, evidence, models


@router.get("/routing/{run_id}")
def routing_setup(run_id: UUID):
    """What the simulator can route for a saved benchmark: its categories, models and starting settings."""
    report, evidence, models = routing_report(run_id)
    return {
        "run_id": str(run_id),
        "categories": sorted(evidence),
        "models": models,
        "cases": {c: max(v["attempted"] for v in evidence[c].values()) for c in sorted(evidence)},
        "default_tiers": {k: v.model_dump() for k, v in DEFAULT_TIERS.items()},
        # Local inference has no provider fee; hosted prices must be entered.
        "default_prices": {m: (None if m in hosted.ROUTES else 0.0) for m in models},
    }


class RoutingRequest(BaseModel):
    run_id: UUID
    categories: dict[str, dict] = Field(min_length=1, max_length=50)
    tiers: dict[str, dict]
    prices: dict[str, float | None]


@router.post("/routing/simulate")
def routing_simulate(body: RoutingRequest):
    """Route each category to its cheapest qualifying model using this run's measured results. No model is called."""
    report, evidence, models = routing_report(body.run_id)
    unknown = sorted(set(body.categories) - set(evidence))
    if unknown:
        raise HTTPException(422, "This run has no cases for " + ", ".join(unknown) + ".")
    try:
        policy = Policy(tiers=body.tiers, categories=body.categories, prices=body.prices)
    except ValidationError as exc:
        raise HTTPException(422, readable(exc)) from None
    return {
        "run_id": str(body.run_id),
        "model_id": report.get("model_id"),
        "started_at": report.get("started_at"),
        "evidence_type": report.get("evidence_type"),
        "evidence": evidence,
        **simulate(evidence, models, policy),
    }


@router.post("/extract")
async def attachment(req: Request, name: str):
    data = bytearray()
    async for part in req.stream():
        if len(data) + len(part) > 5_000_000:
            raise HTTPException(413, "Choose a file under 5 MB.")
        data.extend(part)
    try:
        return {"excerpt": await run_in_threadpool(extract, name, bytes(data))}
    except Exception as exc:
        raise HTTPException(422, f"Cannot read file: {exc}") from exc


class ChatEdit(BaseModel):
    action: Literal["rename", "pin", "unpin", "delete"]
    title: str = Field(default="", max_length=100)


@router.post("/chats/{run_id}")
def edit_chat(run_id: UUID, body: ChatEdit):
    with exclusive():
        report = saved(run_id)
        if report.get("evidence_type") != "custom_prompt":
            raise HTTPException(422, "Choose a chat.")
        records = list_runs()
        if any(row.get("parent_id") == str(run_id) for row in records):
            raise HTTPException(409, "This chat has newer turns. Refresh and select its latest turn.")
        if body.action == "delete":
            return {"removed": delete_chat(str(run_id))}
        if body.action == "rename":
            title = body.title.strip()
            if not title:
                raise HTTPException(422, "Enter a chat name.")
            report["chat_name"] = title
        else:
            report["pinned"] = body.action == "pin"
        save(report)
        return {"removed": []}


@router.get("/history")
def history():
    return list_runs()


@router.get("/history/{run_id}")
def saved(run_id: UUID):
    try:
        return load(str(run_id))
    except FileNotFoundError:
        raise HTTPException(404, "Run no longer available.") from None


@router.post("/history/{run_id}/summary")
def summarize(run_id: UUID):
    with exclusive():
        report = saved(run_id)
        if "comparison_summary" not in report and report.get("evidence_type") == "agent_recovery":
            report["comparison_summary"] = {
                "model": "computed from the results (no judge model)",
                "text": recovery_summary(report["runs"], display_name),
            }
        if "comparison_summary" not in report and report.get("evidence_type") == "workflow_replay":
            report["comparison_summary"] = {
                "model": "computed from the results (no judge model)",
                "text": replay_summary(report["runs"], display_name),
            }
            save(report)
        if "comparison_summary" not in report and report.get("suite", {}).get("name") == hospital_ops.SUITE:
            # Frozen-suite reports never call a judge model, even when an older report lacks its summary.
            report["comparison_summary"] = {
                "model": "computed from the results (no judge model)",
                "text": result_text(report),
            }
            save(report)
        if "comparison_summary" not in report:
            try:
                report["comparison_summary"] = comparison_summary(report)
            except (OSError, ValueError) as exc:
                raise HTTPException(503, f"Could not summarize this run: {exc}") from exc
            save(report)
        return report["comparison_summary"]


@router.post("/history/{run_id}/grade")
def regrade(run_id: UUID):
    with exclusive():
        result = saved(run_id)
        if result.get("evidence_type") != "custom_prompt":
            raise HTTPException(422, "Only prompt runs support rubric grading.")
        grade_remaining(result)
        result.pop("comparison_summary", None)
        emit("status", phase="save", message="Saving results to local history")
        save(result)
        return result


def stream_run(operation, body):
    events = Queue()

    def work():
        try:
            with run_scope(events.put):
                result = operation(body)
            events.put({"event": "complete", "report": result})
        except Exception as exc:
            events.put({"event": "error", "message": str(getattr(exc, "detail", exc))})
        finally:
            events.put(None)

    def lines():
        Thread(target=work, daemon=True).start()
        while (event := events.get()) is not None:
            yield json.dumps(event, allow_nan=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.post("/live/prompt")
def live_prompt(body: Question):
    return stream_run(prompt, body)


@router.post("/live/benchmark")
def live_benchmark(body: Benchmark):
    return stream_run(benchmark, body)


@router.get("/analytics/benchmarks")
def historical_benchmarks():
    return benchmark_analytics()
