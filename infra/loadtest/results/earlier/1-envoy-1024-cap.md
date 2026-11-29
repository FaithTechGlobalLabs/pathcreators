# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 14.0 | 35534.0 | 2.0 | 3.0 | 35531.0 |
| per-chunk delay (ms) | -0.3 | 0.2 | -0.4 | -0.0 | 0.2 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 19817 | 69 | 0 | 0 |
| long | 62 | 0 | 0 | 0 |
| greedy | 820 | 0 | 0 | 3234 |
| direct | 593 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 34476.3 / 0.2; e2 36287.5 / 0.2.
Fairness over 100 normal teams: lowest share of attempts served 0.9774, 0 quota refusals in 0 teams; per-team p95 first-event overhead 21697.0-53169.8 ms.
count_tokens through the gateway: p50 12.4 ms, p95 19561.0 ms.
Thresholds: FAILED.
