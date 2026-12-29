"""Local-only model probe. No remote URL or paid-provider fallback."""

import argparse
import json
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from modelroi.chat_context import chat_budget
from modelroi.execution.performance import current
from modelroi.providers.custom import PREFIX, tag_for

BASE = "http://127.0.0.1:11434"


def request(path, body=None, timeout=180):
    data = None if body is None else json.dumps(body).encode()
    req = Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    # Ignore proxy environment variables for private local prompts.
    with build_opener(ProxyHandler({})).open(req, timeout=timeout) as response:
        return json.load(response)


def ollama_error(exc):
    """Ollama's own explanation for a failed request, when it sent one."""
    try:
        return str(json.loads(exc.read().decode()).get("error") or "").strip()
    except (AttributeError, ValueError, OSError):
        return ""


def stream(path, body, timeout=60):
    """Yield each JSON line of a streaming Ollama response."""
    req = Request(BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(req, timeout=timeout) as response:
        for line in response:
            if line.strip():
                yield json.loads(line)


def push_blob(digest, path, size):
    """Hand a local file to Ollama's blob store unless it already holds it."""
    opener = build_opener(ProxyHandler({}))
    url = f"{BASE}/api/blobs/{digest}"
    try:
        with opener.open(Request(url, method="HEAD"), timeout=30):
            return
    except HTTPError as exc:
        if exc.code != 404:
            raise
    with open(path, "rb") as source:
        req = Request(
            url,
            data=source,
            method="POST",
            headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
        )
        with opener.open(req, timeout=3600):
            pass


def delete(model):
    req = Request(
        BASE + "/api/delete",
        data=json.dumps({"model": model}).encode(),
        headers={"Content-Type": "application/json"},
        method="DELETE",
    )
    with build_opener(ProxyHandler({})).open(req, timeout=60):
        pass


def installed_match(model, installed):
    aliases = [model]
    if model == "phi4-mini:3.8b":
        aliases.extend(["phi4-mini:latest", "phi4-mini"])
    for alias in aliases:
        for entry in installed:
            if alias in (entry.get("name"), entry.get("model")):
                return entry
    return None


def generate(model, prompt, history=(), *, keep_alive=0, system=None, response_format=None, options=None, timeout=180):
    """One local answer. A frozen suite passes its own system prompt, output schema and options, identical for every model."""
    custom = model.startswith(PREFIX)
    model = tag_for(model)
    state = current.get()
    if state is None or state.inventory is None:
        installed = request("/api/tags").get("models", [])
        if state is not None:
            state.inventory = installed
    else:
        installed = state.inventory
    match = installed_match(model, installed)
    if match is None:
        raise ValueError(f"{model} is not installed. In Terminal run: ollama pull {model}")
    start = perf_counter()
    options = (
        dict(options)
        if options
        else {"temperature": 0, "num_ctx": chat_budget().tokens if history else 4096, "num_predict": 512}
    )
    messages = ([{"role": "system", "content": system}] if system else []) + [
        *history,
        {"role": "user", "content": prompt},
    ]
    payload = {
        "model": match.get("name") or match["model"],
        "messages": messages,
        "stream": False,
        "options": options,
        "keep_alive": keep_alive,
    }
    if response_format is not None:
        payload["format"] = response_format
    # Answers are compared without a reasoning phase, which would otherwise spend the output budget.
    # Ollama reports whether a model can think; older servers do not, so fall back to the known tags.
    capabilities = match.get("capabilities")
    if "thinking" in capabilities if capabilities is not None else (not custom and model.split(":")[0] != "phi4-mini"):
        payload["think"] = False
    try:
        result = request("/api/chat", payload, timeout=timeout)
    except HTTPError as exc:
        # Keep Ollama's explanation (for example a model that cannot load or follow the output schema).
        raise ValueError(f"Ollama could not run {model}: {ollama_error(exc) or f'HTTP {exc.code}'}") from None
    if not result.get("done"):
        raise ValueError("Incomplete local generation")
    return {
        "evidence_type": "local_inference",
        "model_id": result.get("model", model),
        "model_digest": match.get("digest"),
        "output": result["message"]["content"],
        "decode_tokens_per_second": (
            result["eval_count"] * 1e9 / result["eval_duration"]
            if result.get("eval_duration", 0) > 0 and result.get("eval_count") is not None
            else None
        ),
        "input_tokens": result.get("prompt_eval_count"),
        "output_tokens": result.get("eval_count"),
        "latency_ms": (perf_counter() - start) * 1000,
        "provider_api_cost_usd": 0,
        "total_compute_cost_usd": None,
        "cost_note": "Local electricity and hardware cost not measured",
        "done_reason": result.get("done_reason"),
        "settings": {
            **options,
            "think": payload.get("think"),
            "structured_output": response_format is not None,
            "timeout_seconds": timeout,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3:4b")
    args = parser.parse_args()
    print(json.dumps(generate(args.model, 'Return only JSON: {"status":"ok"}'), indent=2))
