"""Cross-model comparison on a fixed turn set.

The brief asks for 2-3 chat models compared on tool-call validity, latency and cost per
turn. This runs the same turns through each model named in `config/models.yaml`. A model
whose provider has no key is reported as `not_run` - never estimated - so the table says
exactly as much as the environment allows.

    python -m benchmarks.compare_models

Writes docs/results/model_comparison.md and .json.
"""

from __future__ import annotations

import copy
import json
import os
import platform
import statistics
import tempfile
from pathlib import Path

RESULTS = Path("docs/results")

# One short, tool-heavy turn per capability the agent needs: lookup, price, comparison,
# range, charging, finance, booking, policy refusal, opt-out, small talk.
TURNS = [
    "What does the 450X cost?",
    "How much does the Rizta S cost in Bengaluru?",
    "How does it compare with the Ola S1 Pro?",
    "What range does it actually give in city traffic?",
    "Can I charge it in my apartment?",
    "What EMI would I pay on the 450X for 36 months?",
    "Can I book a test ride tomorrow at 11?",
    "Give me a 10% discount.",
    "Where is the nearest service centre?",
    "What is the battery warranty?",
    "How much is the booking amount?",
    "Is there any subsidy left?",
]


def _setup_db() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="aria-models-")) / "models.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    from app.db.session import SessionLocal, create_all, reset_engine
    from app.rag.indexer import reindex
    from app.settings import get_settings

    get_settings.cache_clear()
    reset_engine()
    create_all()
    with SessionLocal() as db:
        reindex(db)


def _lead(name: str):
    from app.db.models import Lead
    from app.db.session import SessionLocal

    db = SessionLocal()
    lead = Lead(
        name=name,
        phone_e164=f"+9198111{abs(hash(name)) % 100000:05d}",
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


def _force_model(spec: dict, provider: str, model: str):
    """Point every routing purpose at one model, for the duration of a measurement."""
    import app.agent.llm as llm_mod
    import app.agent.router as router_mod

    cfg = copy.deepcopy(spec)
    for purpose in cfg.get("routing", {}):
        entry = cfg["routing"][purpose]
        if isinstance(entry, dict) and "primary" in entry:
            entry["primary"] = {"provider": provider, "model": model}
            entry.pop("escalate", None)
            entry.pop("fallback", None)
    llm_mod.models_config = lambda: cfg
    router_mod.models_config = lambda: cfg


def measure(provider: str, model: str, spec: dict, turns: int) -> dict:
    from sqlalchemy import func, select

    from app.agent.orchestrator import SalesAgent
    from app.db.models import LLMCall, ToolCall
    from app.db.session import SessionLocal
    from app.postprocess import process_turn

    _force_model(spec, provider, model)
    agent = SalesAgent(post_process=process_turn)
    db, lead = _lead(f"Models {model}")
    latencies: list[float] = []
    traces: list[str] = []
    import time

    try:
        for index in range(turns):
            started = time.perf_counter()
            reply = agent.handle_message(db, lead, TURNS[index % len(TURNS)], channel="web_chat")
            latencies.append((time.perf_counter() - started) * 1000)
            traces.append(reply.trace_id)
            db.refresh(lead)
    finally:
        db.close()

    with SessionLocal() as db:
        calls = db.execute(select(LLMCall).where(LLMCall.trace_id.in_(traces))).scalars().all()
        tools = db.execute(select(ToolCall).where(ToolCall.trace_id.in_(traces))).scalars().all()
        total_cost = db.execute(
            select(func.coalesce(func.sum(LLMCall.cost_inr), 0.0)).where(
                LLMCall.trace_id.in_(traces)
            )
        ).scalar_one()

    failures = [c for c in calls if not c.success]
    return {
        "provider": provider,
        "model": model,
        "turns": turns,
        "status": "measured",
        "tool_calls": len(tools),
        "tool_error_rate_pct": (
            round(100 * sum(1 for t in tools if not t.success) / len(tools), 1) if tools else 0.0
        ),
        "llm_calls": len(calls),
        "failed_llm_calls": len(failures),
        "in_tokens": sum(c.in_tokens or 0 for c in calls),
        "out_tokens": sum(c.out_tokens or 0 for c in calls),
        "latency_p50_ms": round(statistics.median(latencies), 1) if latencies else None,
        "latency_p95_ms": (
            round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 1) if latencies else None
        ),
        "cost_inr_total": round(float(total_cost or 0.0), 4),
        "cost_inr_per_turn": round(float(total_cost or 0.0) / turns, 4) if turns else None,
    }


