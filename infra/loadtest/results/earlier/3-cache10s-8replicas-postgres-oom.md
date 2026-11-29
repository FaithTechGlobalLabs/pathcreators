# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 4m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 13.0 | 112.0 | 2.0 | 3.0 | 109.0 |
| per-chunk delay (ms) | -0.2 | 5.6 | -0.4 | 0.0 | 5.6 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 25628 | 72 | 0 | 0 |
| long | 290 | 2 | 0 | 0 |
| greedy | 796 | 24 | 0 | 24751 |
| direct | 502 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 110.0 / 5.5; e2 117.0 / 5.8.
Fairness over 100 normal teams: lowest share of attempts served 0.9879, 0 quota refusals in 0 teams; per-team p95 first-event overhead 39.2-259.5 ms.
count_tokens through the gateway: p50 12.6 ms, p95 119.6 ms.
Thresholds: FAILED.
