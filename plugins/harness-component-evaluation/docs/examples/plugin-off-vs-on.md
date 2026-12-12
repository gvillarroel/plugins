# Plugin off vs. Plugin on

*Synthetic example*

**<span style="color:#9e1b32">Proceed to validation</span>**

Reliability improved with no previously reliable tasks lost.

## Tasks passed on every attempt

![Plugin off, 5 of 12, 41.7% ± 14.2 pp. Plugin on, 11 of 12, 91.7% ± 8.0 pp](plugin-off-vs-on.svg)

The ±1 SD ranges do not overlap.

**+50.0 percentage points**. The 95% confidence interval spans +13.6 to +74.6 pp.

6 improved, 0 regressed, and 6 stayed the same.

## Performance breakdown

| Measure | Plugin off | Plugin on | Change |
| --- | ---: | ---: | ---: |
| Tasks passed at least once | 50.0% | 100.0% | +50.0 pp |
| Successful attempts | 44.4% | 94.4% | +50.0 pp |
| Attempts with critical failures | 0 | 0 | 0 |
| Correct tool and arguments | 61.1% | 94.4% | +33.3 pp |
| Evidence-backed answer | 80.6% | 97.2% | +16.7 pp |
| Mean cost per attempt (USD) | 0.01665 | 0.01865 | +0.00200 |
| 95th-percentile latency | 10.2 s | 9.2 s | -1.0 s |
| Mean tokens per attempt | 1,315.0 | 1,395.0 | +80.0 |

pp = percentage points. Changes use unrounded values.

## Evaluation details

Development set of 12 tasks across 12 families, with 3 attempts per task per configuration. Both used demo-model-v1.

Whiskers show one bootstrap standard deviation of each rate. The paired score interval is approximate. Exact McNemar test, p = 0.031 (threshold 0.05).

**Next step**  Run both configurations on real tasks before making a decision.
