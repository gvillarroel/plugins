# Paired evaluation protocol

Run from the installed `compare-harness-components` directory. Put study data in a separate private workspace. The commands below use relative names for clarity. The planner and importer need Python 3.11+. Use `uv run` or install `reportlab>=4,<6` to render both formats.

## Freeze the design

Copy `assets/examples/harness.json` or `assets/examples/plugin.json` to `plan.json` and replace every demo value. Keep `synthetic` true for simulated results. Write the hypothesis, public labels and check names in English before freezing the plan. They appear verbatim in generated outputs. Keep original prompts, identifiers and evidence unchanged. For a real experiment, plan the following before execution.

| Field | Meaning |
| --- | --- |
| `study`, `hypothesis`, `split` | Short opaque ID, one public-safe sentence, and one of `development`, `validation` or `holdout`. Each split has a separate schedule. |
| `kind` | One varied factor such as `harness`, `plugin`, `model`, `tools`, `retrieval`, `grader` or another lowercase slug. |
| `baseline`, `candidate` | Each has a public `label` (up to 32 characters) and exact private `value` such as a build ID, SHA-256 or `disabled`. Retain bundle and runtime evidence. |
| `controls` | Pin model, harness, environment, tools, sampling, state, budget and rubric. Omit the varied key. Include additional fixed settings as strings. For Harbor also set `reward_key` and numeric `pass_threshold`. For grader changes keep a separate fixed human rubric. |
| `cases` | Each case has a unique opaque `id`, independent `family`, unique lowercase SHA-256 `checksum` of the frozen task and `suite` of `regression` or `capability`. Use the native trial checksum for Harbor. |
| `repeats`, `seed` | Fixed attempts per case per arm and integer order seed. Record actual provider seeds separately. |
| `checks` | Up to four binary diagnostics, each with `id`, public `label` and minimum acceptable candidate pass fraction `min_rate` from 0 to 1. Use an empty list if none. |
| `gates` | Required `min_gain_pp`, `max_losses` and two-sided significance level `alpha`. Optional candidate ceilings for mean `max_cost_usd`, nearest-rank `max_p95_s` and mean `max_tokens` per attempt. The examples use illustrative limits. |

~~~sh
python scripts/compare_components.py plan plan.json --out schedule.json
~~~

Keep an independent record of the resulting digest and the approved study design. The planner shuffles case/repeat pairs and alternates which arm runs first. A schedule binds each observation to the planned configuration and task. Hashes detect accidental drift against an existing record. They cannot prove what an executor loaded or who approved a plan. The [study organizer](../../harbor-organize-evaluations/SKILL.md) owns private release gates, attestation and split isolation.

For a guarded handoff, have an independent evaluator prepare a private JSON object with just a new `study` ID and a `cases` array in this format. Before any run, add the SHA-256 of the exact private file bytes as `controls.validation_lock`. Keep the file inaccessible to the optimizer. Record the hash and assignment in the sealed study. The evaluator can compute it with `sha256sum validation.json` or `Get-FileHash validation.json -Algorithm SHA256`, converted to lowercase.

## Collect evidence

For Harbor, use the [two-job import](harbor-import.md). Otherwise dispatch each scheduled run to the appropriate executor in an isolated workspace. Resolve the opaque case ID against the frozen task registry, use the arm value and controls, verify observed settings and record the native run ID privately. Only the task and allowed inputs reach the agent. The executor never receives the hidden rubric or comparison history.

For each entry in `schedule.runs` copy its six identity fields unchanged into one line of `results.jsonl`. Add these fields from the verifier and usage records.

~~~json
{
  "passed": true,
  "critical": false,
  "checks": {"tool": true, "evidence": true},
  "cost_usd": 0.014,
  "latency_s": 6.8,
  "tokens": 1320
}
~~~

`passed` records task outcome. A critical violation independently vetoes adoption even if the task was completed. Use all and only the planned check IDs. Report comparable agent latency in seconds and total input plus output tokens, counting cached input once. Use JSON `null` for unmeasured usage. Record semantic failures and timeouts caused by the component under the agreed rubric. Keep external exceptions separate and follow [eligible recovery](../../harbor-resume-external-failures/SKILL.md). Never replace a valid failure with a later success.

~~~sh
uv run scripts/compare_components.py report schedule.json results.jsonl --out round-01
~~~

Both English briefs start with the comparison, recommendation and a one-sentence reason. Label simulated data once at the top. Show the primary rates and uncertainty first, then the quality and resource breakdown, then the setup, statistical method, limits and next step. Use colorset1 as a restrained accent. Keep study IDs, digests and the complete list of gate findings in `summary.json` for audit.

