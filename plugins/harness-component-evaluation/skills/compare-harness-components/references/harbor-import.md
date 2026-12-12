# Import two native Harbor jobs

Use this adapter when each arm has a complete, single-job `final-report.json` from `harbor-run-results`. Keep the native jobs, locks, mapping and JSONL private. Use Python 3.11+ from the installed `compare-harness-components` directory for the adapter commands below.

## Before running

1. Freeze both treatments and record their exact identities in the plan. Set `controls.model` to the identifier Harbor emits, including the provider when present. For `kind: model`, put the respective identifiers in each arm's `value` instead. Set `controls.reward_key` and numeric `controls.pass_threshold` to the predeclared verifier gate. Assign each case a unique `TrialResult.task_checksum` as 64 lowercase SHA-256 hex characters. Harbor's `JobLock.task.digest` hashes a different representation. Check that digest separately against the frozen task source.
2. For `kind: harness`, use the actual `agent@agentVersion` strings as `baseline.value` and `candidate.value`, e.g. `codex@1.0` and `pi@2.0` (illustrative). For plugins, skills and other changes, set `controls.harness` to the one fixed `agent@agentVersion`. Use human names in the labels. Preserve evidence of the installed component digest, enabled state and actual loading per arm.
3. Retain a launch record linking each scheduled case, arm and repeat to its native trial ID before scoring. Keep the seed, order, isolation probes, budgets and any overrides in the private ledger. Plan one evaluable attempt per slot. Leave automatic retries disabled.
4. Generate one report per arm with the bundled `harbor-run-results` reporter. Pass the same reward key and threshold to each invocation. Use the native `--compare` additionally when its contract applies, for example when changing only skill provenance. It requires matched agents and versions. A deliberate harness comparison uses the two individual reports and its own controlled study.

For harness and model comparisons, the adapter checks the reported skill names for each task across repeats and arms. It also compares the job-level sets of skill names and digests. Export both jobs with the bundled reporter to include `skills` and `skillProvenance`. A null digest identifies an unverified version. Matching inventories alone cannot establish which version a trial loaded. Check the trial locks separately. Skill and plugin experiments allow these inventories to differ.

For Harbor 0.18.0, obtain the plan checksum from the exact local task directory with the same bytes used for execution. The legacy trial checksum covers the directory via `dirhash`. Compare the separate packager digests in the native locks as part of the review.

~~~sh
uv run --with harbor==0.18.0 python -X utf8 -c "from dirhash import dirhash; print(dirhash('tasks/t01', 'sha256'))"
~~~

For the default reward and threshold, generate both reports as follows.

~~~sh
uv run ../harbor-run-results/scripts/report_harbor_jobs.py jobs/base --reward-key reward --pass-threshold 1 --output-dir base
uv run ../harbor-run-results/scripts/report_harbor_jobs.py jobs/test --reward-key reward --pass-threshold 1 --output-dir test
~~~

## Review and convert

~~~sh
python scripts/import_harbor.py schedule.json base/final-report.json test/final-report.json --template mapping.json
~~~

Review the template against the launch record and actual locks. Confirm the report hashes, job identities, task digests, treatment values, environment, verifier, permissions, costs policy, memory isolation and all other frozen settings. Require comparable runtime evidence in both arms. A plugin available on disk and a plugin the harness actually invoked are different observations. Record both. The report alone cannot establish those controls.

- Bind each `trial_id` to its one-based `repeat` using the launch record. Only single repeats are prefilled. Never infer pairs from sorted IDs, report order, outcome or timestamps.
- Fill each `critical` flag (true means a critical violation) and every planned `checks` flag (true means that check passed) from independent verifier evidence or a blinded review. Missing labels remain unresolved.
- Set `reviewed_controls` to `true` only after establishing equivalence outside the treatment and logging the evidence. If an attempt cannot be bound, a control changed, or a job reported an exception, stop the comparison. Route eligible external errors through the existing recovery workflow. Never remove failed attempts to manufacture a complete pair.

~~~sh
python scripts/import_harbor.py schedule.json base/final-report.json test/final-report.json mapping.json --output results.jsonl
python scripts/compare_components.py report schedule.json results.jsonl --out comparison --report-dir brief
~~~

Use the resulting file as the observations input to the component report. Each row preserves the scheduled identifiers, pass flag, review labels, cost in USD, agent latency in seconds and total tokens (input already includes cached input). Missing usage stays null. Match the two job versions and use a common reporter version for both exports. The adapter checks version agreement, job timestamps, pass rates, metric coverage, totals, averages, standard deviations and extrema against the trial data, plus the reviewed file digests. For multi-step runs, regenerate exports from the original results with the bundled reporter so incomplete usage stays null. A report alone cannot reveal missing step data that an older exporter already summed. It cannot authenticate the original jobs or independently validate an evaluator's attestation. It refuses existing output files.
