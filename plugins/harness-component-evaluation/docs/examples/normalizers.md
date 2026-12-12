# Trim edges vs. Collapse spaces

## Tasks passed on every attempt

![Trim edges, 5 of 10, 50.0% ± 15.8 pp. Collapse spaces, 7 of 10, 70.0% ± 14.5 pp](normalizers.svg)

**<span style="color:#9e1b32">+20.0 percentage points</span>** (Collapse spaces minus Trim edges). 95% confidence interval from -21.7 to +55.1 pp.

The ±1 SD ranges overlap from 55.5% to 65.8%.

## Task outcomes

| Task group | Tasks | Both passed | Trim edges only | Collapse spaces only | Neither passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| All tasks | 10 | 4 | 1 | 3 | 2 |
| Margins | 3 | 3 | 0 | 0 | 0 |
| Word spacing | 3 | 0 | 0 | 3 | 0 |
| Line structure | 2 | 0 | 1 | 0 | 1 |
| Punctuation | 2 | 1 | 0 | 0 | 1 |

## Failures across 10 paired attempts

| Outcome or check | Both failed | Trim edges only | Collapse spaces only | Neither failed |
| --- | ---: | ---: | ---: | ---: |
| Task completion | 2 | 3 | 1 | 4 |
| Word spacing | 0 | 3 | 0 | 7 |
| Line breaks | 1 | 0 | 1 | 8 |
| Punctuation spacing | 1 | 0 | 0 | 9 |
| Critical failure | 0 | 0 | 0 | 10 |

## Resource use

| Measure | Trim edges | Collapse spaces | Difference |
| --- | ---: | ---: | ---: |
| 95th-percentile latency | 0.9 µs | 4.8 µs | +3.9 µs |

## Evaluation details

Development set of 10 tasks across 10 families, with 1 attempt per task per configuration. No model was used.

On the regression suite, Trim edges passed 5 of 5 tasks on every attempt and Collapse spaces passed 4 of 5.

Whiskers show one bootstrap standard deviation of each rate. The paired score interval is approximate. Exact McNemar test, p = 0.625 (threshold 0.05).

pp = percentage points. Differences use unrounded values. Neither configuration recorded cost and tokens.
