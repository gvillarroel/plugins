# Track one component change across development rounds

Keep both schedules, measurements, change record and `evolution.json` private. Share only the reviewed contents of the separate report folder.

## See what a flat score can hide

From the installed comparison directory, use Python 3.11+ with ReportLab 4 or 5 installed and a fresh output path. Alternatively, replace `python` with `uv run`.

~~~sh
python scripts/evolution.py demo --out demo-evolution
~~~

Open `demo-evolution/report/report.pdf` or `demo-evolution/report/report.md`. The example creates two synthetic paired rounds without a model or external service. The candidate passes every attempt on **11 of 12 tasks in both rounds**. One additional task with missing filters passes consistently and one direct query stops passing consistently. The private record in `demo-evolution/evolution.json` shows the individual changes.

| Development case | First candidate | Revised candidate | Pinned baseline in both rounds |
| --- | ---: | ---: | ---: |
| t12, targeted failure | 1/3 | 3/3 | 1/3 |
| t01, preserved example | 3/3 | 3/3 | 3/3 |
| t02, separate regression test | 3/3 | 2/3 | 3/3 |

## Run an actual iteration

1. Inspect paired failures in the first **development** round. Find the earliest observable mismatch in the execution trace. Reproduce it outside the full harness where possible. Separate verifier defects and infrastructure errors from component failures. A changed verifier or case set starts a fresh study.
2. Specify one mechanism, the expected diagnostic change, a nearby case to preserve, and a falsifier. For a malformed filter, a schema change might reduce invalid arguments. Correct arguments with unchanged task failures would leave the end result unexplained.
3. Patch a copy. Record the diff, version or digest, reversal steps and local test results. Adapt [the change record](../assets/examples/change.json). Select an observed failure and a preserved case from the prior candidate. The preserved case must pass every attempt and check with no critical event.
4. Freeze a new schedule. Collect **both arms again** in clean sessions under the [original measurement protocol](protocol.md). Keep every measured outcome, including errors handled under the frozen rubric.

~~~sh
python scripts/compare_components.py iterate first/schedule.json first/results.jsonl change.json --out second/schedule.json
~~~

After collecting `second/results.jsonl`, compare the two rounds.

~~~sh
python scripts/evolution.py compare first/schedule.json first/results.jsonl change.json second/schedule.json second/results.jsonl --out evolution.json --report-dir report
~~~

The command rebuilds the expected second schedule from the first schedule, original evidence and exact change. It checks the frozen baseline, controls, cases, repetition policy, gates and schedule identity. The second observation file is opened only after the expected schedule matches. Both rounds must contain one observation for every planned attempt. Both commands accept a UTF-8 byte order mark and skip blank lines. Keep execution logs and loaded component digests separately to verify what actually ran.

## Read the aggregate report

The chart compares the two candidates. The first table also shows whether the fixed baseline changed on the same tasks. Task groups use the public categories in the original plan, or the regression and capability suites when categories are absent. The group table is omitted for a single group or a group of one task. Diagnostic rows distinguish mixed outcomes from tasks with zero passes. Misses and critical events count attempts.

Review all public labels before sharing. Keep `report.md` beside `reliability.svg`. The PDF is self-contained. Use a new report folder separate from the JSON file, or omit `--report-dir` for a private JSON-only run. The report omits case IDs, target records, configuration values and hashes.

Bar whiskers and the paired interval follow the [measurement protocol](protocol.md). They describe task sampling under a fixed comparison. Selection during tuning, external changes and timing across rounds introduce additional uncertainty. Use a fresh, interleaved comparison of the two frozen revisions on independent tasks to estimate their difference.

## Read the private evidence

- `transitions.candidate` and `transitions.baseline` each show the rate change in percentage points, counts and case IDs. A retained task passed every attempt in both rounds. A gained task did so only in the second round. A lost task did so only in the first. Neither includes partial and complete failures in both rounds.
- `paired.before` and `paired.after` separate cases passed by both arms, only the baseline, only the candidate, or neither in each round. Check for shifts in the pinned baseline alongside changes in the candidate.
- `focus.failure` and `focus.preserve` compare task passes, critical events and misses per check. `changed_measurements` includes cases where counts stay fixed but the affected repeats change. Each side lists `failed_attempts`, `critical_attempts` and `failed_checks` keyed by check ID for missed checks. These lists can overlap. Usage remains in the original observations.
- `check_outcomes.before` and `check_outcomes.after` cross each diagnostic with task completion separately for the candidate and fixed baseline. [The four counts](method.md#4-locate-differences-without-assigning-a-cause) use matched observations within a round. They stay out of the public report.
- `lineage` binds both schedules and evidence sets to the change digest. Reordering complete observations leaves the comparison unchanged.

For example, a task fails repeats 2 and 3 in both rounds. A tool check misses repeats 2 and 3 in the first round, then 1 and 3 in the second. Both totals stay at two. In the second round the task passes despite a miss on repeat 1 and fails despite a passing check on repeat 2. Locate each trace by schedule digest, arm, case and repeat in the private launch ledger. Compare the first observable mismatch with the verifier evidence and a nearby success. Repeat numbers identify scheduled slots, not identical random draws across rounds.

Keep all rounds, including those that offset each other. Stop at the recorded search budget. Freeze one version before an independent evaluator opens unseen families. Never feed validation or holdout labels into a revision. The command accepts development schedules only and makes no selection.