Keep `report.md` and its `reliability.svg` together. The PDF embeds the same vector chart. The Markdown image description retains counts, rates and standard deviations for readers without images. The output also includes `summary.json`. Use fresh paths. A changed schedule, incomplete pair, duplicate, extra row or invalid measurement aborts scoring. If preexisting data lack proof of matching treatment, cases and repetitions, document the missing evidence. Do not invent pairings or claim retrospective preregistration.

## Interpret the decision

- The primary binary outcome is success on **all k attempts of a case** (empirical `pass^k`). Compare the two proportions in percentage points. A win means only B passed every attempt. A loss means only A did. Ties include both passing and both failing.
- Also report the observed fraction with **any success** (`pass@k` when exactly k trials were run), success per attempt, per-check rates and resources. If any value is missing for a resource in an arm, the arm's metric is unavailable. An unmeasured required candidate limit blocks a favorable result.
- Use an exact two-sided McNemar test on discordant case pairs. Four wins with no losses give p = 0.125 even with many attempts per case. If families repeat, the report is descriptive and withholds the test. Use a separately preregistered family-level analysis or independent cases. Interpret p alongside effect size, power and losses. Insufficient evidence never establishes equivalence.
- This automated rule targets **reliability gains**. Require a positive gain meeting the minimum, p at or below alpha, zero critical failures in B, every required regression case passing all attempts, and all other declared limits. Any violation retains A. Missing evidence defers the recommendation. A qualifying development result only advances to independent validation. For an efficiency-only study use a separately justified noninferiority design and decision rule.

### Read the first chart

- Bars show the fraction of tasks that passed every attempt. Each capped line spans **±1 bootstrap standard deviation (SD) of the rate**. The SD estimates how the rate varies when resampling the same number of task pairs with replacement. It is the standard error of the rate under the empirical distribution. For a binary outcome this is exactly `sqrt(p * (1 - p) / n)` with observed rate `p` and `n` task pairs. Repeats belong to their task. Neither individual attempts nor the spread of individual pass/fail flags is the unit of this chart.
- The caption shows the intersection of the two ranges on the 0–100% scale. Overlap is descriptive. It gives neither the probability that one system wins nor a test of equivalence. Zero observed SD can occur when every task has the same outcome.
- The **confidence interval** estimates the paired change in percentage points (B minus A). Its nominal level is `1 - gates.alpha`, for example 95% at 0.05. The [Tango paired score interval](https://search.r-project.org/CRAN/refmans/PropCIs/html/scoreci.mp.html) uses wins, losses and the full pair count. It is approximate and can differ from the exact McNemar test in small samples. The exact test and the frozen guardrails control the decision.
- With fewer than two task pairs or shared families, omit the whiskers and interval and state why. For grouped data, prespecify a separate family-level analysis. In JSON, `rate_bootstrap_sd` is a fraction, `uncertainty.sd_overlap_pct` contains percent endpoints (empty for no overlap), and `uncertainty.delta_ci_pp` contains percentage-point endpoints. Unavailable values are `null`.

## Iterate from development

~~~sh
python scripts/compare_components.py iterate schedule.json results.jsonl assets/examples/change.json --out next.json
~~~

Replace the example change with a new study ID, revised hypothesis, exact new candidate, one failing and one preserved development case from the prior candidate. A case counts as preserved only if every attempt passes all checks with no critical violation. Keep the change file and evidence for audit. `iterate` checks the two examples, retains A and the fixed design, and hashes the prior protocol, measurements and change into the new schedule. It does not mutate the component or reuse any measured outcome. Run both arms again. Never iterate from private splits.

The fixed A estimates the effect of each candidate relative to the original baseline. To measure the incremental effect of a revision, start a separate plan with the previous version as A.

## Validate one frozen candidate

Only the independent evaluator should prepare the private schedule after recording the one-time release in the study ledger.

~~~sh
python scripts/compare_components.py validate schedule.json results.jsonl validation.json --out private-schedule.json
~~~

This checks the development gates, private file digest and disjoint IDs, families and checksums. It freezes both variants, controls, repeats and thresholds. It creates a schedule and never runs the agents. Use the same collection and report commands against the new schedule. The organizer must enforce one-time access, verify semantic independence and authorize any later holdout. The CLI alone cannot enforce an access boundary. Use `plan` directly on a private split only when an external protocol has already bound the exact pair and released that split.

Review all public labels, IDs and hypotheses for disclosure. Keep schedules, observations, change records and native reports private. Send only reviewed aggregate briefs outside the study directory. Follow the organizer's publication allowlist for versioned study outputs.
