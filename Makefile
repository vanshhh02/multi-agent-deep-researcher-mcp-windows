.PHONY: dev test lint typecheck format benchmark docker-build docker-up docker-down clean

# ============================================================
# Development
# ============================================================

dev: ## Run FastAPI in development mode with hot reload
	uv run uvicorn main:app --reload --host 0.0.0.0 --port 8000

streamlit: ## Run the Streamlit UI
	uv run streamlit run app.py

# ============================================================
# Quality
# ============================================================

test: ## Run test suite with coverage
	uv run pytest tests/ -v --tb=short --cov=core --cov=api --cov=evaluation --cov-report=term-missing

lint: ## Run linter
	uv run ruff check .

format: ## Format code
	uv run ruff format .

typecheck: ## Run type checker
	uv run mypy core/ api/ evaluation/ --ignore-missing-imports

# ============================================================
# Evaluation
# ============================================================

benchmark: ## Run the evaluation benchmark suite
	uv run python -m evaluation.evaluator --run-benchmark

# ============================================================
# Docker
# ============================================================

docker-build: ## Build Docker image
	docker build -t deep-researcher:latest .

docker-up: ## Start all services with Docker Compose
	docker compose up -d

docker-down: ## Stop all services
	docker compose down

docker-logs: ## View logs from all services
	docker compose logs -f

# ============================================================
# Database
# ============================================================

db-init: ## Initialize the database (creates tables)
	uv run python -c "import asyncio; from core.database import init_db; asyncio.run(init_db())"

# ============================================================
# Cleanup
# ============================================================

clean: ## Remove generated files
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov
	rm -f coverage.xml research.db

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help
