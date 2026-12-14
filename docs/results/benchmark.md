# Benchmark

_Python 3.11.2 · 2 vCPU · provider: offline-mock_

Offline mock: model latency is excluded, so these numbers measure the orchestration/tool/guardrail/DB overhead Aria adds. Not a live-model benchmark.

| Measurement | Result |
|---|---|
| End-to-end turn latency, p50 | 53.84 ms |
| End-to-end turn latency, p95 | 144.93 ms |
| End-to-end turn latency, mean | 117.22 ms |
| Concurrent throughput (8 workers) | 15.56 turns/s |
| Concurrent p95 | 815.78 ms |
| Concurrent errors | 0 |
| Retrieval p50 / p95 | 11.71 / 16.58 ms |
| Daily report generation | 62.17 ms |

Reproduce with `python -m benchmarks.run_benchmark`.