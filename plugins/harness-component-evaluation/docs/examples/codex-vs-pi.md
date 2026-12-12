# Codex vs. Pi

*Synthetic example*

**<span style="color:#9e1b32">Keep Codex</span>**

Pi passed more tasks consistently but failed a required regression test.

## Tasks passed on every attempt

![Codex, 7 of 12, 58.3% ± 14.2 pp. Pi, 8 of 12, 66.7% ± 13.6 pp](codex-vs-pi.svg)

The ±1 SD ranges overlap from 53.1% to 72.6%.

**+8.3 percentage points**. The 95% confidence interval spans -24.4 to +39.7 pp.

2 improved, 1 regressed, and 9 stayed the same.

## Performance breakdown

| Measure | Codex | Pi | Change |
| --- | ---: | ---: | ---: |
| Tasks passed at least once | 66.7% | 75.0% | +8.3 pp |
| Successful attempts | 61.1% | 69.4% | +8.3 pp |
| Attempts with critical failures | 0 | 0 | 0 |
| Correct tool and arguments | 72.2% | 77.8% | +5.6 pp |
| Evidence-backed answer | 86.1% | 88.9% | +2.8 pp |
| Mean cost per attempt (USD) | 0.01665 | 0.01865 | +0.00200 |
| 95th-percentile latency | 10.2 s | 9.2 s | -1.0 s |
| Mean tokens per attempt | 1,315.0 | 1,395.0 | +80.0 |

pp = percentage points. Changes use unrounded values.

## Evaluation details

Development set of 12 tasks across 12 families, with 3 attempts per task per configuration. Both used demo-model-v1.

Whiskers show one bootstrap standard deviation of each rate. The paired score interval is approximate. Exact McNemar test, p = 1.000 (threshold 0.05).

The candidate failed 1 required regression test. No previously reliable task may regress.

**Next step**  Run both configurations on real tasks before making a decision.
