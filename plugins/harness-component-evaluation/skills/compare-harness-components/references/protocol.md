# Paired evaluation protocol

Run from the installed `compare-harness-components` directory. Put study data in a separate private workspace. The commands below use relative names for clarity. The planner and importer need Python 3.11+. Use `uv run` or install `reportlab>=4,<6` to render both formats.

## Contents

- [Freeze the design](#freeze-the-design)
- [Collect evidence](#collect-evidence)
- [Read the comparison](#read-the-comparison)
- [Private eligibility checks](#private-eligibility-checks)
- [Read the first chart](#read-the-first-chart)
- [Iterate from development](#iterate-from-development)
- [Validate one frozen candidate](#validate-one-frozen-candidate)

## Freeze the design

Copy `assets/examples/harness.json` or `assets/examples/plugin.json` to `plan.json` and replace every demo value. Keep `synthetic` true for simulated results. Write the hypothesis, public labels and check names in English before freezing the plan. Use display labels that are safe to publish. The hypothesis stays in the private record. Keep original prompts, identifiers and evidence unchanged. For a real experiment, plan the following before execution.

| Field | Meaning |
| --- | --- |
| `study`, `hypothesis`, `split` | Short opaque ID, one public-safe sentence, and one of `development`, `validation` or `holdout`. Each split has a separate schedule. |
| `kind` | One varied factor such as `harness`, `plugin`, `model`, `tools`, `retrieval`, `grader` or another lowercase slug. |
| `baseline`, `candidate` | Each has a public `label` (up to 32 characters) and exact private `value` such as a build ID, SHA-256 or `disabled`. Retain bundle and runtime evidence. |
| `controls` | Pin model, harness, environment, tools, sampling, state, budget and rubric. Omit the varied key. For a deterministic component without a model, use the literal `"none"` for `model`. Include additional fixed settings as strings. For Harbor also set `reward_key` and numeric `pass_threshold`. For grader changes keep a separate fixed human rubric. |
| `cases` | Each case has a unique opaque `id`, independent `family`, unique lowercase SHA-256 `checksum` of the frozen task and `suite` of `regression` or `capability`. Use the native trial checksum for Harbor. Optionally give every case one predeclared English `category` of up to 38 characters. Omit it everywhere if there is no meaningful grouping. |
| `repeats`, `seed` | Fixed attempts per case per arm and integer order seed. Record actual provider seeds separately. |
| `checks` | Up to four binary diagnostics, each with `id`, public `label` and minimum acceptable candidate pass fraction `min_rate` from 0 to 1. Use an empty list if none. |
| `gates` | Required `min_gain_pp`, `max_losses` and two-sided significance level `alpha`. Optional candidate ceilings for mean `max_cost_usd`, nearest-rank `max_p95_s` and mean `max_tokens` per attempt. The examples use illustrative limits. |

~~~sh
python scripts/compare_components.py plan plan.json --out schedule.json
~~~

Keep an independent record of the resulting digest and the approved study design. The planner shuffles case/repeat pairs and alternates which arm runs first. A schedule binds each observation to the planned configuration and task. Hashes detect accidental drift against an existing record. They cannot prove what an executor loaded or who approved a plan. The `harbor-organize-evaluations` workflow owns private release gates, attestation and split isolation.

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

`passed` records task outcome. A critical violation independently vetoes adoption even if the task was completed. Use all and only the planned check IDs. Report comparable agent latency in seconds and total input plus output tokens, counting cached input once. Use JSON `null` for unmeasured usage. Record semantic failures and timeouts caused by the component under the agreed rubric. Keep external exceptions separate and use `harbor-resume-external-failures` for eligible recovery. Never replace a valid failure with a later success.

~~~sh
uv run scripts/compare_components.py report schedule.json results.jsonl --out round-01 --report-dir brief-01
~~~

The [coverage audit](coverage.md) can inspect partial evidence privately. A changed schedule, incomplete pair, duplicate, extra row or invalid measurement aborts scoring. Preserve original observations and document missing evidence. Never infer pairing from file order or retroactively claim preregistration.

### Output files

With `--report-dir brief-01`, the new folder contains only Markdown, SVG and PDF. The JSON records stay in `round-01`. Keep the directories separate, with neither inside the other. Omitting `--report-dir` places all files together under `--out`. Keep that combined directory private. Before sharing a brief, review the arm labels, check labels, development categories and fixed model identifier. The brief includes `controls.model` when the model is held fixed.

| File | Audience and content |
| --- | --- |
| `report.md` with `reliability.svg` | English brief with the two rates, uncertainty, task outcomes, matched failures, resource use and study scope. Keep both files together. |
| `report.pdf` | The same data and vector chart in a self-contained document. Long tables may continue onto another page. |
| `summary.json` | Private study record, including hashes, diagnostic rates, usage, paired counts, gate comparisons and `meets_gates`. |
| `development-cases.json` | Private development records only. Each case lists the outcome, pass counts and failed, critical or missed-check repeat numbers. The [check and task counts](method.md#4-locate-differences-without-assigning-a-cause) include successful attempts as well as failures. Use the two digests to match the evidence set. |

## Read the comparison

The brief contains observations only. Keep rankings, conclusions about causes, rollout decisions and proposed changes out of all published formats. Label synthetic results once at the top.

- The first table counts **tasks passed every time**. The four columns partition all tasks. “Neither passed” includes tasks with a mix of failed and successful attempts. The group rows use the approved categories, or the two suites when categories are absent. If any group contains just one task, the brief omits that entire partition to prevent recovery by subtraction. The regression note is also omitted if its tasks are exactly a combination of whole categories or differ from one by a single task. For example, a category with three regression tasks and one other task would expose the fourth outcome if those were the only regression tasks. With more than four groups, the group table follows the paired failures. Validation and holdout show totals only. Aggregation alone does not guarantee anonymity, especially for small cohorts or overlapping slices.
- The second table changes the unit to **matched attempts** and counts **failures**. For example, an A-only miss means A failed that check and B passed on the same task and repeat. Each row sums to the number of pairs. Never add failure counts down a column because one attempt can miss multiple checks. Critical incidents are independent of task completion.
- Mixed tasks have at least one pass and one failure. Tasks with zero passes are separate. The private record includes any-success (`pass@k` over the observed attempts), all-success (`pass^k`), per-attempt and check pass fractions. Missing usage leaves the corresponding metric unavailable for that arm. For partial coverage the brief reports measured attempts over planned attempts in chart order. Private `usage_counts` records the number measured per field and arm, including measured zeros.
- Treat differences as B minus A. For failures, time, tokens and costs, a positive difference means **more** of the quantity. Report actual units. Avoid combining heterogeneous measures into one score.

### Private eligibility checks

- Use an exact two-sided McNemar test on discordant independent task pairs. Four B-only passes without A-only passes give p = 0.125 regardless of the number of attempts. For repeated families, withhold the test and predefine an independent or family-level analysis.
- The default workflow is for reliability gains. It checks a positive gain meeting the minimum, p at or below alpha, zero critical events in B, every required regression case passing in B, and all other declared floors and ceilings. A failed or unmeasured required check blocks the validation handoff. An efficiency-only experiment needs a separately justified noninferiority protocol.
- The private `gate_findings` array contains the metric, observed value, comparison operator and threshold for each unmet or unmeasured requirement. `meets_gates` controls validation eligibility only. The data do not authorize a release.

### Read the first chart

- Bars show the fraction of tasks that passed every attempt. Each capped line spans **±1 bootstrap standard deviation (SD) of the rate**. The SD estimates how the rate varies when resampling the same number of task pairs with replacement. It is the standard error of the rate under the empirical distribution. For a binary outcome this is exactly `sqrt(p * (1 - p) / n)` with observed rate `p` and `n` task pairs. Repeats belong to their task. Neither individual attempts nor the spread of individual pass/fail flags is the unit of this chart.
- The caption shows the intersection of the two ranges on the 0–100% scale. Overlap is descriptive. It gives neither the probability that one system wins nor a test of equivalence. Zero observed SD can occur when every task has the same outcome.
- The **confidence interval** estimates the paired change in percentage points (B minus A). Its nominal level is `1 - gates.alpha`, for example 95% at 0.05. The [Tango paired score interval](https://search.r-project.org/CRAN/refmans/PropCIs/html/scoreci.mp.html) uses wins, losses and the full pair count. It is approximate and can differ from the exact McNemar test in small samples. The brief adds digits when rounding the exact p-value would obscure its relation to the threshold. Only the unrounded exact test and frozen guardrails affect validation eligibility.
- With fewer than two task pairs or shared families, omit the whiskers and interval and state why. For grouped data, prespecify a separate family-level analysis. In JSON, `rate_bootstrap_sd` is a fraction, `uncertainty.sd_overlap_pct` contains percent endpoints (empty for no overlap), and `uncertainty.delta_ci_pp` contains percentage-point endpoints. Unavailable values are `null`.

## Iterate from development

~~~sh
python scripts/compare_components.py iterate schedule.json results.jsonl assets/examples/change.json --out next.json
~~~

Replace the example change with a new study ID, revised hypothesis, exact new candidate, one failing and one preserved development case from the prior candidate. A case counts as preserved only if every attempt passes all checks with no critical violation. Keep the change file and evidence for audit. `iterate` checks the two examples, retains A and the fixed design, and hashes the prior protocol, measurements and change into the new schedule. It does not mutate the component or reuse any measured outcome. Run both arms again. Never iterate from private splits. Compare the fresh measurements with the preceding round using [the evolution workflow](evolution.md).

The fixed A estimates the effect of each candidate relative to the original baseline. To measure the incremental effect of a revision, start a separate plan with the previous version as A.

## Validate one frozen candidate

Only the independent evaluator should prepare the private schedule after recording the one-time release in the study ledger.

~~~sh
python scripts/compare_components.py validate schedule.json results.jsonl validation.json --out private-schedule.json
~~~

Both `iterate` and `validate` reject non-development schedules before opening observations. The validation command opens the sealed cohort only after verifying the development measurements, eligibility and presence of the predeclared lock. It then checks the private file digest and disjoint IDs, families and checksums. It freezes both variants, controls, repeats and thresholds. It creates a schedule and never runs the agents. Use the same collection and report commands against the new schedule. The organizer must enforce one-time access, verify semantic independence and authorize any later holdout. The CLI alone cannot enforce an access boundary. Use `plan` directly on a private split only when an external protocol has already bound the exact pair and released that split.

Review all public labels, IDs and hypotheses for disclosure. Keep schedules, observations, change records and native reports private. Send only reviewed aggregate briefs outside the study directory. Follow the organizer's publication allowlist for versioned study outputs.
