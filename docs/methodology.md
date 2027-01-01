# Methodology

How ModelROI produces each number on screen, and what those numbers do and do not show.

## Quality grades

Prompt and benchmark grades use five dimensions: correctness, relevance, completeness, instruction
following and faithfulness (support from provided evidence). The overall v2 grade is the arithmetic
mean of the applicable dimensions. Missing source evidence can yield N/A for faithfulness.

Results keep the judge's identity, rubric version, scores and overall comment. Historical holistic
grades keep their original meaning.

For a custom grading target, select **Reference answer** in the composer before sending a question.
Only the judge receives the reference. Expand an answer's **Metrics** to inspect the saved
reference.

## Benchmark checks

Benchmarks check exact expected values and JSON key and type structure, separately from the judge.
Exact JSON checks preserve types: numeric `1` does not equal boolean `true`. Exceptions count as
failed cases, and truncated outputs fail grading. An answer that is exactly one Markdown code block
(for example ```` ```json ... ``` ````) is unwrapped before checking and marked `json_fenced` in the
saved result; any other text around the JSON still fails as invalid.

| Metric | Definition |
|---|---|
| Task success | Share of cases whose output matched the expected answer |
| 95% Wilson interval | Uncertainty on the success rate at the sample size used |
| Schema compliance | Share of outputs with the expected JSON keys and types |
| Extraction field micro-F1 | Correctly extracted key/value pairs, pooled over predicted and expected fields |
| Request error rate | Failed executions; a valid but wrong answer can fail the task even when the request succeeded |
| p50 and p95 | Nearest-rank elapsed attempt latency, including failed attempts |
| Decode throughput | Ollama's token generation rate, from its reported generation duration |
| Token counts | Input and output tokens as reported by the provider |
| Paired comparison | Exact test on cases only one model passed, with Holm adjustment across pairs |

## Ranking

Before a matched benchmark, set the **Ranking thresholds**. Defaults are 80% task success and 95%
schema compliance; the optional p95 limit is in seconds. A model that misses any threshold is listed
with the reason and is not ranked.

Eligible models receive a weighted score for that run:

| Component | Weight | Scaling |
|---|---|---|
| Task success | 50 | Measured rate |
| p95 speed | 20 | Inverse min-max among eligible models |
| Provider fees per success | 20 | Inverse min-max among eligible models |
| Request reliability | 10 | 1 minus the request error rate |

Equal values tie. If any model lacks cost data, the cost weight is removed for the whole
comparison. Local provider fees exclude hardware and electricity.

## Conversation context

Each model uses its own recent turns as limited conversation context. User messages and references
do not train model weights. Budgets for standard, extended and hosted long context are described in
[setup.md](setup.md#conversation-context).

## Run records

The local runner records the model digest when Ollama supplies it, the dataset SHA-256, settings,
token counts, UTC start time and per-case elapsed time. Completed prompt turns and benchmarks are
stored under `~/.modelroi/runs`, including submitted excerpts.

SQLite stores saved turns, report details, chat metadata and benchmark measurements in
transactions. History lists read indexed summaries without loading full answers. DuckDB powers
**History → Analyze saved benchmarks**, calculating pooled pass counts, mean judge grades and median
latency across saved runs. See
[storage and backup](setup.md#storage-and-backup).

## Frozen Hospital Ops suite

The Hospital Ops model-choice suite uses different rules from the other benchmarks:

- No judge model. Answers are graded only by exact comparison with the engine-derived expected
  object (`json-exact-v2`); numbers compare by value, and a per-field F1 is reported beside the pass count.
- No weighted ranking. Instead, a decision is **Inconclusive** unless the exact paired test on the
  disagreeing cases gives p < 0.05 and the pass counts differ.
- Exactly two local models, all 30 cases, identical prompts, options and output schema.
- Timeouts, inference errors, invalid JSON and truncated output are misses with the reason kept.
- Results include passes per task slice and the list of cases where the models disagreed.

See [hospital_ops_benchmark.md](hospital_ops_benchmark.md) for the cases, provenance and limits.

## Routing simulator

The simulator applies these rules to each task category of a saved benchmark:

- A model can serve a category only with at least the tier's minimum cases, an observed success rate
  at or above the requirement, a known price and, if set, a p95 latency within the limit.
- **Certified** tiers also require the Wilson 95% lower bound to reach the requirement. A model whose
  observed rate meets it but whose lower bound does not is "not certified" and cannot serve that tier.
  **Exploratory** tiers accept the observed rate and label the route provisional.
- Among eligible models, the lowest cost per successful task (price ÷ observed success rate) wins;
  ties go to the higher success rate, then the lower median latency, then the model ID.
- With no eligible model the category is unrouted and every model's reason is shown. Unrouted
  high-risk requests count as not completed in the high-risk success rate.
- The single-model baseline must be eligible in every category with requests, chosen by the same rules.
- With a latency limit and fewer than 100 completed observations, latency is labelled provisional.

Prices are what the user enters; local models default to $0 in provider fees. Expected successes
apply each category's observed rate to its volume, which assumes the tested cases represent real
traffic. The output is the lowest observed cost among qualifying models on this workload, not a
claim of better overall quality or realized savings.

## Workflow replay

Replay scores sequences rather than single answers:

- A turn passes when the answer is one JSON object (a single fenced block is unwrapped) and every
  required check passes. Checks compare numbers by value within a stated tolerance, never let a
  boolean equal a number, and accept an explicit null or an omitted key where no value may be invented.
- A workflow passes only when every turn passes. The first failed turn and its first failed check are
  recorded, so a correct final answer cannot hide an earlier mistake. Reports also show how many
  workflows a final-answer-only score would have passed ("hidden failures").
- Timeouts, model errors and answers cut off at the output limit fail the turn with their reason.
- Each model keeps only its own earlier turns, trimmed to the existing chat memory budget; the context
  window is the budget's, never larger. Models run one at a time with identical settings
  (temperature 0, seed 7, 512 output tokens).
- Completion rates carry 95% Wilson intervals; paired exact tests on whole-workflow outcomes are
  Holm-adjusted across model pairs.

See [workflow_replay.md](workflow_replay.md).

## Agent recovery

Recovery scores whether a model can continue an interrupted task without repeating or losing work:

- Each fixture's checkpoint (completed actions, an action in flight, saved values) is written to
  SQLite and read back. The resume prompt is built only from the stored copy.
- A simulated environment executes each tool call against the fixture's ground truth. Deterministic
  rules flag a repeated completed action, a retry without a status check, a lost saved value, a
  wrong or unrequested call, and a final report that does not match the true state.
- A fixture is recovered only when every action that can succeed did, no rule was broken and the
  final report is true. Recovery rates carry 95% Wilson intervals. Paired exact tests on
  per-fixture outcomes are Holm-adjusted.
- No judge model is used, and models run one at a time with identical settings (temperature 0,
  seed 7, 256 output tokens).

See [agent_recovery.md](agent_recovery.md).

## Limits

- Scores on draft cases are exploratory. Release decisions need human-reviewed references, repeated
  trials and an independent holdout.
- Latency is machine-specific and exploratory with fewer than 100 observations.
- Zero provider API fees do not imply zero electricity or hardware cost.
- Hospital cases are synthetic arithmetic examples, not independently verified CMS facts. The
  current graders do not implement the entire financial grounding specification.
- Source-grounding grades are judge assessments, not measured hallucination rates.
- Time to first token, run-to-run consistency and safety or tool-use pass rates are not measured.
