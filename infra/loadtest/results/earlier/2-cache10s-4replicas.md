# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 17.0 | 120.0 | 2.0 | 3.0 | 117.0 |
| per-chunk delay (ms) | 0.0 | 7.6 | -0.4 | -0.0 | 7.6 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 30980 | 0 | 0 | 0 |
| long | 124 | 0 | 12 | 0 |
| greedy | 930 | 0 | 0 | 29330 |
| direct | 591 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 119.0 / 7.5; e2 122.0 / 7.7.
Fairness over 100 normal teams: lowest share of attempts served 1.0000, 0 quota refusals in 0 teams; per-team p95 first-event overhead 71.8-197.1 ms.
count_tokens through the gateway: p50 18.0 ms, p95 95.0 ms.
Thresholds: FAILED.
