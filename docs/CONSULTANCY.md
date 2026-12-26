Advisory only. Nothing in this file is implemented.

# Consultancy notes

Dated entries for paid options considered alongside the project's free designs. Each entry states
the problem, the free design actually built, any paid option, its pricing as published on the date
checked, the trigger that would justify paying, risks and sources.

## 2026-12-18 · Multi-turn workflow replay

**Recommendation: no paid upgrade recommended.**

### Problem

Find where a model first goes wrong in a multi-step workflow, which single-answer benchmarks miss,
and compare models on identical sequences.

### Free design (built)

Twelve versioned three-turn workflows replayed against local Ollama models one at a time, scored
turn by turn with deterministic checks, stored in local SQLite and summarized with DuckDB. No judge
model, account, key or paid service. See [workflow_replay.md](workflow_replay.md).

### Paid option considered

| Option | What it would add | Published pricing | Checked |
|---|---|---|---|
| Hosted trace ingestion and agent-trajectory evaluation (LLM observability platforms, for example LangSmith) | Analysis of recurring production agent runs, with traces collected from live applications | Not verified: vendor pricing pages could not be reached from the environment where this entry was written. Check before deciding. | 2026-12-18 |

### Trigger

Only when a team needs to analyze recurring production agent runs. Local replay of fixed workflows
stays fully functional without it.

### Risks

- Production traces can contain personal or confidential data; ingestion needs a data-processing
  agreement and retention rules.
- Hosted evaluators and judges add their own variability; keep deterministic replay as the baseline.
- Vendor lock-in for trace formats.

### Sources

- [LangChain: raven-1 for evaluating agent trajectories](https://www.langchain.com/blog/raven-1-evaluating-agent-trajectories) (cited in the week 3 plan; not reachable when checked)
- [ModelROI workflow replay limits](workflow_replay.md#limits)

## 2026-12-01 · Hospital Ops model-choice benchmark

**Recommendation: no paid upgrade recommended.**

### Problem

Choose the local model behind Hospital Ops Copilot from repeatable evidence: two candidates, the
same 30 fact packets, case-level differences an evaluator can trace and rerun.

### Free design (built)

A frozen 30-case suite exported from a pinned Hospital Ops commit and data hash, graded exactly with
no judge model, run on local Ollama on the maintainer's hardware. Incremental service fees: $0. No
card, account, hosted key or judge download. See [hospital_ops_benchmark.md](hospital_ops_benchmark.md).

### Paid options considered

| Option | What it would add | Published pricing | Checked |
|---|---|---|---|
| Paid domain reviewers (managed labeling or expert review vendors, for example Scale AI, Surge AI, Labelbox, HumanSignal) | Independently authored and reviewed hospital-finance cases with provenance, for a larger holdout | Not verified: the vendors' pricing pages could not be reached from the environment where this entry was written. Check each page before deciding. | 2026-12-01 |
| Dedicated GPU inference (hourly single-GPU instances, for example Hugging Face Inference Endpoints, RunPod, Lambda) | The same machine, GPU and isolation for every run, so latency can be compared across days and models | Not verified: the providers' pricing pages could not be reached from the environment where this entry was written. Check each page before deciding. | 2026-12-01 |

### Triggers

- **Paid domain reviewers:** only when a consequential model decision needs a larger,
  independently labeled suite than the maintainer can author and have reviewed for free, for example
  a holdout beyond the 10-case minimum or a claim about end-to-end Hospital Ops accuracy. Prioritize
  this over inference if either becomes necessary.
- **Dedicated inference:** only when latency becomes a deciding criterion and local timings, which
  vary with the laptop's load and include model loading, are not stable enough to decide on.

### Risks

- Vendor reviewers need hospital-finance and CMS cost-report expertise; general annotators may
  produce plausible but wrong references. Require provenance and a second reviewer, as the holdout
  gate already does.
- Sending fact packets out is low risk (public CMS data) but adds a data-processing agreement and
  account to manage.
- Hosted GPU latency includes network and shared-hardware effects of its own and still does not
  measure total compute cost on the maintainer's machine.
- Paying before the free suite has produced its first real comparison risks buying precision the
  decision does not need.

### Sources

- [Scale AI pricing](https://scale.com/pricing) (not reachable when checked)
- [Surge AI](https://www.surgehq.ai/) (not reachable when checked)
- [Labelbox pricing](https://labelbox.com/pricing/) (not reachable when checked)
- [HumanSignal (Label Studio) pricing](https://humansignal.com/pricing/) (not reachable when checked)
- [Hugging Face pricing](https://huggingface.co/pricing) (not reachable when checked)
- [RunPod pricing](https://www.runpod.io/pricing) (not reachable when checked)
- [Lambda pricing](https://lambda.ai/pricing) (not reachable when checked)
- [ModelROI local cost and latency limits](methodology.md#limits)
