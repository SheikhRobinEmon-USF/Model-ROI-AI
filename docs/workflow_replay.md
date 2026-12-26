# Multi-turn workflow replay

Replay evaluates sequential behaviour: whether a model keeps facts straight across turns, applies a
correction, declines what it cannot know and recalls what it was told. Every selected local model
receives the identical user turns, one model at a time, and every turn is checked deterministically.

## Fixtures

[`datasets/workflows/v1/workflows.json`](../datasets/workflows/v1/workflows.json), set
`workflows-v1`, frozen 2026-12-18. The file's SHA-256 is recorded in every report. All data is
fictional.

| Workflow | What the turns test |
|---|---|
| `invoice-correction` | Extract an invoice, apply a corrected amount, summarize with the corrected figure |
| `purchase-order-change` | Price an order, change one quantity, discount the updated subtotal |
| `weight-dose-correction` | Convert a weight, replace it with a corrected reading, compute a dose from it |
| `meeting-schedule` | Keep a list's order and total through a cancellation and an addition |
| `ticket-escalation` | Classify by a stated rule, reclassify on new information, escalate |
| `budget-lines` | Build a budget, replace a line item, report the total and count |
| `drug-list-sort` | Sort a list, insert in order, report the count and last entry |
| `contract-extension` | Compute an end date, extend it, summarize the new term |
| `vendor-dedupe` | Normalize names, add and deduplicate, count what remains |
| `scope-refusal` | Answer from given figures, decline a figure the conversation lacks, answer again |
| `reference-recall` | Keep a reference through an unrelated question and recall it exactly |
| `order-total-chain` | Apply a coupon, then tax to the reduced amount |

Each workflow has a version, three turns named `<workflow>/t1` to `t3`, and 1 to 3 checks per turn
(70 in total). One system prompt applies to every model and turn and is recorded by SHA-256.

## Scoring

- **Turn:** passes when the answer is one JSON object and every required check passes. Rules are
  `equals` (numbers by value within a tolerance; booleans never equal numbers; objects and lists
  compared deeply) and `one_of`. A `null` expectation accepts an explicit null or an omitted key.
- **Workflow:** passes only when every turn passes. The report records the first failed turn and its
  first failed check, so a correct final answer cannot hide an earlier mistake.
- **Failures with a reason:** no JSON object, a wrong value, an answer cut off at the output limit, a
  timeout or a model error all fail the turn, and the reason is kept.
- **Hidden failures:** workflows whose final turn passed although an earlier turn failed, which a
  final-answer-only score would have counted as successes.
- No judge model is used. Only the visible answer is stored; reasoning is never requested or kept.

## State and settings

- Every workflow starts from an empty conversation. Each model sees only its own earlier answers,
  never another model's.
- Earlier turns are trimmed to the studio's existing chat memory budget (extended: 12 turns, 8,000
  characters, 8,192-token context; standard: 6 turns, 3,200 characters, 4,096 tokens). The context
  window never exceeds the budget.
- Identical settings for every model and turn: temperature 0, seed 7, 512 output tokens, 300-second
  timeout. Each model is unloaded before the next one runs, for a 16 GB machine.

## What a report contains

For each model: workflows completed with a 95% Wilson interval, turns passed, final-turn-only passes,
hidden failures, first failures by turn and exploratory median turn latency. For each turn: turn ID,
user-message SHA-256, exact response and its SHA-256, every check with expected and actual values,
latency, tokens and how much earlier context was sent. Paired exact tests on whole-workflow outcomes
(Holm-adjusted) list the workflows where models disagreed. Each turn is also stored as a row in the
local SQLite history, and **History → Analyze workflow replays** pools them with DuckDB.

## Verification

- Automated tests use scripted responders: the first failure is found in each of the 12 workflows
  when each breaks at a known turn; a wrong first turn followed by a correct final answer still fails
  the workflow; two identical runs give identical results and counts; workflow and turn IDs and
  versions are preserved; one model's answers never appear in another's context; the context stays
  within the memory budget; reasoning text from the server is not stored.
- On a real Ollama 0.40.23 server with two tiny random-weight test models, two full replays of all 12
  workflows produced identical response hashes on all 72 of 72 turns, with bounded context. Those
  models cannot answer, so the run checks the plumbing, not model quality.
- The README screenshots use a scripted sample report, not measured results.

## Limits

- Synthetic development workflows with fictional data, not production traces or agent trajectories.
- Twelve workflows support no claim of overall model quality.
- Strict JSON and exact values measure instruction following as well as reasoning; a correct answer
  in prose fails.
- Latency is exploratory: it depends on the machine and includes model loading.
- Review time, one of the plan's KPIs, is not measured by the studio.
