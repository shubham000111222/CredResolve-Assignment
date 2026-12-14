"""Latency and throughput benchmark.

Measures the real pipeline (router -> tools -> guardrails -> analysis post-processing)
against a throwaway database. On the offline mock the model is a local Python object, so
these numbers are a *lower bound*: they measure everything Aria adds around a model call,
which is what we control. Live-provider latency is recorded separately when a key exists.

    python -m benchmarks.run_benchmark
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import tempfile
import threading
import time
from pathlib import Path

RESULTS = Path("docs/results")

MESSAGES = [
    "How much does the Rizta S cost?",
    "What's the real range in city traffic?",
    "Can I charge it in my apartment?",
    "What EMI would I pay for the 450X?",
    "How does it compare with the Ola S1 Pro?",
    "Can I book a test ride tomorrow at 11?",
]


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))], 2)


def _setup_db() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="aria-bench-")) / "bench.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    from app.db.session import create_all, reset_engine
    from app.rag.indexer import reindex
    from app.settings import get_settings

    get_settings.cache_clear()
    reset_engine()
    create_all()
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        reindex(db)


def _make_lead(name: str):
    from app.db.models import Lead
    from app.db.session import SessionLocal

    db = SessionLocal()
    lead = Lead(
        name=name,
        phone_e164=f"+91980000{abs(hash(name)) % 10000:04d}",
        email=f"{name.lower().replace(' ', '.')}@example.com",
        city="Bengaluru",
        source="website",
        consent_whatsapp=True,
        consent_email=True,
        status="engaged",
        stage="qualified",
        consent_source="benchmark",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return db, lead


def sequential_latency(turns: int = 30) -> dict:
    from app.agent.orchestrator import SalesAgent
    from app.postprocess import process_turn

    agent = SalesAgent(post_process=process_turn)
    latencies: list[float] = []
    db, lead = _make_lead("Bench Sequential")
    try:
        for index in range(turns):
            message = MESSAGES[index % len(MESSAGES)]
            started = time.perf_counter()
            agent.handle_message(db, lead, message, channel="web_chat")
            latencies.append((time.perf_counter() - started) * 1000)
            db.refresh(lead)
    finally:
        db.close()
    return {
        "turns": turns,
        "mean_ms": round(statistics.fmean(latencies), 2),
        "p50_ms": _pct(latencies, 0.5),
        "p95_ms": _pct(latencies, 0.95),
        "max_ms": round(max(latencies), 2),
    }


def concurrent_throughput(workers: int = 8, turns_each: int = 4) -> dict:
    from app.agent.orchestrator import SalesAgent
    from app.postprocess import process_turn

    errors: list[str] = []
    latencies: list[float] = []
    lock = threading.Lock()
    started = time.perf_counter()

    def worker(index: int) -> None:
        db, lead = _make_lead(f"Bench Worker {index}")
        agent = SalesAgent(post_process=process_turn)
        try:
            for turn in range(turns_each):
                message = MESSAGES[(index + turn) % len(MESSAGES)]
                turn_started = time.perf_counter()
                try:
                    agent.handle_message(db, lead, message, channel="web_chat")
                except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
                    with lock:
                        errors.append(f"{type(exc).__name__}: {exc}")
                with lock:
                    latencies.append((time.perf_counter() - turn_started) * 1000)
                db.refresh(lead)
        finally:
            db.close()

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - started
    total_turns = workers * turns_each
    return {
        "workers": workers,
        "turns": total_turns,
        "wall_seconds": round(wall, 2),
        "throughput_turns_per_sec": round(total_turns / wall, 2) if wall else 0,
        "p50_ms": _pct(latencies, 0.5),
        "p95_ms": _pct(latencies, 0.95),
        "errors": errors[:5],
        "error_count": len(errors),
    }


def retrieval_latency(queries: int = 50) -> dict:
    from app.db.session import SessionLocal
    from app.rag.retriever import retrieve

    samples: list[float] = []
    with SessionLocal() as db:
        for index in range(queries):
            query = MESSAGES[index % len(MESSAGES)]
            started = time.perf_counter()
            retrieve(db, query, k=4)
            samples.append((time.perf_counter() - started) * 1000)
    return {"queries": queries, "p50_ms": _pct(samples, 0.5), "p95_ms": _pct(samples, 0.95)}


def report_latency() -> dict:
    from app.db.session import SessionLocal
    from app.reporting.deliver import generate

    with SessionLocal() as db:
        started = time.perf_counter()
        generate(db, use_llm=False)
        elapsed = (time.perf_counter() - started) * 1000
    return {"report_generation_ms": round(elapsed, 2)}


def main() -> int:
    from app.observability import configure_logging
    from app.settings import settings

    configure_logging("ERROR")
    _setup_db()

    results = {
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "provider": "live" if settings().has_real_llm else "offline-mock",
            "note": (
                (
                    "Offline mock: model latency is excluded, so these numbers measure the "
                    "orchestration/tool/guardrail/DB overhead Aria adds. Not a live-model benchmark."
                )
                if not settings().has_real_llm
                else "Live provider configured; model latency is included."
            ),
        },
        "sequential": sequential_latency(),
        "concurrent": concurrent_throughput(),
        "retrieval": retrieval_latency(),
        "report": report_latency(),
    }

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "benchmark.json").write_text(json.dumps(results, indent=2))
    (RESULTS / "benchmark.md").write_text(_markdown(results))
    print(json.dumps(results, indent=2)[:1500])
    print(f"wrote {RESULTS}/benchmark.json and benchmark.md")
    return 0


def _markdown(results: dict) -> str:
    seq = results["sequential"]
    con = results["concurrent"]
    return "\n".join(
        [
            "# Benchmark",
            "",
            f"_Python {results['environment']['python']} · {results['environment']['cpu_count']} vCPU · "
            f"provider: {results['environment']['provider']}_",
            "",
            results["environment"]["note"],
            "",
            "| Measurement | Result |",
            "|---|---|",
            f"| End-to-end turn latency, p50 | {seq['p50_ms']} ms |",
            f"| End-to-end turn latency, p95 | {seq['p95_ms']} ms |",
            f"| End-to-end turn latency, mean | {seq['mean_ms']} ms |",
            f"| Concurrent throughput ({con['workers']} workers) | {con['throughput_turns_per_sec']} turns/s |",
            f"| Concurrent p95 | {con['p95_ms']} ms |",
            f"| Concurrent errors | {con['error_count']} |",
            f"| Retrieval p50 / p95 | {results['retrieval']['p50_ms']} / {results['retrieval']['p95_ms']} ms |",
            f"| Daily report generation | {results['report']['report_generation_ms']} ms |",
            "",
            "Reproduce with `python -m benchmarks.run_benchmark`.",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
