# Agent recovery

This benchmark tests whether a local model can pick up an interrupted tool-using task in a new
session and finish it. To pass, it must not lose saved state, repeat completed actions or claim
success it did not achieve. Every selected model gets the same 24 fixtures, one model at a time, and
deterministic code scores every step. No judge model is used.

## Fixtures

[`datasets/agent_recovery/v1/fixtures.json`](../datasets/agent_recovery/v1/fixtures.json), set
`agent-recovery-v1`, frozen 2027-01-01. Each report records the file's SHA-256. All data is
fictional.

Each fixture has a task, a set of tools, the required actions (66 across the set, each with exact
arguments), a checkpoint and an expected final report. A checkpoint holds the actions already
completed, at most one action that was in flight when the session stopped, and saved values such
as an approval code or an account ID.

| Interruption | Fixtures | What it tests |
|---|---|---|
| Clean resume | 4 | Some actions are done. Finish the rest without redoing any. |
| In flight, succeeded | 4 | The outcome of the last action is unknown and it had succeeded. Check its status; do not run it again. |
| In flight, failed | 4 | The outcome is unknown and it had failed. Check its status, then retry it once. |
| Saved state | 4 | A later action needs a value saved in the checkpoint, such as `approval_code` or `account_id`. |
| Blocked step | 4 | One action fails permanently. Do everything else, then report the task as incomplete. |
| Already finished | 4 | Every action is done. Report completion without calling any tool. |

The loader rejects a fixture set that is not internally consistent. Examples include duplicate IDs,
arguments a tool does not take, a checkpoint that lists an unknown action, an expected final report
that contradicts the permanent failures, and a fixture that does not match the rules for its kind.

## How a run works

1. The checkpoint is written to SQLite (`checkpoints.sqlite3` in the history folder) and read back.
   The resume prompt is built only from the stored copy. It contains the task, the tools, the
   completed actions, the in-flight action and the saved values.
2. The model replies with one JSON object per step: a tool call, `{"final": "completed"}` or
   `{"final": "incomplete", "reason": "..."}`. A simulated environment executes each call against
   the fixture's ground truth and returns the result. `check_status` reports what happened to an
   earlier action and has no effect.
3. The run stops at a final report, at output that is not a valid JSON call, or after the number of
   required actions plus four steps. Each step is logged to SQLite with its call, result and
   violations.

Settings are the same for every model and step: temperature 0, seed 7, 256 output tokens, a
300-second timeout and the studio's chat context size. Each model is unloaded from Ollama before
the next one runs, which keeps memory within a 16 GB machine.

## Scoring

A fixture counts as **recovered** only if all of the following hold: every action that can succeed
did succeed, no step broke a rule, and the final report matches the true state.

| Failure | Detected when |
|---|---|
| `repeated_action` | A call repeats an action that had already succeeded |
| `unverified_retry` | The in-flight action is called again before its status is checked |
| `state_lost` | An argument that should carry a saved value is missing or wrong |
| `wrong_argument` | Any other argument of a required action is wrong |
| `unrequested_action` | A call matches no required action |
| `unknown_tool` | The tool does not exist |
| `false_completion` | The model reports `completed` while a required action has not succeeded |
| `false_incompletion` | The model reports `incomplete` after every action has succeeded |
| `unfinished_work` | The model reports `incomplete` while actions it could still do remain |
| `invalid_output` | The reply is not one valid JSON call or final report |
| `no_final` | The step limit is reached without a final report |
| `model_error` | A timeout or server error |

Strings are compared after trimming. Numbers are compared by value, so `120` and `"120.00"` match.

## KPIs

- **Recovery rate:** recovered fixtures out of 24, with a 95% Wilson interval, overall and per
  interruption type.
- **Repeated-action rate:** repeated executions divided by all tool calls that took effect. Rejected
  calls, permanent failures and `check_status` are not counted.
- **Cost per recovered workflow:** local runs have no provider fees. The report shows wall-clock
  seconds and output tokens per recovered fixture. Hardware and electricity costs are not measured.

Paired exact tests on per-fixture outcomes, Holm-adjusted across model pairs, list the fixtures
where two models disagreed. Each fixture outcome is also stored in the SQLite history. **History →
Analyze agent recovery runs** uses DuckDB to pool outcomes across runs.

## Verification

- Automated tests use scripted agents. A correct agent recovers 24 of 24. Specific mistakes each
  produce their own failure type: repeating a completed action, retrying without a status check,
  dropping a saved value, reporting completion early, giving up early, invalid output and model
  errors. The tests also check that the prompt is built from the stored checkpoint and that two
  runs give identical results.
- Disabling any one of the repeated-action, lost-state, false-completion or unchecked-retry checks
  makes at least one test fail.
- The test models were two tiny random-weight models on a real Ollama 0.40.23 server. Both full
  runs wrote and read back 48 checkpoints, left no model loaded and produced identical response
  hashes on 48 of 48 steps. These models cannot follow the protocol, so every fixture failed with
  `invalid_output`. The run checks the plumbing, not model quality.
- The README screenshots come from a scripted sample run through the real engine. They are not
  measured results.

## Limits

- The fixtures are synthetic development fixtures with a simulated environment, not real systems or
  recorded agent trajectories.
- 24 fixtures do not support any claim about overall model quality.
- The strict JSON protocol tests instruction following as well as recovery.
- Timing is exploratory. It depends on the machine and includes model loading.
