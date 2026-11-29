# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 11.0 | 105.0 | 2.0 | 4.0 | 101.0 |
| per-chunk delay (ms) | -0.2 | 7.8 | -0.4 | 0.0 | 7.8 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 30967 | 0 | 0 | 0 |
| long | 95 | 0 | 0 | 0 |
| greedy | 934 | 0 | 0 | 29442 |
| direct | 586 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 103.9 / 7.8; e2 106.0 / 7.8.
Fairness over 100 normal teams: lowest share of attempts served 1.0000, 0 quota refusals in 0 teams; per-team p95 first-event overhead 34.4-273.2 ms.
count_tokens through the gateway: p50 11.3 ms, p95 70.0 ms.
Thresholds: FAILED.
