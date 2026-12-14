# Benchmark

_Python 3.11.2 · 2 vCPU · provider: offline-mock_

Offline mock: model latency is excluded, so these numbers measure the orchestration/tool/guardrail/DB overhead Aria adds. Not a live-model benchmark.

| Measurement | Result |
|---|---|
| End-to-end turn latency, p50 | 36.5 ms |
| End-to-end turn latency, p95 | 50.21 ms |
| End-to-end turn latency, mean | 68.23 ms |
| Concurrent throughput (8 workers) | 24.16 turns/s |
| Concurrent p95 | 550.64 ms |
| Concurrent errors | 0 |
| Retrieval p50 / p95 | 5.37 / 5.93 ms |
| Daily report generation | 95.05 ms |

Reproduce with `python -m benchmarks.run_benchmark`.