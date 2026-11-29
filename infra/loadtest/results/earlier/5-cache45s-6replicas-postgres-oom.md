# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 10.0 | 29.0 | 2.0 | 3.0 | 26.0 |
| per-chunk delay (ms) | -0.2 | 1.3 | -0.4 | -0.0 | 1.3 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 31028 | 63 | 0 | 0 |
| long | 95 | 0 | 0 | 0 |
| greedy | 940 | 0 | 0 | 29843 |
| direct | 590 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 28.0 / 1.3; e2 30.8 / 1.3.
Fairness over 100 normal teams: lowest share of attempts served 0.9902, 0 quota refusals in 0 teams; per-team p95 first-event overhead 20.6-70.2 ms.
count_tokens through the gateway: p50 10.4 ms, p95 25.7 ms.
Thresholds: FAILED.
