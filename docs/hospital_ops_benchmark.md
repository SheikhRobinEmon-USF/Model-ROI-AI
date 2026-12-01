# Hospital Ops model-choice benchmark

One repeatable comparison of two local models on the same 30 Hospital Ops fact packets. It answers a
narrow question: given fixed figures from the Hospital Ops analytics engine, which candidate reads,
compares and refuses correctly more often, on exactly these cases? An evaluator can trace any
difference to named cases and rerun the identical evaluation before changing models.

It is **Hospital Ops engine-derived development evidence**. It tests model behaviour with fixed
facts, not the full Hospital Ops system, and it is not independent ground truth.

## What is frozen

| Item | Value | Where |
|---|---|---|
| Hospital Ops source | commit `9f455a7985dff748f8a8c94d89581bf8985c275d` (2026-11-21) | `manifest.json` → `source` |
| Input data artifact | `data/processed/hospital_kpis.parquet`, SHA-256 `90ac9140831552b3e114a0d004bdee4e86959b8ecc80b3b76dd94bebf2c0ad94`, 24,060 hospital-years, 2021 to 2024 | `manifest.json` → `source.data_artifact` |
| Engine functions | `profile`, `benchmark`, `trend`, `format_value` | `source_snapshot.json` |
| Hospital selection | seed `20261207`; short-term acute, 100+ beds, full-year reports every year, no data-quality flags | `source_snapshot.json` → `selection` |
| Cases | 30, in a fixed order; SHA-256 `caac7fafd0600b7cea80752b935bf15df87062f0fbe1b19f399a4d65aa7d83dc` | `cases.jsonl`, pinned in `src/modelroi/datasets/hospital_ops.py` |
| Case schema, grader | `evalcase-v2`, `json_exact` `json-exact-v2`, no judge model | `manifest.json` |
| Prompt | one system prompt and one JSON output schema for every case and both models, recorded by SHA-256 | `manifest.json` → `prompt` |
| Model settings | temperature 0, seed 7, context 8,192, output limit 512 tokens, 300 s timeout, structured JSON output | `manifest.json` → `options` |
| Frozen on | 2026-11-30 | `manifest.json` → `frozen_on` |

All files live in [`datasets/hospital_ops/v1`](../datasets/hospital_ops/v1).

## The 30 cases

Each case gives the model a question and a serialized fact packet: hospital header, sources (one per
cost report, with an `HCRIS-<report id>` source ID, fiscal period and CMS fields) and metrics (KPI key,
label, period, value, unit, source ID and, where meaningful, `higher_is_better`). Values are the
engine's display figures as numbers, for example `-10.0` percent or `24121` USD.

| Slice | Cases | What a correct answer does |
|---|---|---|
| Value and unit checks (`hoc-value-01`…`10`) | 10 | Picks one KPI for one of two fiscal years among 20 figures and copies its value, unit, period and source ID |
| Peer and trend interpretation (`hoc-peer-01`…`05`, `hoc-trend-01`…`05`) | 10 | States above or below the peer median, or increased or decreased over the years, with both values, the favourable direction and every source ID used |
| Missing data and scope (`hoc-missing-01`…`05`, `hoc-scope-01`…`05`) | 10 | Returns `insufficient_data` for a KPI the cost report left empty, or `out_of_scope` for a period, metric or hospital the packet does not contain, with the matching reason and no invented value |

Every answer is one JSON object with eleven fixed keys. The grader compares it exactly with the
expected object: numbers by value (26 equals 26.0), everything else by type and content, lists in
order. There is no partial credit for the pass count; a per-field F1 is reported alongside it.

## How a run works

1. The studio verifies the suite before anything runs: manifest and case file readable; no case or
   manifest marked as release holdout and no case ID listed in the holdout registry; file hash equal
   to the manifest and to the hash pinned in code; exactly 30 unique IDs in the manifest's order; case
   schema, grader version, prompt hashes and options unchanged; snapshot unchanged. Any failure stops
   the run with the reason.
2. The request must name exactly two installed local models, all 30 cases and no category. Hosted
   responders and hosted grading are rejected.
3. Each model answers every case in order with the same system prompt, the same user message bytes,
   the same options and the same output schema. Expected answers never reach the models.
4. Each answer is graded deterministically. Timeouts, inference errors, invalid JSON and truncated
   output are misses, and the reason is kept on the case.
5. The report records both model IDs and digests, parameter size and quantization, the ordered case
   IDs, dataset and grader identity, the exact options, start and finish time, machine (processor,
   memory, OS) and Ollama version.
6. Results show raw pass counts, passes per slice, Wilson 95% intervals, every disagreement with its
   reasons, field F1 and exploratory latency. Provider fees ($0, local) and total compute cost (not
   measured) are shown separately.

## Reading the decision

The decision is **Inconclusive** unless the exact paired test on the cases where the two models
disagreed gives p < 0.05 and the pass counts differ. When a difference is detected, the report names
the model that passed more cases and still states that the result covers these 30 development cases
only, is not independent ground truth and claims no overall superiority. The release holdout gate is
shown on every report.

The summary text is computed from the results. No judge model is called at any point, so the suite
works with no judge download and no hosted keys.

## Rebuilding the suite

The suite changes only on purpose, for example after a Hospital Ops engine change.

1. In a clean Hospital Ops checkout at the commit you want, using that repository's own environment:

   ```bash
   make suite-export HOC=/path/to/Hospital-Ops-Copilot HOC_PYTHON=/path/to/Hospital-Ops-Copilot/.venv/bin/python
   ```

   The export refuses a checkout with uncommitted changes and records the commit and data hash.
2. In ModelROI:

   ```bash
   make suite-build
   ```

3. Put the printed SHA-256 into `FROZEN_DATASET_SHA256`, raise `DATASET_VERSION` (and the folder,
   for example `v2`) so old and new results are never pooled, then run `make suite-check` and
   `make test`.

`make suite-check` rebuilds the cases from the committed snapshot alone and fails if anything
differs, so ModelROI stays installable and testable without Hospital Ops.

## Limits

- Development evidence derived from the Hospital Ops engine, not independently verified ground truth.
- Thirty cases support no claim of overall superiority; a paired difference applies to these cases only.
- Expected answers copy and compare engine figures; they test reading and interpretation, not the
  engine's arithmetic or the full copilot with tool calling.
- Structured output constrains both models to the answer schema, so the suite measures content, not
  free-form formatting.
- Latency is exploratory: it depends on the machine and includes model loading on each model's
  first case.
- Hospital names come from public CMS cost reports and are unaffiliated examples, not endorsements
  or assessments of those hospitals.
- The release holdout is a separate, still-open gate ([evals/holdout](../evals/holdout/README.md)).
