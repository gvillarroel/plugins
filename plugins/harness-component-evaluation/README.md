# Harness Component Evaluation

Start with [Compare Harness Components](skills/compare-harness-components/SKILL.md) to compare two harnesses or isolate one change. The plugin asks for the missing comparison, tasks, acceptance criteria and budget. It produces concise English reports in Markdown and one-page PDF using colorset1. Each brief opens with a recommendation and its reason, then shows the overall result, the breakdown and the evaluation details. Audit records stay in JSON.

| Request | Study |
| --- | --- |
| “Compare Codex and Pi with the same model, tasks and budget.” | Compare the two versioned harnesses. Preserve the same external tools and evaluator. |
| “What does this plugin add to Codex? Test it disabled and enabled.” | Use clean profiles and verify actual loading. Include requests where the plugin should stay idle. |
| “Improve the router while preserving the tasks it already solves.” | Diagnose one failure, modify a copy and test a frozen candidate on unseen families. |

Read the [method](skills/compare-harness-components/references/method.md), [commands and input contract](skills/compare-harness-components/references/protocol.md) and [native Harbor import](skills/compare-harness-components/references/harbor-import.md). From this plugin directory, try both examples offline with Python 3.11+ and ReportLab installed.

~~~sh
python skills/compare-harness-components/scripts/compare_components.py demo harness --out demo-harness
python skills/compare-harness-components/scripts/compare_components.py demo plugin --out demo-plugin
~~~

Each example writes `report.md` with `reliability.svg`, a self-contained `report.pdf`, `summary.json` and reproducible synthetic inputs. The chart shows ±1 bootstrap SD of each rate. The paired confidence interval uses the plan’s confidence level (95% in the examples). These examples demonstrate the decision rule. They measure no live product performance.

### Synthetic sample reports

| Comparison | Markdown | One-page PDF |
| --- | --- | --- |
| Codex vs Pi | [Read](docs/examples/codex-vs-pi.md) | [View](docs/examples/codex-vs-pi.pdf) |
| Plugin disabled vs enabled | [Read](docs/examples/plugin-off-vs-on.md) | [View](docs/examples/plugin-off-vs-on.pdf) |

## Migration from Harbor

Install `harness-component-evaluation@gvillarroel-plugins` in place of `harbor@gvillarroel-plugins`, or point Pi to `./plugins/harness-component-evaluation`. Update old package-qualified invocations and local paths. Existing `harbor-*` skills, job formats, the Harbor CLI and the Python package retain their names. Keep historical studies and their evidence intact.

## Native Harbor workflows

Use the [study organizer](skills/harbor-organize-evaluations/SKILL.md) to seal the protocol, the [dataset author](skills/harbor-author-evaluation-datasets/SKILL.md) to plan coverage and the [native reporter](skills/harbor-run-results/SKILL.md) to inspect each job. Preserve the strict comparison rules of each method. Use the new workflow to evaluate a change of harness or component.
