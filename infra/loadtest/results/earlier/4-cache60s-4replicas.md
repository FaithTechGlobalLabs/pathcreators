# Gateway load test summary (E14.S2)

2 events x 50 teams, 600 builders; 1200 of 1200 builder loops (scale 1), 12 long, 40 greedy, 20 direct; ramp 1m, steady 5m.

| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |
| --- | --- | --- | --- | --- | --- |
| time to first event, minus prefill (ms) | 13.0 | 80.0 | 2.0 | 3.0 | 77.0 |
| per-chunk delay (ms) | -0.0 | 6.4 | -0.4 | -0.0 | 6.4 |

| streams | ok | dropped | retryable error | quota 429 |
| --- | --- | --- | --- | --- |
| normal | 30818 | 0 | 0 | 0 |
| long | 126 | 0 | 12 | 0 |
| greedy | 935 | 0 | 0 | 29501 |
| direct | 583 | 0 | 0 | 0 |

Per event, p95 first-event overhead / chunk delay (ms): e1 78.0 / 6.3; e2 81.8 / 6.5.
Fairness over 100 normal teams: lowest share of attempts served 1.0000, 0 quota refusals in 0 teams; per-team p95 first-event overhead 44.7-139.5 ms.
count_tokens through the gateway: p50 13.6 ms, p95 57.4 ms.
Thresholds: all passed.
