.PHONY: setup db-up db-down db-init dev worker test test-unit lint fmt eval

setup:
	uv sync

db-up:
	docker compose up -d postgres

db-down:
	docker compose down

db-init:
	uv run repolens db init

dev:
	uv run uvicorn repolens.web.app:create_app --factory --reload --port 8000

worker:
	uv run repolens worker

test:
	uv run pytest

test-unit:
	uv run pytest -m "not integration and not live"

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

eval:
	uv run repolens eval
