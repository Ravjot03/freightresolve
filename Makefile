PYTHON ?= $(shell command -v python3.12 || command -v python3.11 || command -v python3)
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup dev demo demo-again serve test e2e lint migrate data accuracy crashtest eval mcp

setup: $(BIN)/.installed web/node_modules/.installed
	@test -f .env || cp .env.example .env

$(BIN)/.installed: pyproject.toml
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -e '.[dev]'
	@touch $@

web/node_modules/.installed: web/package.json web/package-lock.json
	cd web && npm ci --no-fund --no-audit
	@touch $@

migrate: setup
	$(BIN)/alembic upgrade head

# API on :8000 and the web app on http://127.0.0.1:3000. Ctrl-C stops both.
SERVE = trap 'kill 0' INT TERM EXIT; \
	$(BIN)/uvicorn app.api.main:app --port 8000 $(API_FLAGS) & \
	(cd web && npm run dev) & \
	wait

serve:
	@$(SERVE)

dev: migrate
	@$(MAKE) --no-print-directory serve API_FLAGS="--reload --reload-dir backend"

# A fresh database, the benchmark data set, and no model calls (so no cost).
DEMO_ENV = LLM_MODE=fake DATABASE_URL=sqlite:///var/demo/app.db WORK_DIR=var/demo/work

demo: data
	rm -rf var/demo
	@$(DEMO_ENV) $(MAKE) --no-print-directory serve

# Restarts the demo on the same database, to show recovery. See docs/demo-script.md.
demo-again: setup
	@$(DEMO_ENV) $(MAKE) --no-print-directory serve

test: setup
	$(BIN)/pytest -q

# Browser test: open a case, approve, advance time, resolved.
e2e: setup
	cd web && npx playwright install chromium && npm run e2e

lint: setup
	$(BIN)/ruff check backend data eval web/e2e
	cd web && npm run typecheck

data: setup
	$(BIN)/python -m data.generator.build --seed 42 --count 60

# Haiku extraction: make accuracy EXTRACTOR=model (paid; needs ANTHROPIC_API_KEY in .env)
EXTRACTOR ?= patterns
accuracy: data
	$(BIN)/python -m eval.extraction_accuracy --extractor $(EXTRACTOR)

# Free by default. LIVE=1 prints a cost estimate; add CONFIRMED=1 to spend it.
eval: data
	$(BIN)/python -m eval.run $(if $(LIVE),--live) $(if $(CONFIRMED),--yes) $(if $(RESUME),--resume)

# MCP server over stdio: read cases and leave proposals. See README.
mcp: migrate
	@$(BIN)/python -m app.mcp.server

crashtest: setup
	$(BIN)/python -m eval.crashtest
