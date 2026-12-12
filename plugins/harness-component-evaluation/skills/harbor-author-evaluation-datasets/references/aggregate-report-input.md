# Aggregate report input

Use the consolidator for completed native `final-report.json` files, or for clearly labeled synthetic offline fixtures when explicitly requested. Do not run Harbor jobs to create an offline comparison.

Honor the requested input filename and output directory exactly:

```sh
uv run --script <skill-root>/scripts/consolidate_harbor_reports.py final-report.json --output-dir comparison
```

Read and write JSON, Markdown and SVG with UTF-8. The script emits exactly `comparison-report.json`, `comparison-report.md`, `quality-comparison.svg`, `resource-comparison.svg` and `efficiency-frontier.svg` beneath the specified directory. Keep helper scripts and generated artifacts outside the copied skill.

The smallest useful complete native job has this shape. This is synthetic data, not evaluation evidence:

```json
{
  "schemaVersion": 1,
  "source": "harbor",
  "title": "Synthetic offline report",
  "generatedAt": "2026-10-03T12:00:00+00:00",
  "comparison": {"enabled": true, "fairnessBasis": "same synthetic contract", "warning": null},
  "jobs": [{
    "jobId": "baseline-job",
    "label": "baseline",
    "complete": true,
    "startedAt": "2026-10-03T11:00:00+00:00",
    "finishedAt": "2026-10-03T11:01:00+00:00",
    "summary": {
      "requestedTrials": 2, "completedTrials": 2,
      "passedTrials": 1, "verifierFailedTrials": 1, "erroredTrials": 0,
      "passRate": 0.5,
      "reward": {"count": 2, "total": 1.0, "average": 0.5},
      "totalTokens": {"count": 2, "total": 360, "average": 180},
      "agentLatencyMs": {"count": 2, "total": 3000, "average": 1500},
      "costUsd": {"count": 2, "total": 0.30, "average": 0.15}
    },
    "trials": [
      {"tokens": {"input": 100, "cachedInput": 40, "output": 20, "total": 120}},
      {"tokens": {"input": 200, "cachedInput": 50, "output": 40, "total": 240}}
    ]
  }]
}
```

For another synthetic job, add a new job object with a unique `jobId` and `label`, and make its counts, metrics and trial values consistent. Keep task names, prompts, answers and private paths out of the fixture.

For every trial, **total tokens equal input plus output**. Cached input is a subset of input: never add it again or subtract it from input when calculating total. Optional reasoning is reported separately because provider accounting can overlap output. In the example, input sums to 300, cache to 90 and output to 60; total is 360. The summary's observed total and average must agree with its trial counts. Incomplete coverage remains incomplete and does not produce efficiency deltas.

## Reading the aggregate

Native inputs still use schema version 1. The consolidated JSON now uses version 2. Each metric in `deltas` contains `absolute` and `percent` differences computed as candidate minus baseline. Read those values directly. The previous `direction` and `signedImprovement` fields are omitted to avoid encoding preferences. `matchedTasks` contains counts only where the job identities, trial coverage and source support pairing. The outcome table keeps errors separate. Individual task records stay in private native reports.

The charts use colorset1 for ordinary comparisons. Resource charts keep its red and gray marks. If the number of runs exceeds the number of distinct usable solids, only the per-run quality and frontier charts switch to colorset2. Solid marks stay opaque and borderless. The [bundled palette](../assets/palettes/colorsets.json) reserves white, the stage background and the bar track for readability.
