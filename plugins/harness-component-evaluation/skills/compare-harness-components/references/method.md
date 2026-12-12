# Evaluate behavior and track component changes

This workflow adapts Marina Wyss's [course](https://www.youtube.com/watch?v=yeigEJPhag0), [written guide](https://www.marinawyss.com/blog/ai-evals-course) and [exercises](https://github.com/MarinaWyss/evaluating-ai-systems). The protocol hashes, decision gates and development ledger are implementation choices in this plugin. The examples have no empirical bearing on Codex, Pi or any plugin.

## 1. Observe the task and diagnose failures

[Error analysis, 11:15](https://www.youtube.com/watch?v=yeigEJPhag0&t=675s). Start with a representative random sample of real, redacted development traces. Add targeted edge cases and costly incidents as a separate diagnostic sample. Report the sampling frame. Do not project an oversampled failure rate onto production.

Read the request, available context, tool calls and arguments, returned evidence, state transitions, final artifact and actual downstream effect. Mark each concrete symptom before grouping recurring causes. One trace may have several labels. Count affected traces once per label over all reviewed traces, including successes. Prioritize by frequency, harm, detectability and reversibility. Check a nearby success to identify what must survive. Keep sensitive traces and internal model reasoning out of reports.

For example, a tool succeeds but the answer cites a stale record. Check the retrieved record first, then whether the correct context reached the model and whether the final answer used it. Test a retrieval change only after locating the first broken step.

## 2. Define the evaluation before running either arm

[Rubrics and suites, 21:44](https://www.youtube.com/watch?v=yeigEJPhag0&t=1304s). For each important failure, version a short rubric with scope, observable evidence, pass and fail boundaries, exceptions, two examples per label and a change log. Have two reviewers label a blinded sample independently. Inspect disagreements and class balance, report agreement and Cohen's kappa when defined, then revise and freeze the rubric.

- Build a **capability** suite for desired behavior and a **regression** suite for behaviors that must keep working. Include valid alternate solutions, near misses and cases where invoking the component would be wrong. Run a correct reference and a shortcut against the verifier.
- Split by independent scenario family before tuning. Keep paraphrases, templates and sibling fixtures together. Use development for diagnosis and search. Seal validation and optional final holdout from the optimizer and executor. Screen examples for leakage through files, memories, caches and retrieval.
- Prespecify one primary contrast, minimum useful gain, allowable losses, hard per-criterion floors, costs and p95 latency, repetitions, stopping budget and review owner. Pilot on development to estimate the number of independent cases and likely discordant outcomes. Three to five attempts are a useful starting point for stochastic tasks. More repeats do not create new families.

## 3. Measure the component and the end result separately

[Component checks, 31:43](https://www.youtube.com/watch?v=yeigEJPhag0&t=1903s). Change one factor. Check the actual effect in the target system with a fresh sandbox per attempt. Use repeat IDs from launch records, interleave conditions, and keep caches, retry policy, concurrency, external fixtures, permissions, sampling and time limits equivalent. Capture what actually ran.

| Factor | Hold fixed | Inspect alongside task success |
| --- | --- | --- |
| Codex vs Pi | Exact model snapshot, task, budget, external tools and grader | Version, host instructions, context handling, native defaults, tool sequence, stop reason |
| Plugin disabled vs enabled | Same host build, other plugins, task, account and model | Confirm absence in A and correct digest in B. Measure discovery, inappropriate activation, valid calls and added tokens. Include non-use in B. |
| Skill, prompt or policy | Same loader, prompt boundary and tool inventory | Selection, constraint adherence, correct refusal or escalation, output validity |
| Tool or MCP server | Same request, tool fixtures and permissions | Choice, arguments, order, side effects, failure recovery and duplicate writes |
| Memory, context or retrieval | Same corpus, access policy and starting state | Recall at a fixed cutoff, evidence use, freshness and cross-session leakage |
| Router, subagent or stop rule | Same worker pool, state and total budget | Correct handoff, missing fields, repeated work and end state |
| Model or grader | Same harness, references, case order policy and human labels | Execution success or grader sensitivity and specificity by class |

A harness comparison estimates the difference between the two tested systems, including intrinsic behavior. If model parity or another intended control is impossible, describe the combined systems and decline a single-component attribution. For a plugin comparison use separate clean profiles. Preserve cases where the enabled plugin was never selected. A forced invocation is a separate experiment. If both dimensions matter, run a crossed design with four arms and predeclare the two within-host contrasts. Adjust for multiple comparisons when making joint claims.

[Judge calibration, 40:50](https://www.youtube.com/watch?v=yeigEJPhag0&t=2450s). Prefer executable assertions, reference checks and direct state inspection. For subjective dimensions use one binary criterion per judge, with blind labels, short cited evidence and a verdict. Keep human-labeled calibration, tuning and test examples disjoint. Record TP, FP, TN and FN with the positive class defined. Measure sensitivity and specificity on untouched labels, inspect disagreement by slice and swap A/B order to detect position bias. Freeze model, prompt, threshold and rubric versions. If a class is absent or the judge misses its agreed floor, require human review before relying on its output.

## 4. Locate differences without assigning a cause

Read the two tables at their own level of detail. In the first table each task contributes once. In the failure table each task contributes once per repeat for each check. Both tables use the same matched pairs.

| Pattern | What the record establishes | Private follow-up during development |
| --- | --- | --- |
| A only or B only | One configuration passed all attempts | Inspect the first differing action. Compare the same case and repeat in the two traces. |
| Neither | Each side failed at least once | Distinguish zero passes from intermittent success. Check whether the same attempt failed on both sides. |
| Both | Each side passed all attempts | Preserve the behavior as a control. Inspect any critical event separately. |
| Task passes with a failed check | End state and diagnostic disagree | Verify alternative solutions, diagnostic scope and grader errors. |
| Stable total with case changes | Equal counts conceal different sets of passed tasks | Track entries and exits together with drift in the unchanged baseline. |
| Missing or invalid observation | Pairing is incomplete | Use the [coverage audit](coverage.md). Keep execution faults separate from completed failures. |

For each arm and check ID, `development-cases.json` includes `check_outcomes` from the same attempts. Each row below represents one possible joint outcome. The four counts for a single check sum to tasks times repeats in that arm.

| Private count | Task | Check | Evidence to inspect |
| --- | --- | --- | --- |
| `task_fail_check_miss` | Failed | Missed | First observable deviation, then the downstream effect |
| `task_fail_check_pass` | Failed | Passed | Failure outside the check or an undetected deviation |
| `task_pass_check_miss` | Passed | Missed | Alternate solution, recovery or an overly narrow check |
| `task_pass_check_pass` | Passed | Passed | Nearby success under the same constraints |

To locate one attempt, match its case, arm and repeat to the private launch record for the schedule digest. Intersect `failed_attempts` with the repeat list in `failed_checks[check_id]` for joint failures. A missing check ID in that list means zero misses after validation. Keep the verifier evidence separate from any proposed explanation. Co-occurrence alone cannot establish a cause. A critical incident may occur in any cell.

For example, if A alone passes a multiline task while B alone passes three whitespace tasks, report both effects. A net gain of two says nothing about line preservation. Group by the category assigned before execution. Record any pattern discovered after opening the data as exploratory and test it on new tasks. Keep proposed explanations and fixes in development records.

## 5. Improve one mechanism at a time

[Production and handoffs, 50:36](https://www.youtube.com/watch?v=yeigEJPhag0&t=3036s) and [improvement loop, 1:01:07](https://www.youtube.com/watch?v=yeigEJPhag0&t=3667s).

1. Use the [linked rounds workflow](evolution.md) to trace newly passed, newly missed and unresolved cases. Separate model mistakes, verifier defects and infrastructure failures. A broken verifier requires a new protocol and a rerun of both arms.
2. Record the affected family, suspected cause, smallest falsifiable change, preserved behavior and rollback artifact. Choose the component that owns the failure. A missing document suggests an index fix. A malformed argument suggests a schema or tool change. For skills, use the existing Harbor development methods when appropriate.
3. Patch a copy, record its digest, run structural and functional tests, then schedule a fresh paired round. Keep baseline, cases, checks and budgets fixed. Keep rejected rounds. Stop on budget, when no qualifying gain remains, or when the agreed goal is reached. Ranking many proposals on development is exploratory.
4. Freeze one candidate by digest. An independent evaluator compares it to the pinned baseline once on unseen families. Predeclare additional gates, aggregate by cohort and require every mandatory gate. Use a separate final holdout only after validation passes. Record a human decision to adopt, retain or defer. This report never authorizes deployment by itself.
5. Add verified development fixes to the regression suite. After adoption, monitor a random traffic sample plus labeled high-risk slices for drift, cost and failures. Roll back on a hard violation, investigate new failure modes and open a new study. Never recycle private evaluation labels as optimization feedback.
