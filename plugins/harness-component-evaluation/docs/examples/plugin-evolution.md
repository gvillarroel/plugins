# Changes across development rounds

*Synthetic example*

## Tasks passed on every attempt by revision

![Plugin on, 11 of 12, 91.7% ± 8.0 pp. Revised plugin, 11 of 12, 91.7% ± 8.0 pp](plugin-evolution.svg)

**<span style="color:#9e1b32">0.0 percentage points</span>** (round 2 minus round 1). 95% confidence interval from -29.9 to +29.9 pp.

The ±1 SD ranges overlap from 83.7% to 99.6%.

## Task transitions

| Configuration | Tasks | Both rounds | Round 1 only | Round 2 only | Neither round |
| --- | ---: | ---: | ---: | ---: | ---: |
| Candidate | 12 | 10 | 1 | 1 | 0 |
| Fixed baseline | 12 | 5 | 0 | 0 | 7 |

## Candidate transitions by task group

| Task group | Tasks | Both rounds | Round 1 only | Round 2 only | Neither round |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct queries | 4 | 3 | 1 | 0 | 0 |
| No plugin needed | 4 | 4 | 0 | 0 | 0 |
| Missing filters | 4 | 3 | 0 | 1 | 0 |

## Task consistency and failures

| Measure | Candidate R1 | Candidate R2 | Baseline R1 | Baseline R2 |
| --- | ---: | ---: | ---: | ---: |
| Tasks with mixed results | 1 | 1 | 1 | 1 |
| Tasks never passed | 0 | 0 | 6 | 6 |
| Failed attempts | 2 | 1 | 20 | 20 |
| Correct tool and arguments (misses) | 2 | 1 | 14 | 14 |
| Evidence-backed answer (misses) | 1 | 0 | 7 | 7 |
| Critical failures | 0 | 0 | 0 | 0 |

## Evaluation details

The fixed baseline, Plugin off, passed every attempt on 5 of 12 tasks in round 1 (R1) and 5 of 12 in round 2 (R2).

Each round used the same 12 tasks with 3 attempts per task (36 per configuration). The changes describe repeated development runs. They do not isolate the effect of the revision.

Whiskers show one bootstrap SD. The approximate paired score interval reflects task sampling only. Changes are in percentage points (pp).
