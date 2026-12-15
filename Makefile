NODE_MODULES ?= node_modules

.PHONY: screenshots dashboard demo-transcript help install up down logs seed index test lint fmt cov coverage ci eval eval-smoke e2e benchmark report economics demo demo-all demo-data demo-talk api-docs migrate clean

PY := .venv/bin/python
PIP := .venv/bin/pip
UVICORN := .venv/bin/uvicorn

help:
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

## --- setup ---------------------------------------------------------------
install: ## Create venv + install deps
	python3 -m venv .venv && $(PIP) install -q -U pip && $(PIP) install -q -e ".[dev]"
	cp -n .env.example .env || true

migrate: ## Apply Alembic migrations
	.venv/bin/alembic upgrade head

up: ## Run API (and Streamlit dashboard in a second shell with `make dashboard`)
	.venv/bin/alembic upgrade head && $(UVICORN) app.main:app --host 0.0.0.0 --port 8000 --reload

dashboard: ## Run the Streamlit dashboard (open http://localhost:8501)
	.venv/bin/streamlit run dashboard/main.py --server.address 0.0.0.0 --server.port 8501

seed: ## Seed leads, demo scenarios and the knowledge base
	$(PY) -m scripts.seed --reset

index: ## (Re)index the knowledge base
	$(PY) -m scripts.reindex_kb

report: ## Generate the daily report now (same code path as the scheduler)
	$(PY) -m scripts.generate_sample_report

test: ## Unit + integration tests
	$(PY) -m pytest

coverage: ## Run tests with coverage -> docs/results/coverage.md
	$(PY) -m scripts.coverage_report

cov: ## Tests with coverage on the critical modules
	$(PY) -m pytest --cov=app/agent --cov=app/followups --cov=app/reporting --cov-report=term-missing

lint: ## Ruff + black check
	.venv/bin/ruff check . && .venv/bin/black --check .

fmt: ## Auto-format
	.venv/bin/ruff check --fix . && .venv/bin/black .

## --- evaluation / results ------------------------------------------------
eval: ## Full evaluation: 7 scenarios + 12 guardrails + judge when a live key exists
	$(PY) -m eval.run_eval --config eval/configs/full.yaml

golden-qa: ## 50-question golden product QA (facts from the catalogue) -> docs/results/golden_qa.md
	$(PY) -m scripts.build_golden_qa
	$(PY) -m eval.golden_qa

personas: ## 20 personas played through the real pipeline -> docs/results/personas.md
	$(PY) -m eval.simulator

mine-failures: ## Turn flagged conversations into candidate eval cases
	$(PY) -m eval.mine_failures

models: ## Compare chat models + embedders -> docs/results/model_comparison.md
	$(PY) -m benchmarks.compare_models

labels: ## Sample 20 real turns for human/judge calibration (labels left blank by design)
	$(PY) -m scripts.sample_human_labels

screenshots: ## Re-take the README screenshots (needs puppeteer-core + @sparticuz/chromium)
	$(PY) -m scripts.screenshots --node-modules $(NODE_MODULES)

pg-verify: ## Apply the DDL + migrations + HTTP suite to a real PostgreSQL (needs pgserver)
	$(PY) -m scripts.pg_verify

schemas: ## Render the Postgres DDL and the calibration plot (no server, no plotting dep)
	$(PY) -m scripts.postgres_ddl
	$(PY) -m scripts.calibration_plot

eval-smoke: ## Fast CI gate subset (deterministic mock provider), fails the build on regressions
	$(PY) -m eval.run_eval --config eval/configs/ci_smoke.yaml

e2e: ## End-to-end HTTP smoke test (13 steps) -> docs/results/e2e_smoke.json
	$(PY) -m scripts.e2e_smoke

benchmark: ## Retrieval / report / concurrency benchmark -> docs/results/benchmark.md
	$(PY) -m benchmarks.run_benchmark

economics: ## Unit economics from real llm_calls -> docs/results/unit_economics.{json,md}
	$(PY) -m scripts.unit_economics

demo-transcript: ## Regenerate the readable transcript of all seven scenarios
	$(PY) -m scripts.demo_transcript

demo: ## Create the 7 demo scenarios and print links
	$(PY) -m scripts.demo_scenarios

api-docs: ## Export the OpenAPI contract -> docs/openapi.json + docs/api.md
	$(PY) -m scripts.export_openapi

demo-all: ## Seed, replay a week, play the demo scenarios and generate the report
	$(PY) -m scripts.seed --reset
	$(PY) -m scripts.simulate_history --leads 45 --days 6
	$(PY) -m scripts.demo_conversations
	$(PY) -m scripts.generate_sample_report

ci: ## Replicate .github/workflows/ci.yml locally (throwaway database)
	.venv/bin/ruff check . && .venv/bin/black --check .
	$(PY) -m pytest
	rm -f data/runtime/ci_local.db*
	DATABASE_URL=sqlite:///./data/runtime/ci_local.db .venv/bin/alembic upgrade head
	DATABASE_URL=sqlite:///./data/runtime/ci_local.db $(PY) -m scripts.reindex_kb
	$(PY) -m scripts.e2e_smoke
	$(PY) -m eval.run_eval --config eval/configs/ci_smoke.yaml --gate
	$(PY) -m eval.golden_qa --gate-grounding
	$(PY) -m eval.simulator

demo-talk: ## Play demo conversations into the DB so the console has real state
	$(PY) -m scripts.demo_conversations

demo-data: ## Replay a week of synthetic conversations (dashboard/report data)
	$(PY) -m scripts.simulate_history --leads 45 --days 6

clean: ## Remove local runtime state
	rm -rf data/runtime .pytest_cache .ruff_cache
