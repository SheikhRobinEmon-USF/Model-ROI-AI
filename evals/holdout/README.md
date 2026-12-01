# Holdout gate

Status: **open**. No holdout cases or results exist yet.

The release holdout is a separate release dependency from every development suite, including the
frozen Hospital Ops model-choice suite. [`manifest.json`](manifest.json) is the gate's record, and
`src/modelroi/datasets/holdout.py` enforces it:

- At least ten independently authored, previously unused cases.
- Each case records its `author`, a different `reviewer`, `provenance` evidence and a
  `reviewed_expected_output`.
- Every case is frozen (`frozen_on`) before `first_candidate_tuning_on`, the first day any candidate
  model, prompt or setting was tuned.
- No development case ID may appear here. The Hospital Ops suite refuses to run if one does, and its
  cases are permanently marked `split: dev` and `release_holdout: false`.
- For an end-to-end Hospital Ops claim, references are verified against the underlying CMS fields or
  hand calculations, and the reviewer and evidence are recorded.
- Holdout results and denominators are reported separately. The gate can be marked `ready` only when
  the cases and recorded results exist.

Draft development cases must not be relabeled as unseen holdout.
