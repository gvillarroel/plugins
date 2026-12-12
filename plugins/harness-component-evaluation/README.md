# Harness Component Evaluation

Start with [Compare Harness Components](skills/compare-harness-components/SKILL.md) to compare two harnesses or isolate one change. The plugin asks for the missing comparison, tasks, acceptance criteria and budget. Its English Markdown and PDF reports use colorset1. Read the overall rates first, then compare tasks passed by both configurations, only one or neither. The next table counts failures on matched attempts. Resource use, sample size and statistical details follow. The reports contain no recommendations or rankings.

| Request | Study |
| --- | --- |
| “Compare Codex and Pi with the same model, tasks and budget.” | Compare the two versioned harnesses. Preserve the same external tools and evaluator. |
| “What does this plugin add to Codex? Test it disabled and enabled.” | Use clean profiles and verify actual loading. Include requests where the plugin should stay idle. |
| “Improve the router while preserving the tasks it already solves.” | Diagnose one failure, modify a copy and test a frozen candidate on unseen families. |

Read the [method](skills/compare-harness-components/references/method.md), [commands and input contract](skills/compare-harness-components/references/protocol.md) and [native Harbor import](skills/compare-harness-components/references/harbor-import.md). From this plugin directory, run the following comparisons offline with Python 3.11+ and ReportLab installed.

~~~sh
python skills/compare-harness-components/scripts/compare_components.py demo harness --out demo-harness
python skills/compare-harness-components/scripts/compare_components.py demo plugin --out demo-plugin
python skills/compare-harness-components/scripts/evolution.py demo --out demo-evolution
python skills/compare-harness-components/scripts/example_normalizers.py --out local-test
~~~

Keep `report.md` beside `reliability.svg`. The PDF embeds the same chart. Whiskers show ±1 bootstrap SD of each rate. The paired confidence level follows the plan (95% in these examples). Schedules, raw observations, case details and audit JSON stay private.

### Example reports

| Comparison | Evidence | Markdown | PDF |
| --- | --- | --- | --- |
| Codex vs Pi | Synthetic | [Read](docs/examples/codex-vs-pi.md) | [View](docs/examples/codex-vs-pi.pdf) |
| Plugin disabled vs enabled | Synthetic | [Read](docs/examples/plugin-off-vs-on.md) | [View](docs/examples/plugin-off-vs-on.pdf) |
| Two plugin revisions | Synthetic | [Read](docs/examples/plugin-evolution.md) | [View](docs/examples/plugin-evolution.pdf) |
| Two text normalizers | 20 local calls | [Read](docs/examples/normalizers.md) | [View](docs/examples/normalizers.pdf) |

The [local example](skills/compare-harness-components/references/local-example.md) measures real Python functions on fixed fixtures. Its timings vary across runs. The other examples illustrate the methodology without running Codex, Pi or a live plugin.

### From evidence to an iteration

1. Freeze the two versions, outcome definition, task categories, comparison budget and independent validation families. Preserve the scheduled attempt identifiers.
2. [Check coverage](skills/compare-harness-components/references/coverage.md) and resolve missing observations. A measured failure counts as evidence.
3. Inspect the private development cases for partial success, repeated failures and missed checks. Test a single proposed change on a copy.
4. [Compare linked rounds](skills/compare-harness-components/references/evolution.md) and record what changed on the fixed baseline as well as the candidate. The example retains 10 tasks, gains one and loses one with 11 of 12 passes in each round. Validate a frozen version on unseen families separately.

## Migration from Harbor

Install `harness-component-evaluation@gvillarroel-plugins` in place of `harbor@gvillarroel-plugins`, or point Pi to `./plugins/harness-component-evaluation`. Update old package-qualified invocations and local paths. Existing `harbor-*` skills, job formats, the Harbor CLI and the Python package retain their names. Keep historical studies and their evidence intact.

## Native Harbor workflows

Use the [study organizer](skills/harbor-organize-evaluations/SKILL.md) to seal the protocol, the [dataset author](skills/harbor-author-evaluation-datasets/SKILL.md) to plan coverage and the [native reporter](skills/harbor-run-results/SKILL.md) to inspect each job. Preserve the strict comparison rules of each method. Use the new workflow to evaluate a change of harness or component.
