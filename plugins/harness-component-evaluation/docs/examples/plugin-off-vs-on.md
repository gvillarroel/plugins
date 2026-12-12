# Plugin off vs. Plugin on

*Synthetic example*

## Tasks passed on every attempt

![Plugin off, 5 of 12, 41.7% ± 14.2 pp. Plugin on, 11 of 12, 91.7% ± 8.0 pp](plugin-off-vs-on.svg)

**<span style="color:#9e1b32">+50.0 percentage points</span>** (Plugin on minus Plugin off). 95% confidence interval from +13.6 to +74.6 pp.

The ±1 SD ranges do not overlap.

## Task outcomes

| Task group | Tasks | Both passed | Plugin off only | Plugin on only | Neither passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| All tasks | 12 | 5 | 0 | 6 | 1 |
| Direct queries | 4 | 2 | 0 | 2 | 0 |
| No plugin needed | 4 | 2 | 0 | 2 | 0 |
| Missing filters | 4 | 1 | 0 | 2 | 1 |

## Failures across 36 paired attempts

| Outcome or check | Both failed | Plugin off only | Plugin on only | Neither failed |
| --- | ---: | ---: | ---: | ---: |
| Task completion | 2 | 18 | 0 | 16 |
| Correct tool and arguments | 2 | 12 | 0 | 22 |
| Evidence-backed answer | 1 | 6 | 0 | 29 |
| Critical failure | 0 | 0 | 0 | 36 |

## Consistency and resource use

| Measure | Plugin off | Plugin on | Difference |
| --- | ---: | ---: | ---: |
| Tasks with mixed results | 1 | 1 | 0 |
| Tasks never passed | 6 | 0 | -6 |
| Successful attempts | 44.4% | 94.4% | +50.0 pp |
| Mean cost per attempt (USD) | 0.01665 | 0.01865 | +0.00200 |
| 95th-percentile latency | 10.2 s | 9.2 s | -1.0 s |
| Mean tokens per attempt | 1,315.0 | 1,395.0 | +80.0 |

## Evaluation details

Development set of 12 tasks across 12 families, with 3 attempts per task per configuration. Both used demo-model-v1.

On the regression suite, Plugin off passed 3 of 3 tasks on every attempt and Plugin on passed 3 of 3.

Whiskers show one bootstrap standard deviation of each rate. The paired score interval is approximate. Exact McNemar test, p = 0.031 (threshold 0.05).

pp = percentage points. Differences use unrounded values.
