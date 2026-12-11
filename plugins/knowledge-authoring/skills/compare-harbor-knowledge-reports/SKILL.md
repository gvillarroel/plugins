---
name: compare-harbor-knowledge-reports
description: Compare finalized schema-v1 Harbor reports for knowledge skill studies. Use for privacy-safe aggregate JSON, Markdown and SVG when the study requires validated trial accounting and native comparability codes. For dataset design or general evaluation, use the Harbor plugin.
---

# Compare Harbor knowledge reports

Collect the finalized `final-report.json` files for the study. Wait until the
study's declared release before reading sealed validation and holdout results.
Use the strict local consolidator from this skill directory.

~~~sh
python scripts/consolidate_harbor_reports.py report-a/final-report.json report-b/final-report.json --output-dir comparison
~~~

Use the output directory requested by the user or a new comparison directory.
The consolidator verifies native trial outcomes, metric totals and comparability
codes before writing `comparison-report.json`, `comparison-report.md`,
`quality-comparison.svg`, `resource-comparison.svg` and `efficiency-frontier.svg`.
It records the input hashes and omits task-level evidence and untrusted warning
text. Incomplete accounting stays visible and is excluded from the affected
efficiency calculations. Treat cross-run differences as descriptive unless the
study controls the underlying conditions.
