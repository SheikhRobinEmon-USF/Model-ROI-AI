# ModelROI

A local workbench for choosing a language model. Run the same prompts and test cases through
several models and compare answer quality, pass rates, latency and cost, with the per-case evidence
behind every number. Inference runs on your machine through [Ollama](https://ollama.com); hosted
API models are optional.

![Prompt lab](docs/images/web_prompt_lab.png)

Screenshots are generated from sample data by `web/capture_screens.py`. They show the interface, not
measured model results.

## Features

- **Prompt lab**: send one prompt to up to five models, with follow-ups and document attachments
  (PDF, Word, Excel, PowerPoint, CSV, text). A separate judge model grades each answer from 0 to 10
  on a published rubric.
- **Benchmarks**: run models on identical cases with exact-match and JSON-structure checks. Models
  must clear success, schema and optional latency thresholds before they are ranked. Results include
  95% Wilson intervals and paired exact tests with Holm adjustment.
- **Hospital Ops suite**: 30 frozen cases exported from a pinned
  [Hospital Ops Copilot](https://github.com/SheikhRobinEmon-USF/Hospital-Ops-Copilot) commit, graded
  without a judge. The run is refused if the suite has changed.
- **Workflow replay**: 12 three-turn workflows (extract, correct, summarize) with deterministic
  checks on every turn. A workflow passes only if every turn passes.
- **Agent recovery**: 24 interrupted tool-using tasks, each resumed in a new session from a SQLite
  checkpoint. Deterministic checks catch lost state, repeated actions and false completion claims.
- **Routing simulator**: from a saved benchmark, route each task category to the cheapest model that
  meets that category's quality requirement, and compare the result with using one model for
  everything.
- **History**: every run is saved in SQLite; DuckDB pools pass rates, grades and latency across runs.
- **Your own models**: upload a GGUF file, pull a model from Ollama or Hugging Face, or add system
  instructions to an installed model.

## Quick start

Requires Git, Python 3.12+ and [Ollama](https://ollama.com/download), running.

```bash
git clone https://github.com/SheikhRobinEmon-USF/Model-ROI-AI.git
```

```bash
cd Model-ROI-AI && ollama pull qwen3:4b && ollama pull gemma4:e4b && ollama pull gpt-oss:20b
```

```bash
python3 scripts/start_local.py
```

On Windows run `py -3.12 scripts/start_local.py`. The launcher creates a virtual environment,
installs dependencies and opens the studio on localhost. `gpt-oss:20b` is the judge; the other two
are the default candidates. See [docs/setup.md](docs/setup.md) for hosted models, importing weights,
storage and troubleshooting.

## Screens

| Benchmark results | Routing simulator |
|---|---|
| ![Benchmark results](docs/images/web_results.png) | ![Routing simulator](docs/images/web_routing.png) |
| **Workflow replay** | **Hospital Ops suite** |
| ![Workflow replay](docs/images/web_replay.png) | ![Frozen suite](docs/images/web_frozen_suite.png) |
| **Agent recovery** | **Agent recovery: task detail** |
| ![Agent recovery](docs/images/web_recovery.png) | ![Agent recovery task detail](docs/images/web_recovery_detail.png) |

## How results are produced

- Models only produce text. Counts, rates, intervals and rankings are computed in Python and unit
  tested.
- Pass/fail checks and the judge's grade are stored and shown separately. Rankings use the checks.
- Every model gets identical inputs, and models run one at a time to limit memory use.
- Errors, timeouts and truncated output count as failures, with the reason kept.
- Each run records the model digest, dataset SHA-256, settings, token counts and start time.

Details: [methodology](docs/methodology.md), [architecture](docs/architecture.md),
[Hospital Ops suite](docs/hospital_ops_benchmark.md), [workflow replay](docs/workflow_replay.md),
[agent recovery](docs/agent_recovery.md), [routing simulator](docs/routing_simulator.md).

## Limitations

- The 50 general benchmark cases are synthetic drafts, and the Hospital Ops cases are development
  cases. No independent holdout exists yet ([holdout gate](evals/holdout/README.md)).
- No result in this repository is a claim that one model is better than another.
- Latency depends on your machine and is exploratory below 100 observations.
- Local runs have no provider fees, but hardware and electricity costs are not measured.
- Judge grades are model assessments, not measured hallucination rates.
- Routing prices are entered by the user.

## Project layout

```
web/            Svelte 5 + TypeScript studio; the built bundle in web/dist is committed
src/modelroi/
  api/          FastAPI app and /studio routes
  providers/    Ollama client, hosted routes, user-added models
  graders/      exact checks, per-turn replay checks, judge grading
  execution/    benchmark runner, workflow replay and agent recovery
  datasets/     case validation and the bundled suites
  storage/      SQLite history, agent checkpoints and DuckDB analytics
  routing.py    risk-weighted routing
datasets/       benchmark cases, workflows, recovery and routing fixtures, Hospital Ops suite
evals/holdout/  release holdout gate
scripts/        launcher and Hospital Ops suite tooling
tests/          offline tests (no network, no models)
```

## Development

```bash
make install
```

```bash
make lint test suite-check
```

`make web` rebuilds `web/dist` (Node 24). `make check-web` and `make screenshots` need
`make api-local` running in another terminal. CI runs lint, tests and the suite check, rebuilds the
bundle and fails if it differs from the committed one, then runs the browser checks.

## License

MIT; see [LICENSE](LICENSE). Model weights are not included and keep their own licenses.
