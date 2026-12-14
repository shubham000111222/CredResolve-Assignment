# Benchmark

_Python 3.11.2 · 2 vCPU · provider: offline-mock_

Offline mock: model latency is excluded, so these numbers measure the orchestration/tool/guardrail/DB overhead Aria adds. Not a live-model benchmark.

| Measurement | Result |
|---|---|
| End-to-end turn latency, p50 | 37.67 ms |
| End-to-end turn latency, p95 | 51.54 ms |
| End-to-end turn latency, mean | 79.39 ms |
| Concurrent throughput (8 workers) | 24.12 turns/s |
| Concurrent p95 | 424.92 ms |
| Concurrent errors | 0 |
| Retrieval p50 / p95 | 7.55 / 8.64 ms |
| Daily report generation | 38.1 ms |

Reproduce with `python -m benchmarks.run_benchmark`.