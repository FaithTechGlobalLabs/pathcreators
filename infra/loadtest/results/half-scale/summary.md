# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 600 of 1200 builder loops (scale 0.5), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 9.0 | 26.0 | 2.0 | 3.0 | 23.0 |
| per-chunk delay (ms) | -0.2 | 0.8 | -0.4 | 0.0 | 0.8 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 15401 | 0 | 0 | 0 |
| long | 119 | 0 | 12 | 0 |
| greedy | 943 | 0 | 0 | 29634 |
| direct | 581 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 24.0 / 0.8; e2 28.0 / 0.9.
Fairness over 100 normal teams: lowest share of attempts served 1.0000, 0 quota refusals in 0 teams; per-team p95 first-event overhead 17.2-86.2 ms.
count_tokens through the gateway: p50 9.9 ms, p95 23.0 ms.
Thresholds: all passed.
