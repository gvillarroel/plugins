---
name: compare-harness-components
description: Compare agent harnesses such as Codex vs Pi, isolate the effect of a plugin on or off, or evolve a prompt, skill, tool, MCP server, memory, retrieval, model, routing or other harness component. Use for paired evaluations, regression analysis and concise colorset1 Markdown and PDF reports from observed runs or Harbor jobs.
---

# Compare harness components

## Identify the comparison

Read supplied studies, traces and manifests first. Ask only for missing choices that affect the experiment. Use English for all generated questions, plans, reports and diagnostics. Preserve source evidence and product identifiers. For an open request, offer these options together.

- **Harnesses** — “Which harnesses and versions should we compare, for example Codex and Pi?”
- **Plugin** — “Which plugin should we switch off and on, and on which harness?”
- **Another component** — “Which component, baseline version and specific change should we evaluate?”

Identify the task population, an observable definition of success, regressions to prevent, shared model, resource limits and whether to analyze existing evidence or collect new runs. If these are unavailable, build a draft plan and list the gaps. Never represent a synthetic example as a benchmark. Give measurements and scope only. Keep rankings, verdicts, advice and proposed fixes out of the results.

## Evaluate one change

1. Use the [evaluation method](references/method.md) to define the behavior, rubric and task population. Sample real development failures and nearby successes. Hold out entire scenario families before tuning. Calibrate the grader against independent labels.
2. Choose a [harness](assets/examples/harness.json) or [plugin](assets/examples/plugin.json) plan. Replace examples, freeze controls and document one changed factor using the [protocol](references/protocol.md). Group tasks by predeclared, public-safe English category. Keep the same rubric and budget in both configurations. For governed Harbor studies, use `harbor-organize-evaluations` to seal the design.
3. Verify the loaded version or the plugin's actual absence on each run. Interleave paired attempts in clean sessions. Read the [Harbor import guide](references/harbor-import.md) for native jobs, or use the JSONL protocol for another executor. For incomplete evidence, [audit coverage](references/coverage.md) before scoring. Keep valid failures. Never pair rows by file order.
4. Produce `report.md`, `reliability.svg` and `report.pdf` from one verified set of pairs. Use `report --report-dir` with a separate new directory for the three brief files and `--out` for private records. Review both formats. Report missing evidence if the comparison cannot be computed. Never substitute a demo for observed results.

## Present the evidence

- Open with the two rates, ±1 SD whiskers, range overlap and the confidence interval for the paired difference. Show B minus A with both names.
- Separate tasks passed every time by both, only A, only B and neither. Show counts by task category. Compare missed checks on matched attempts separately. A missed diagnostic does not establish the cause of a failed task.
- Put mixed outcomes, cost, latency, tokens, scope and statistical details last. Use colorset1 and whitespace. Keep a concise first page and continue long tables without clipping.
- Keep decisions outside every brief, including chat summaries. Never name a winner or prescribe a next step. Store eligibility checks, digests, task identifiers and development diagnostics privately. Withhold case details and category slices for validation and holdout.

## Evolve a component

Trace one observed development failure to the first broken step. Modify a copy and record the [change](assets/examples/change.json), preserved behavior and rollback. Use the [evolution workflow](references/evolution.md) to rerun both arms and compare linked rounds. Inspect newly passed and newly missed tasks even when the total stays flat. Stop at the declared search budget. Freeze one candidate for independent evaluation on fresh families. Never use private failures for tuning or deploy automatically.

## Try the workflow without a model

Run these commands from this skill directory. Use a fresh output path for each command. The examples use synthetic observations. The commands make no calls to Codex, Pi or a model provider.

~~~sh
uv run scripts/compare_components.py demo harness --out demo-harness
uv run scripts/compare_components.py demo plugin --out demo-plugin
python scripts/compare_components.py iterate demo-plugin/schedule.json demo-plugin/results.jsonl assets/examples/change.json --out next.json
uv run scripts/evolution.py demo --out demo-evolution
~~~

The third command schedules 72 fresh attempts against the same disabled baseline. The fourth compares two synthetic rounds with the same overall rate and different failed tasks. To measure actual code locally, run the [text normalization example](references/local-example.md). It makes 20 deterministic calls across ten fixtures. To isolate the incremental effect of a revision, use the previous enabled version as A in a new study.

Use Python 3.11+ with ReportLab 4 or 5 already installed as an alternative to `uv run`. The [bundled palette](assets/palettes/colorsets.json) supplies colorset1. The A/B labels and numbers remain readable in plain Markdown readers that strip HTML styling.
