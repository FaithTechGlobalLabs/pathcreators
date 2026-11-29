# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 14.0 | 133.0 | 2.0 | 3.0 | 130.0 |
| per-chunk delay (ms) | -0.0 | 15.2 | -0.4 | -0.0 | 15.2 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 30974 | 0 | 0 | 0 |
| long | 133 | 0 | 12 | 0 |
| greedy | 928 | 0 | 0 | 29128 |
| direct | 577 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 133.0 / 14.7; e2 134.0 / 15.7.
Fairness over 100 normal teams: lowest share of attempts served 1.0000, 0 quota refusals in 0 teams; per-team p95 first-event overhead 59.8-254.0 ms.
count_tokens through the gateway: p50 14.4 ms, p95 101.7 ms.
Thresholds: FAILED.
