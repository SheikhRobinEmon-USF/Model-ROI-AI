# ModelROI AI

Compare language models on the same question or the same benchmark, and see answer quality next to
speed, reliability and cost. Runs on free local models through [Ollama](https://ollama.com), with an
optional hosted mode for API models. An independent judge model grades every answer.

![ModelROI evaluation studio](docs/images/web_prompt_lab.png)

Screenshots in this README are generated from sample data by `web/capture_screens.py`. They show the
interface, not measured model results.

## What it does

- **Prompt lab.** Ask once and every selected model answers the same prompt. Answers arrive as each
  model finishes. Follow-up questions keep each model's own bounded conversation context. Attach a
  document (PDF, Word, Excel, PowerPoint, CSV, text) to compare models on an excerpt.
- **Independent grading.** A separate judge model scores each answer out of 10 on correctness,
  relevance, completeness, instruction following and faithfulness, with a one-sentence reason. Add a
  **Reference answer** and only the judge sees it.
- **Matched benchmarks.** Run up to five models on identical cases: six analytical challenges in
  math, coding and operations, or 50 draft graded cases. Executable checks compare exact expected
  values and JSON structure, separately from the judge's qualitative grade.
- **Risk-weighted routing simulator.** Turn a saved benchmark into a deployment plan: mark task
  categories high-risk or standard, enter volumes and hypothetical prices, and route each category to
  the cheapest model that meets its quality bar on measured cases. When none does, it says so.
- **Multi-turn workflow replay.** Replays 12 fixed three-turn workflows (extract, correct, summarize)
  against each local model, one model at a time. Every turn is checked deterministically, a workflow
  counts only when every turn passes, and any failed turn opens the exact answer and the rule it broke.
- **A frozen Hospital Ops model-choice benchmark.** Thirty fixed fact packets exported from a pinned
  [Hospital Ops Copilot](https://github.com/SheikhRobinEmon-USF/Hospital-Ops-Copilot) commit compare
  two local models on identical inputs, with deterministic grading and no judge model. Every
  difference traces back to named cases, and the suite refuses to run if anything in it changed.
- **Threshold-first ranking.** A model must clear minimum task success, schema compliance and an
  optional p95 latency limit before it is ranked. Eligible models get a weighted score from task
  success, speed, provider fees and request reliability.
- **Results you can audit.** Case-level evidence, 95% Wilson intervals, paired comparisons with
  Holm-adjusted p-values, token counts and timings, plus JSON export.
- **History and trends.** Every run is saved locally in SQLite. DuckDB pools pass rates, mean grades
  and median latency across saved benchmarks.
- **Your own models.** Upload a GGUF file, download a model by name from the Ollama library or
  Hugging Face, or give an installed model its own instructions. It becomes a candidate beside the
  built-in models, and you can remove it again from the same dialog.

## Interfaces

- **Web studio** ([`web/`](web/README.md)): Svelte 5, TypeScript, Tailwind CSS v4 and Vite. A
  dark-mode-first workspace with a full light theme, a `⌘K` command palette, live run progress and
  a phone layout. FastAPI serves the built bundle, so no Node.js is needed to run it.
- **REST API** (FastAPI): models, prompt comparison, benchmarks, history and analytics under
  `/studio`, with progress streamed as newline-delimited JSON.
- **Launchers** (`scripts/`): `start_local.py` checks Ollama, creates a virtual environment and
  opens the studio; `start_pilot.py` shares an invite-only tester session.
- **Streamlit preview** (`src/modelroi/ui`): the original offline dashboard, which runs without
  Ollama on mock data.

## Why it is built this way

A model comparison is only useful if you can see how each number was produced. The design keeps
measured facts, judged opinions and estimates apart:

| Concern | Approach |
|---|---|
| Fair comparison | Every model receives identical prompts and cases, run sequentially to limit memory pressure |
| Correctness | Deterministic checks for exact values and JSON types (numeric `1` does not equal `true`) |
| Answer quality | A separate judge model grades each answer with a published rubric; its identity and rubric version are stored with the grade |
| Small samples | 95% Wilson intervals on success rates; paired exact tests with Holm adjustment between models |
| Honest failures | Exceptions count as failed cases, truncated outputs fail grading, and no winner is claimed on draft cases |
| Privacy and cost | Local mode uses only Ollama on your machine; hosted mode states exactly what is sent to which provider |
| Reproducibility | Each run records model digest, dataset SHA-256, settings, token counts and UTC start time |

See [docs/architecture.md](docs/architecture.md) for the design and
[docs/methodology.md](docs/methodology.md) for how grades, metrics and rankings are calculated.

## Model choices

| Role | Local mode (Ollama) | Hosted mode |
|---|---|---|
| Responders | `qwen3:4b`, `gemma4:e4b`, plus any model you add | Gemini Flash-Lite, Qwen 3.8 27B, Gemma 4 26B, Mistral Small, Llama 3.3 70B |
| Judge and summaries | `gpt-oss:20b` | GPT-OSS 120B served by Groq |
| Models per run | Up to 5 | Up to 5 |

Each run uses one mode. Hosted models need provider keys; see
[hosted setup and credentials](docs/setup.md#hosted-api-mode). Background on the choices is in
[docs/api_selection.md](docs/api_selection.md).

## Quickstart

Requires Git, Python 3.12 or newer and [Ollama](https://ollama.com/download). Open Ollama first.

```bash
git clone https://github.com/SheikhRobinEmon-USF/Model-ROI-AI.git
```

```bash
cd Model-ROI-AI
```

```bash
ollama pull qwen3:4b && ollama pull gemma4:e4b && ollama pull gpt-oss:20b
```

```bash
python3 scripts/start_local.py
```

On Windows, use `py -3.12 scripts/start_local.py` for the last command. The launcher creates a
virtual environment, installs dependencies and opens the studio at the printed local URL. To update
a clone, stop the launcher, run `git pull --ff-only` and start it again.

Platform notes, hosted keys, importing your own weights, storage migration and the tester pilot are
in [docs/setup.md](docs/setup.md).

### Offline preview with Docker

```bash
docker compose up
```

This starts the mock API on http://localhost:8000 and the Streamlit preview on
http://localhost:8501. Local model inference is not wired into the containers; use the launcher
above for real runs.

## Test your own model

![Add a model](docs/images/web_add_model.png)

Choose **Add model** in Prompt lab or Benchmark. There are three ways in:

| Option | Use it when | What happens |
|---|---|---|
| Upload a file | You have your own weights as a `.gguf` file | The studio verifies the file, hands it to Ollama and registers it as `modelroi/<name>` |
| Download by name | The model is in the Ollama library or a GGUF repository on Hugging Face (`hf.co/user/repo:quantization`) | Ollama downloads it, with progress and resumable cancel |
| Customize installed | You want the same weights with different system instructions | Ollama creates a new tag from an installed base |

The new model is selected for the next comparison automatically. Uploading needs free disk space of
about twice the file size until Ollama has copied the file. Weights trained with PyTorch, MLX or
Transformers must be converted to GGUF first; see [docs/setup.md](docs/setup.md#import-your-own-model).

## Hospital Ops model-choice benchmark

![Frozen suite setup](docs/images/web_frozen_suite.png)

A repeatable way to choose the local model behind Hospital Ops Copilot: both candidates answer the
same 30 questions about fact packets produced by the Hospital Ops analytics engine, and every answer
is checked exactly against the engine's own figures.

**How the evidence is connected**

```
Hospital Ops commit 9f455a7  ──►  data/processed/hospital_kpis.parquet (SHA-256 90ac9140…)
        │  scripts/export_hospital_ops_snapshot.py (run in Hospital Ops' environment)
        ▼
datasets/hospital_ops/v1/source_snapshot.json   engine outputs for 31 public CMS hospitals
        │  scripts/build_hospital_ops_suite.py (ModelROI only)
        ▼
cases.jsonl (SHA-256 caac7faf…)  +  manifest.json   30 cases, fixed order, versions and limits
        │  Benchmark ▸ Hospital Ops (frozen, 30 cases)
        ▼
saved run: 60 outcomes, model digests, settings, machine, Ollama version, decision
```

**Run it**

1. Pull the two suggested candidates (any two installed local models work):

   ```bash
   ollama pull qwen3:4b && ollama pull gemma4:e4b
   ```

2. Start the studio (`python3 scripts/start_local.py`), open **Benchmark** and choose
   **Hospital Ops (frozen, 30 cases)**. Case count and category lock, hosted models switch off, and
   the **Frozen suite** panel confirms the integrity check passed.
3. Select exactly two models and choose **Run benchmark**. Expect roughly 60 generations; on a
   laptop this takes minutes, not seconds.
4. In **Results**, read the decision first. It says **Inconclusive** unless the paired exact test on
   the cases where the models disagreed finds a difference, and even then it applies to these 30
   development cases only.
5. Trace any difference: **Passed by task type** shows which slice it came from, and **Paired
   comparisons** lists every case the models disagreed on. Click a case ID to see its fact packet,
   expected answer and both models' raw output with the reason for each miss (wrong value, invalid
   JSON, truncated, timed out, inference error).
6. **Export JSON** saves the full report; **History** reopens it later. A rerun uses the same dataset
   hash and the same 30-case denominator.

The three slices are 10 value and unit checks, 10 peer and trend interpretations, and 10 missing-data
or out-of-scope questions. Details, rebuild steps and limits are in
[docs/hospital_ops_benchmark.md](docs/hospital_ops_benchmark.md). The independent release holdout is
a separate gate and is still open; see [evals/holdout](evals/holdout/README.md).

## Risk-weighted routing simulator

![Routing simulator](docs/images/web_routing.png)

One model for every request is rarely the cheapest way to meet quality requirements. Open any saved
matched benchmark in **Results** and scroll to **Routing simulator**:

1. Mark each task category **Standard** or **High risk** and enter its monthly requests.
2. Set each tier's requirement. **Certified** needs the Wilson 95% lower bound to reach the minimum
   success rate; **Exploratory** accepts the observed rate and labels the route provisional. Defaults:
   high risk 95% certified, standard 80% exploratory, at least 5 cases each.
3. Enter a price per 1,000 requests for each model. Local models start at $0 in provider fees; an
   empty price means unknown, and that model cannot be routed to.
4. Compare **One model for everything** with **Risk-based routing**: monthly cost, cost per successful
   task, expected successful tasks, high-risk success rate and requests with no qualifying model.
5. Open **Why each model was or was not chosen** for any category, and **Export routing JSON**.

A model that misses a category's bar is never chosen because it is cheaper. Rules, fixtures and
limits are in [docs/routing_simulator.md](docs/routing_simulator.md).

## Multi-turn workflow replay

![Workflow replay results](docs/images/web_replay.png)

Single-question benchmarks miss a common failure: a model gets the final answer right after getting
an earlier step wrong. Replay runs fixed multi-turn workflows, such as extracting an invoice, applying
a corrected amount and then summarizing, and scores every turn.

1. Open **Benchmark** and choose **Workflow replay (multi-turn)**. All 12 workflows are selected;
   clear any you don't need. Hosted models switch off.
2. Select one to five local models and choose **Replay workflows**. Each model replays every
   workflow from an empty conversation, keeps only its own earlier answers within the studio's usual
   memory budget, and runs before the next model loads.
3. Read **workflows completed** beside **turns passed**, **first failure by turn** and **hidden by
   final-only scoring**: workflows a final-answer score would have passed although an earlier turn
   failed.
4. In **Turn by turn**, click any red turn to see the user message, the model's exact response, its
   SHA-256, and each check with the expected and actual value. The first failed rule is marked.
5. **Export JSON** saves the paired report; **History → Analyze workflow replays** pools saved runs.

![Failed turn detail](docs/images/web_replay_detail.png)

No judge model is used and no reasoning is requested or stored. Fixtures, scoring rules and limits
are in [docs/workflow_replay.md](docs/workflow_replay.md).

## Screens

| Benchmark results | Benchmark setup |
|---|---|
| ![Benchmark results](docs/images/web_results.png) | ![Benchmark setup](docs/images/web_benchmark.png) |
| **History and trends** | **Light mode** |
| ![History and trends](docs/images/web_history.png) | ![Light mode](docs/images/web_light.png) |

## Evidence and limits

The studio is a development preview.

| | |
|---|---|
| Benchmark cases | 50 draft synthetic cases in [`datasets/v1`](datasets/v1/draft_cases.jsonl), plus 6 analytical challenges |
| Routing fixtures | 30 hand-designed routing scenarios with expected routes in [`datasets/routing/v1`](datasets/routing/v1/fixtures.json) |
| Workflow replay | 12 synthetic three-turn workflows, 36 turns and 70 checks in [`datasets/workflows/v1`](datasets/workflows/v1/workflows.json) |
| Hospital Ops suite | 30 frozen engine-derived development cases in [`datasets/hospital_ops/v1`](datasets/hospital_ops/v1/manifest.json) |
| Holdout | Gate open: no independent cases or results yet ([holdout gate](evals/holdout/README.md)) |
| Saved runs | SQLite under `~/.modelroi/runs`, including submitted excerpts |
| Hosting | Local only; public hosting is deferred |

Important limitations: hospital cases are synthetic arithmetic examples, not verified CMS facts;
latency is specific to your machine and exploratory with fewer than 100 observations; zero provider
fees do not mean zero electricity or hardware cost; and judge grades are assessments, not measured
hallucination rates. No comparative model winner is claimed. See
[docs/methodology.md](docs/methodology.md#limits).

Remaining release gates:

- Actual Qwen3 run and reviewed output evidence on target hardware.
- Independently reviewed, diverse labels and an untouched holdout.
- Full financial, citation and refusal graders. (The routing simulator implements the evidence-aware
  recommendation rules; real prices and an independent holdout are still needed before relying on it.)
- Cancellation, report sanitization and validated import of external historical runs.
- Reproducible dependency locking, container verification, cross-platform CI and public deployment checks.

## Project structure

```
web/           Svelte 5 studio (see web/README.md)
src/modelroi/
  api/         FastAPI service and the /studio routes
  providers/   Ollama client, hosted provider routes, user-added models
  graders/     exact-match checks, per-turn replay checks and judge-model quality grading
  execution/   benchmark runner, workflow replay, run-scoped progress events, budget ledger
  datasets/    case validation, analytical challenges, workflow fixtures, Hospital Ops suite, holdout gate
  storage/     SQLite run history and DuckDB benchmark analytics
  routing.py   risk-weighted routing from measured benchmark evidence
  ui/          Streamlit preview and shared comparison logic
datasets/      draft cases, replay workflows, routing fixtures and the frozen Hospital Ops suite
evals/         release holdout gate (open)
scripts/       local launcher, tester pilot, Hospital Ops export and suite builder
tests/         unit and integration tests (no network, no models)
docs/          architecture, methodology, setup, decisions, advisory notes, screenshots
```

## Development

```bash
make install
```

```bash
make test
```

```bash
make web
```

`make web` rebuilds the studio bundle in `web/dist`, which is committed so the launcher works
without Node.js. `make check-web` runs the browser checks at desktop and phone widths, and
`make screenshots` regenerates the images in `docs/images`; both need `make api-local` running in
another terminal.

To confirm the frozen Hospital Ops suite still matches its snapshot and pinned hash:

```bash
make suite-check
```

Rebuilding the suite from a newer Hospital Ops commit is a deliberate, versioned change; follow
[docs/hospital_ops_benchmark.md](docs/hospital_ops_benchmark.md#rebuilding-the-suite).

CI runs the Python tests and the suite check, rebuilds the studio bundle and fails if it differs
from the committed one, then runs the browser checks.

## Disclaimer

An independent portfolio project. Not affiliated with or endorsed by any model provider. Results
on draft cases are exploratory and are not a recommendation to adopt or reject a model.

## License

Original application code is MIT licensed; see [LICENSE](LICENSE). Model weights are not bundled
with this repository. Qwen3 4B model artifacts keep their
[Apache 2.0 license](https://huggingface.co/Qwen/Qwen3-4B/blob/main/LICENSE) and are downloaded
separately.
