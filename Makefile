PYTHON ?= $(shell command -v python3.12 || command -v python3.11 || command -v python3)
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup dev test lint migrate

setup: $(BIN)/.installed
	@test -f .env || cp .env.example .env

$(BIN)/.installed: pyproject.toml
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -e '.[dev]'
	@touch $@

migrate: setup
	$(BIN)/alembic upgrade head

dev: migrate
	$(BIN)/uvicorn app.api.main:app --reload --reload-dir backend --port 8000

test: setup
	$(BIN)/pytest -q

lint: setup
	$(BIN)/ruff check backend
