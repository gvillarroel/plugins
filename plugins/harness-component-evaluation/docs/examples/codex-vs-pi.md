# Codex vs. Pi

*Synthetic example*

## Tasks passed on every attempt

![Codex, 7 of 12, 58.3% ± 14.2 pp. Pi, 8 of 12, 66.7% ± 13.6 pp](codex-vs-pi.svg)

**<span style="color:#9e1b32">+8.3 percentage points</span>** (Pi minus Codex). 95% confidence interval from -24.4 to +39.7 pp.

The ±1 SD ranges overlap from 53.1% to 72.6%.

## Task outcomes

| Task group | Tasks | Both passed | Codex only | Pi only | Neither passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| All tasks | 12 | 6 | 1 | 2 | 3 |
| File editing | 4 | 2 | 1 | 0 | 1 |
| Tool use | 4 | 2 | 0 | 1 | 1 |
| Evidence lookup | 4 | 2 | 0 | 1 | 1 |

## Failures across 36 paired attempts

| Outcome or check | Both failed | Codex only | Pi only | Neither failed |
| --- | ---: | ---: | ---: | ---: |
| Task completion | 8 | 6 | 3 | 19 |
| Correct tool and arguments | 6 | 4 | 2 | 24 |
| Evidence-backed answer | 3 | 2 | 1 | 30 |
| Critical failure | 0 | 0 | 0 | 36 |

## Consistency and resource use

| Measure | Codex | Pi | Difference |
| --- | ---: | ---: | ---: |
| Tasks with mixed results | 1 | 1 | 0 |
| Tasks never passed | 4 | 3 | -1 |
| Successful attempts | 61.1% | 69.4% | +8.3 pp |
| Mean cost per attempt (USD) | 0.01665 | 0.01865 | +0.00200 |
| 95th-percentile latency | 10.2 s | 9.2 s | -1.0 s |
| Mean tokens per attempt | 1,315.0 | 1,395.0 | +80.0 |

## Evaluation details

Development set of 12 tasks across 12 families, with 3 attempts per task per configuration. Both used demo-model-v1.

On the regression suite, Codex passed 3 of 3 tasks on every attempt and Pi passed 2 of 3.

Whiskers show one bootstrap standard deviation of each rate. The paired score interval is approximate. Exact McNemar test, p = 1.000 (threshold 0.05).

pp = percentage points. Differences use unrounded values.
