---
name: compare-harness-components
description: Compare agent harnesses such as Codex vs Pi, isolate the effect of a plugin on or off, or evolve a prompt, skill, tool, MCP server, memory, retrieval, model, routing or other harness component. Use for paired evaluations, regression analysis and concise colorset1 Markdown and PDF reports from observed runs or Harbor jobs.
---

# Compare harness components

## Identify the comparison

Read supplied studies, traces and manifests first. Ask only for missing choices that affect the experiment. Use English for all questions, plans, decisions, generated reports and follow-up recommendations, even when the request is in another language. Preserve source evidence and product identifiers. For an open request, offer these options together.

- **Harnesses** — “Which harnesses and versions should we compare, for example Codex and Pi?”
- **Plugin** — “Which plugin should we switch off and on, and on which harness?”
- **Another component** — “Which component, baseline version and specific change should we evaluate?”

Identify the task population, an observable definition of success, regressions to prevent, shared model, resource limits and whether to analyze existing evidence or collect new runs. If these are unavailable, build a draft plan and list the gaps. Never represent a synthetic example as a benchmark. A comparison request alone does not identify a winner.

## Run the evaluation

1. Follow the [evaluation and evolution method](references/method.md). Inspect development traces, define a failure mode, specify one change and calibrate the evaluator. Write down acceptance limits before looking at outcomes.
2. Start with the [harness](assets/examples/harness.json) or [plugin](assets/examples/plugin.json) plan. Replace the illustrative identities, cases, hashes, controls and gates. Use the [input contract and commands](references/protocol.md) to freeze the plan. For governed Harbor studies use [the organizer](../harbor-organize-evaluations/SKILL.md) for split isolation, sealing, evidence and release.
3. Run the same cases under both conditions with the same attempt budget. Verify actual configuration and collect independent outcome and component checks. Preserve failures. Use the [Harbor import guide](references/harbor-import.md) for native jobs or the JSONL contract for another executor.
4. Produce `report.md` and `report.pdf` together from the same aggregate. Inspect both, including visual PDF rendering. Lead with the decision and one plain sentence explaining it. Show the primary rates with ±1 SD whiskers, the observed range overlap and the paired confidence interval for the change. Keep the chart beside the Markdown file. Put the breakdown, scope, statistical method, limits and one next action below the main result. Use the exact test for decisions. Treat overlap as descriptive. Keep technical identifiers, raw logs and audit metadata out of the brief. Avoid decorative panels and repeated summaries. Keep raw records private. If pairs or controls are missing, report the coverage gap and withhold a verdict.
5. To evolve a component, trace a development failure to one mechanism. Modify a copy, run its own tests, record a [change](assets/examples/change.json) and use `iterate`. Stop at the predeclared budget, freeze one candidate, then evaluate it on fresh private families. A failed private check ends that study. Never automatically deploy a candidate.

## Try the report without a model

Run these commands from this skill directory. Use a fresh output path for each command. The examples use synthetic observations. Neither command calls Codex, Pi or a model provider.

~~~sh
uv run scripts/compare_components.py demo harness --out demo-harness
uv run scripts/compare_components.py demo plugin --out demo-plugin
python scripts/compare_components.py iterate demo-plugin/schedule.json demo-plugin/results.jsonl assets/examples/change.json --out next.json
~~~

The third command schedules 72 fresh attempts against the same disabled baseline. It runs no model. To isolate the incremental effect of a revision, use the previous enabled version as A in a new study.

Use Python 3.11+ with ReportLab 4 or 5 already installed as an alternative to `uv run`. The [bundled palette](assets/palettes/colorsets.json) supplies colorset1. The A/B labels and numbers remain readable in plain Markdown readers that strip HTML styling.