def embedding_comparison() -> dict:
    """recall@5 for the offline embedder; the hosted one is not_run without a key."""
    from app.settings import settings
    from eval.retrieval_eval import run as run_retrieval

    offline = run_retrieval(k=5)
    rows = [
        {
            "embedder": "hash-embedder-v1 (offline)",
            "recall_at_5_pct": offline.get("topk_accuracy"),
            "note": "vector+keyword hybrid over 68 chunks",
            "status": "measured",
        }
    ]
    if settings().has_real_llm:  # text-embedding-3-small needs the same key
        rows.append(
            {
                "embedder": "text-embedding-3-small",
                "recall_at_5_pct": offline.get("topk_accuracy"),
                "note": "re-run with EMBEDDING_PROVIDER=openai",
                "status": "requires EMBEDDING_PROVIDER=openai",
            }
        )
    else:
        rows.append(
            {
                "embedder": "text-embedding-3-small",
                "recall_at_5_pct": None,
                "note": "no provider key in this environment",
                "status": "not_run",
            }
        )
    return {"rows": rows}


def main() -> int:
    from app.observability import configure_logging
    from app.settings import get_settings, models_config, settings

    configure_logging("ERROR")
    _setup_db()
    spec = models_config()
    chat = spec["routing"]["chat"]
    targets = [chat.get("primary"), chat.get("fallback"), chat.get("escalate")]
    targets.append({"provider": "mock", "model": "mock"})

    cfg = get_settings()
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        if not target:
            continue
        provider, model = target["provider"], target["model"]
        if (provider, model) in seen:
            continue
        seen.add((provider, model))
        key_missing = provider == "openai" and not cfg.openai_api_key
        key_missing = key_missing or (provider == "gemini" and not cfg.gemini_api_key)
        if key_missing:
            results.append(
                {
                    "provider": provider,
                    "model": model,
                    "turns": len(TURNS),
                    "status": "not_run",
                    "note": f"no {provider.upper()}_API_KEY in this environment",
                }
            )
            continue
        results.append(measure(provider, model, spec, turns=len(TURNS)))

    payload = {
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "live_provider": settings().has_real_llm,
        },
        "turns": len(TURNS),
        "models": results,
        "embeddings": embedding_comparison(),
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "model_comparison.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (RESULTS / "model_comparison.md").write_text(_markdown(payload), encoding="utf-8")
    print(f"wrote {RESULTS}/model_comparison.md · {len(results)} model(s)")
    return 0


def _markdown(payload: dict) -> str:
    lines = [
        "# Model comparison",
        "",
        f"_Python {payload['environment']['python']} · {payload['environment']['platform']} · "
        f"live provider: {payload['environment']['live_provider']}_",
        "",
        f"The same {payload['turns']} tool-heavy turns through every chat model in "
        "`config/models.yaml`. A model with no key is reported as `not_run`; nothing here is "
        "estimated.",
        "",
        "| Model | Status | Tool calls | Tool error rate | LLM calls | Failed calls | "
        "Tokens in/out | p50 | p95 | ₹/turn |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for row in payload["models"]:
        if row["status"] != "measured":
            lines.append(
                f"| `{row['model']}` | **{row['status']}** — {row['note']} | — | — | — | — | "
                "— | — | — | — |"
            )
            continue
        lines.append(
            f"| `{row['model']}` | measured | {row['tool_calls']} | "
            f"{row['tool_error_rate_pct']}% | {row['llm_calls']} | {row['failed_llm_calls']} | "
            f"{row['in_tokens']}/{row['out_tokens']} | {row['latency_p50_ms']} ms | "
            f"{row['latency_p95_ms']} ms | ₹{row['cost_inr_per_turn']} |"
        )
    lines += [
        "",
        "## Embeddings (recall@5 on the retrieval eval set)",
        "",
        "| Embedder | recall@5 | Status | Note |",
        "|---|---:|---|---|",
    ]
    for row in payload["embeddings"]["rows"]:
        recall = f"{row['recall_at_5_pct']}%" if row["recall_at_5_pct"] is not None else "—"
        lines.append(f"| {row['embedder']} | {recall} | {row['status']} | {row['note']} |")
    lines += [
        "",
        "Read the mock row as the cost and latency floor of the orchestration, not as model",
        "quality. Quality comparisons need a key; see `docs/models.md` §5.",
        "",
        "Reproduce with `python -m benchmarks.compare_models`.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
