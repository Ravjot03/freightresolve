PYTHON ?= $(shell command -v python3.12 || command -v python3.11 || command -v python3)
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup dev test lint migrate data accuracy crashtest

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
	$(BIN)/ruff check backend data eval

data: setup
	$(BIN)/python -m data.generator.build --seed 42 --count 60

# Haiku extraction: make accuracy EXTRACTOR=model (paid; needs ANTHROPIC_API_KEY in .env)
EXTRACTOR ?= patterns
accuracy: data
	$(BIN)/python -m eval.extraction_accuracy --extractor $(EXTRACTOR)

crashtest: setup
	$(BIN)/python -m eval.crashtest
