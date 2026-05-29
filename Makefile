.PHONY: infra infra-down migrate api worker dev test lint typecheck

# ── инфраструктура ──────────────────────────────────────────────────────────

infra:
	docker compose -f docker-compose.dev.yml up -d --wait

infra-down:
	docker compose -f docker-compose.dev.yml down

infra-reset:
	docker compose -f docker-compose.dev.yml down -v

# ── миграции ────────────────────────────────────────────────────────────────

migrate:
	alembic upgrade head

# ── запуск по отдельности ───────────────────────────────────────────────────

api:
	uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

worker:
	python -m app.worker.consumer

# ── запуск всего сразу (для разработки) ─────────────────────────────────────

dev: infra migrate
	@echo "Запускаю API и Worker..."
	@trap 'kill 0' SIGINT; \
	uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload & \
	python -m app.worker.consumer & \
	wait

# ── тесты и качество кода ───────────────────────────────────────────────────

test:
	pytest tests/ -v

lint:
	ruff check app/ tests/

typecheck:
	mypy app/
