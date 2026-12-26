# Risk-weighted routing simulator

Instead of choosing one model for every request, an AI product team can send each kind of task to a
different model. The simulator shows what that would cost and what quality it would keep, using only
results already measured in a saved matched benchmark. It calls no model.

## Inputs

| Input | Meaning |
|---|---|
| Category | A task type in the saved run, such as `hospital_ops_missing_scope` or `math` |
| Risk tier | **Standard** or **High risk**, chosen per category |
| Monthly requests | Expected volume per category |
| Tier requirement | Minimum success rate, evidence basis (certified or exploratory), minimum cases, optional p95 limit |
| Price | USD per request (entered per 1,000), per model. Empty means unknown |

Defaults: high risk 95% certified, standard 80% exploratory, at least 5 cases, no latency limit,
1,000 requests per category, and $0 in provider fees for local models.

## Rules

1. **Evidence:** a model needs results for the category, at least the minimum cases, and an observed
   success rate at or above the requirement.
2. **Certified tiers:** the Wilson 95% lower bound must also reach the requirement. A perfect 10 of 10
   has a lower bound of 72%, so it cannot certify a 95% requirement; this is reported, not hidden.
3. **Exploratory tiers:** the observed rate is enough, and the route is labelled **Provisional**.
4. **Cost and latency:** an unknown price, or a p95 above the limit, makes a model ineligible. Latency
   from fewer than 100 completed observations is labelled provisional.
5. **Choice:** among eligible models, the lowest cost per successful task (price ÷ success rate);
   ties go to higher success, then lower median latency, then model ID.
6. **No eligible model:** the category is unrouted, every model's reason is listed, and the requests
   are reported as needing human handling or more evidence. A cheaper model that missed the bar is
   never used as a fallback.
7. **Baseline:** "One model for everything" uses the best single model that is eligible in every
   category with requests, under each category's own tier; if none is, it says so.

## Outputs

For each strategy: monthly cost, cost per successful task, expected successful tasks, high-risk
success rate (unrouted high-risk requests count as not completed) and requests with no qualifying
model. For each category: the route and its status, the measured passes and Wilson lower bound,
median latency, cost per success and monthly cost, plus every model's status and reasons. **Export
routing JSON** saves the inputs, evidence and results.

## Verification

- 30 hand-designed fixtures in [`datasets/routing/v1/fixtures.json`](../datasets/routing/v1/fixtures.json)
  each set the expected route per category and the expected single model, written from the rules
  above, not from the code. Tests check every fixture against them.
- For every fixture and category, tests also check the invariants: the chosen model meets the minimum
  cases, the observed rate, an independently computed Wilson bound for certified tiers, a known price
  and the latency limit; every model cheaper per success was ineligible; an unrouted category has no
  eligible model and no cost.
- Making the engine pick the cheapest model regardless of the bar fails 37 tests.
- The API test simulates from a saved benchmark with no judge call, and rejects categories the run
  does not contain and reports without case-level results.
- Browser checks drive the simulator with the real routing engine behind mocked endpoints. The README
  screenshot uses a sample benchmark, not measured results.

## Limits

- Prices are assumptions entered by the user unless they come from a real price list on a stated date.
- Expected successes assume the tested cases represent production traffic; small samples make that
  uncertain, which is why certified tiers use the Wilson lower bound.
- The simulator plans; it does not route live traffic.
- Local provider fees exclude hardware and electricity, which are not measured.
- Results apply to the saved run's cases and models only, not to models in general.
