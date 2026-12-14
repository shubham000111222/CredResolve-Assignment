# Benchmark

_Python 3.11.2 · 2 vCPU · provider: offline-mock_

Offline mock: model latency is excluded, so these numbers measure the orchestration/tool/guardrail/DB overhead Aria adds. Not a live-model benchmark.

| Measurement | Result |
|---|---|
| End-to-end turn latency, p50 | 46.14 ms |
| End-to-end turn latency, p95 | 152.9 ms |
| End-to-end turn latency, mean | 96.36 ms |
| Concurrent throughput (8 workers) | 19.31 turns/s |
| Concurrent p95 | 630.15 ms |
| Concurrent errors | 0 |
| Retrieval p50 / p95 | 9.83 / 15.76 ms |
| Daily report generation | 41.18 ms |

Reproduce with `python -m benchmarks.run_benchmark`.